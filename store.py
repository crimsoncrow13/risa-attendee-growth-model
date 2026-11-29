"""
SQLite store for the Growth Center.

* The original Excel pack is imported once into data/app.db (or re-imported on "reset").
* Exact repeated source IDs are import retries, so each table keeps one row per stable ID.
* App-only tables (campaign plan fields, tasks, rules, change log) live next to the source tables.
Every edit goes through this module, so the analytics always read the latest saved data.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_XLSX = ROOT / "data" / "raw" / "Attendee_Dataset.xlsx"
DEFAULT_DB = ROOT / "data" / "app.db"
MODEL_RESULTS = ROOT / "outputs" / "model_results.json"

# sheet -> (table, stable id, columns to keep)
SHEETS = {
    "Event": ("event", None),
    "Targets": ("targets", None),
    "Campaigns": ("campaigns", "campaign_id"),
    "Daily Marketing": ("daily_marketing", "activity_id"),
    "People": ("people", "person_id"),
    "Interest and Engagement": ("interactions", "interaction_id"),
    "Registrations": ("registrations", "registration_id"),
    "Registration History": ("registration_history", "history_id"),
    "Check-ins": ("checkins", "event_id"),
}

# The five 2026 bets from the strategy deck, added as planned campaigns (no actuals yet).
PLANNED_BETS = [
    ("B01", "No-show rescue (WhatsApp reminders + early-entry perk)", "reminders", 30000, 202, 434, 1),
    ("B02", "College and club group passes", "college_partners", 75000, 436, 831, 2),
    ("B03", "Squad referral loop", "referrals", 45000, 263, 663, 3),
    ("B04", "Event apps, search and student groups", "organic", 45000, 157, 449, 4),
    ("B05", "Tiered campus ambassadors (pay per attendee)", "ambassadors", 55000, 94, 289, 5),
]

# Decision rules from slide 3 of the deck, applied to the live campaign metrics.
DEFAULT_RULES = [
    # metric, direction, scale_at, stop_at, scale action, change action, stop action
    ("cost_per_registration", "lower_is_better", 60, 120,
     "Scale: add budget", "Change: fix landing page / targeting", "Stop: pause spend and reallocate"),
    ("show_up_rate", "higher_is_better", 0.75, 0.55,
     "Scale: keep and grow", "Change: add reminder calls", "Stop: move budget to higher show-up channels"),
    ("cost_per_attendee", "lower_is_better", 100, 150,
     "Scale: add budget", "Change: tighten payout to pay-per-attendee", "Stop: cut spend"),
]


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def connect(db: Path | str = DEFAULT_DB) -> sqlite3.Connection:
    con = sqlite3.connect(str(db), check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


def _to_text(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    for c in df.columns:
        if pd.api.types.is_datetime64_any_dtype(df[c]):
            df[c] = df[c].dt.strftime("%Y-%m-%d %H:%M:%S")
    return df


def import_excel(xlsx: Path | str = DEFAULT_XLSX, db: Path | str = DEFAULT_DB) -> dict:
    """(Re)build the database from an Excel pack. Returns the duplicate counts removed."""
    xl = pd.read_excel(xlsx, sheet_name=None)
    missing = [s for s in SHEETS if s not in xl]
    if missing:
        raise ValueError(f"Workbook is missing sheets: {missing}")
    db = Path(db)
    if db.exists():
        db.unlink()
    con = connect(db)
    dupes = {}
    for sheet, (table, key) in SHEETS.items():
        df = _to_text(xl[sheet])
        if key:
            dupes[table] = int(df[key].duplicated().sum())
            df = df.drop_duplicates(key, keep="first")
        # empty strings rather than NULL for blank ids keeps joins simple
        for c in df.columns:
            if c.endswith("_id") or c.endswith("_name"):
                df[c] = df[c].fillna("")
        df.to_sql(table, con, index=False)
    _create_app_tables(con)
    con.execute("INSERT INTO meta VALUES ('duplicates_removed', ?)", (json.dumps(dupes),))
    con.execute("INSERT INTO meta VALUES ('imported_from', ?)", (Path(xlsx).name,))
    con.execute("INSERT INTO meta VALUES ('imported_at', ?)", (now(),))
    log(con, "dataset", "import", f"Imported {Path(xlsx).name}; duplicates removed {dupes}")
    con.commit()
    con.close()
    return dupes


def _create_app_tables(con: sqlite3.Connection) -> None:
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS change_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, entity TEXT, action TEXT, detail TEXT);
        CREATE TABLE IF NOT EXISTS tasks (
            task_id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, campaign_id TEXT,
            owner_name TEXT, due_date TEXT, status TEXT DEFAULT 'todo', priority TEXT DEFAULT 'medium',
            source TEXT DEFAULT 'manual', reason TEXT, created_at TEXT, updated_at TEXT);
        CREATE TABLE IF NOT EXISTS rules (
            rule_id INTEGER PRIMARY KEY AUTOINCREMENT, metric TEXT, direction TEXT,
            scale_at REAL, stop_at REAL, scale_action TEXT, change_action TEXT, stop_action TEXT);
        """
    )
    # Plan fields on campaigns: status, allocated budget, per-campaign targets.
    for col, typ in [("status", "TEXT"), ("budget_inr", "REAL"), ("target_registrations", "REAL"),
                     ("target_attendees", "REAL"), ("stretch_attendees", "REAL"),
                     ("priority_rank", "INTEGER"), ("notes", "TEXT"), ("is_planned_bet", "INTEGER")]:
        con.execute(f"ALTER TABLE campaigns ADD COLUMN {col} {typ}")
    con.execute("UPDATE campaigns SET status='active', is_planned_bet=0, notes=''")
    for cid, name, channel, budget, base, stretch, rank in PLANNED_BETS:
        con.execute(
            """INSERT INTO campaigns (campaign_id, campaign_name, channel, target_audience, objective,
               owner_name, created_at, planned_start_at, planned_end_at, owner_id, status, budget_inr,
               target_attendees, stretch_attendees, priority_rank, notes, is_planned_bet)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1)""",
            (cid, name, channel, "Bengaluru students (2026 plan)", "Incremental verified attendees",
             "", now(), "", "", "", "planned", budget, base, stretch, rank,
             "From the 3-slide strategy; no actuals yet."),
        )
    con.executemany(
        "INSERT INTO rules (metric, direction, scale_at, stop_at, scale_action, change_action, stop_action)"
        " VALUES (?,?,?,?,?,?,?)", DEFAULT_RULES)
    seed = [
        ("Pilot WhatsApp reminders on 10% of confirmed sign-ups", "B01", "Meera Iyer", "high"),
        ("Sign first 5 colleges for group passes", "B02", "Meera Iyer", "high"),
        ("A/B test two referral rewards (fast entry vs merch)", "B03", "Dev Malhotra", "medium"),
        ("List fest on 3 event apps with tracked links", "B04", "Arjun Verma", "medium"),
        ("Move ambassadors to pay-per-verified-attendee", "B05", "Meera Iyer", "medium"),
        ("Cap Paid Social at ₹30k and switch to retargeting only", "C02", "Arjun Verma", "high"),
    ]
    for title, cid, owner, prio in seed:
        con.execute(
            "INSERT INTO tasks (title, campaign_id, owner_name, due_date, status, priority, source, reason,"
            " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (title, cid, owner, "", "todo", prio, "plan", "From strategy deck", now(), now()))


def ensure_db(db: Path | str = DEFAULT_DB, xlsx: Path | str = DEFAULT_XLSX) -> None:
    if not Path(db).exists():
        import_excel(xlsx, db)


def log(con: sqlite3.Connection, entity: str, action: str, detail: str) -> None:
    con.execute("INSERT INTO change_log (ts, entity, action, detail) VALUES (?,?,?,?)",
                (now(), entity, action, detail))


def read(con: sqlite3.Connection, table: str) -> pd.DataFrame:
    return pd.read_sql_query(f"SELECT * FROM {table}", con)


def meta(con: sqlite3.Connection, key: str, default=None):
    row = con.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


# ---------------------------------------------------------------- edits
def replace_table(con: sqlite3.Connection, table: str, df: pd.DataFrame, key: str) -> int:
    """Save an edited table (used by the data editors). Returns number of rows saved."""
    df = _to_text(df).dropna(subset=[key])
    df = df[df[key].astype(str).str.strip() != ""]
    if df[key].duplicated().any():
        raise ValueError(f"Duplicate {key} values: {df.loc[df[key].duplicated(), key].tolist()[:5]}")
    old = read(con, table)
    cols = list(old.columns)
    for c in cols:
        if c not in df.columns:
            df[c] = None
    df = df[cols]
    con.execute(f"DELETE FROM {table}")
    df.to_sql(table, con, index=False, if_exists="append")
    log(con, table, "edit", f"Saved {len(df)} rows (was {len(old)})")
    con.commit()
    return len(df)


def save_subset(con: sqlite3.Connection, table: str, key: str, edited: pd.DataFrame,
                filter_col: str | None = None, filter_val: str | None = None) -> dict:
    """Save an edited slice of a table: rows in the slice that were removed are deleted,
    changed rows are updated and new rows inserted. Returns counts."""
    old = read(con, table)
    if filter_col:
        old_slice = old[old[filter_col].astype(str) == str(filter_val)]
    else:
        old_slice = old
    edited = _to_text(edited.copy())
    edited = edited[edited[key].notna() & (edited[key].astype(str).str.strip() != "")]
    if edited[key].duplicated().any():
        raise ValueError(f"Duplicate {key}: {edited.loc[edited[key].duplicated(), key].tolist()[:5]}")
    outside = set(old[key]) - set(old_slice[key])
    clash = set(edited[key]) & outside
    if clash:
        raise ValueError(f"{key} already used elsewhere in {table}: {sorted(clash)[:5]}")
    cols = list(old.columns)
    for c in cols:
        if c not in edited.columns:
            edited[c] = None
    edited = edited[cols]
    removed = set(old_slice[key]) - set(edited[key])
    for k in removed:
        con.execute(f"DELETE FROM {table} WHERE {key}=?", (k,))
    for k in edited[key]:
        con.execute(f"DELETE FROM {table} WHERE {key}=?", (k,))
    edited.to_sql(table, con, index=False, if_exists="append")
    added = len(set(edited[key]) - set(old_slice[key]))
    res = dict(rows=len(edited), added=added, deleted=len(removed))
    log(con, table, "edit", f"{filter_col or 'all'}={filter_val or '*'}: {res}")
    con.commit()
    return res


def save_tasks(con: sqlite3.Connection, edited: pd.DataFrame) -> dict:
    """Save the task board. Rows without task_id are new; missing ids are deleted."""
    old_ids = {r[0] for r in con.execute("SELECT task_id FROM tasks").fetchall()}
    edited = edited.copy()
    keep = set()
    added = 0
    for _, r in edited.iterrows():
        title = str(r.get("title") or "").strip()
        if not title:
            continue
        vals = {c: (None if pd.isna(r.get(c)) else r.get(c)) for c in
                ["campaign_id", "owner_name", "due_date", "status", "priority", "source", "reason"]}
        if vals["due_date"] is not None and not isinstance(vals["due_date"], str):
            vals["due_date"] = pd.Timestamp(vals["due_date"]).strftime("%Y-%m-%d")
        tid = r.get("task_id")
        if tid is None or pd.isna(tid) or int(tid) not in old_ids:
            add_task(con, title, vals["campaign_id"] or "", vals["owner_name"] or "", vals["due_date"] or "",
                     vals["priority"] or "medium", vals["source"] or "manual", vals["reason"] or "",
                     vals["status"] or "todo")
            added += 1
            continue
        tid = int(tid)
        keep.add(tid)
        prev = con.execute("SELECT * FROM tasks WHERE task_id=?", (tid,)).fetchone()
        changed = {k: v for k, v in vals.items() if str(prev[k] or "") != str(v or "")}
        if str(prev["title"]) != title:
            changed["title"] = title
        if changed:
            sets = ", ".join(f"{k}=?" for k in changed)
            con.execute(f"UPDATE tasks SET {sets}, updated_at=? WHERE task_id=?", (*changed.values(), now(), tid))
            log(con, "tasks", "update", f"#{tid} {changed}")
    # the editor always shows the full board, so ids missing from it were deleted by the user
    present_before = {int(x) for x in edited.get("task_id", pd.Series(dtype=float)).dropna()} | keep
    deleted = old_ids - present_before
    for tid in deleted:
        con.execute("DELETE FROM tasks WHERE task_id=?", (tid,))
        log(con, "tasks", "delete", f"#{tid}")
    con.commit()
    return dict(added=added, deleted=len(deleted))


def add_task(con, title, campaign_id="", owner_name="", due_date="", priority="medium",
             source="manual", reason="", status="todo") -> int:
    if not str(title).strip():
        raise ValueError("Task title is required")
    cur = con.execute(
        "INSERT INTO tasks (title, campaign_id, owner_name, due_date, status, priority, source, reason,"
        " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (title, campaign_id, owner_name, due_date, status, priority, source, reason, now(), now()))
    log(con, "tasks", "create", f"#{cur.lastrowid} {title} ({source})")
    con.commit()
    return cur.lastrowid


def update_campaign(con, campaign_id: str, **fields) -> None:
    allowed = {"status", "budget_inr", "target_registrations", "target_attendees", "owner_name", "notes",
               "priority_rank"}
    bad = set(fields) - allowed
    if bad:
        raise ValueError(f"Cannot edit fields {bad}")
    if not con.execute("SELECT 1 FROM campaigns WHERE campaign_id=?", (campaign_id,)).fetchone():
        raise ValueError(f"Unknown campaign {campaign_id}")
    for k, v in fields.items():
        con.execute(f"UPDATE campaigns SET {k}=? WHERE campaign_id=?", (v, campaign_id))
    log(con, "campaigns", "update", f"{campaign_id}: {fields}")
    con.commit()


def add_spend(con, campaign_id: str, activity_date: str, spend_inr: int, impressions=0, clicks=0,
              sessions=0, registration_starts=0, note="manual entry") -> str:
    row = con.execute("SELECT campaign_name, owner_name, owner_id FROM campaigns WHERE campaign_id=?",
                      (campaign_id,)).fetchone()
    if not row:
        raise ValueError(f"Unknown campaign {campaign_id}")
    n = con.execute("SELECT COUNT(*) FROM daily_marketing WHERE activity_id LIKE 'MAN-%'").fetchone()[0]
    aid = f"MAN-{campaign_id}-{n + 1:04d}"
    con.execute(
        "INSERT INTO daily_marketing (campaign_name, owner_name, activity_date, impressions, clicks,"
        " reported_reach, landing_page_sessions, registration_starts, marketing_spend_inr, platform,"
        " activity_id, campaign_id, owner_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (row["campaign_name"], row["owner_name"], activity_date, impressions, clicks, 0, sessions,
         registration_starts, spend_inr, note, aid, campaign_id, row["owner_id"]))
    log(con, "daily_marketing", "create", f"{aid}: ₹{spend_inr} on {activity_date}")
    con.commit()
    return aid


def model_results() -> dict:
    try:
        return json.loads(MODEL_RESULTS.read_text())
    except Exception:
        return {}
