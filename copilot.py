"""
AI Growth Analyst & Copilot.

The model never sees a pre-written summary. It answers by calling tools that read the live database:
  get_overview, get_campaign_metrics, get_bottlenecks, get_rule_status, get_recommendations,
  get_daily_trend, list_tasks, query_data (read-only SQL), calculate, simulate_budget_shift,
  propose_task, propose_campaign_change.
Write actions are only *proposed*; the UI shows Confirm / Reject and only then writes to the database.
"""

import ast
import json
import operator
import re
import sqlite3
from pathlib import Path

import pandas as pd

from . import metrics as M
from . import store

SYSTEM_PROMPT = """You are the Growth Analyst & Copilot inside the CampusFest attendee-growth command center.
The team uses you to understand performance, find problems, and decide and execute next steps.

Hard rules:
1. Ground every number in a tool result from THIS session. Never use generic marketing benchmarks as if they were data.
   If you did not get a number from a tool, do not state it.
2. Use the snapshot date {as_of} unless the user names another date. Say which snapshot you used.
3. For arithmetic, call `calculate` or compute in `query_data` rather than doing it in your head.
4. Separate EVIDENCE (from data) from ASSUMPTIONS (projections, elasticity, show-up assumptions) and label them.
5. If the data cannot answer (e.g. no age/gender/college/city of attendees, no revenue or ticket price,
   no per-person acquisition cost, no cross-day unique reach, no causal proof of incremental impact,
   no actuals yet for the planned 2026 bets B01-B05), say so plainly, say what data would be needed,
   and offer the closest thing the data CAN show.
6. To create a task or change a campaign, call `propose_task` / `propose_campaign_change`. These only
   create a proposal; tell the user to click Confirm in the panel. Never claim it is done before confirmation.
7. Be concise: lead with the answer, then 2-5 bullets of evidence, then a recommended next step.
   Use ₹ and Indian digit grouping where natural.

Data definitions: attendees = distinct EXTERNAL people with an admitted AND verified check-in; walk-ins are verified
attendees with no campaign. Registrations = distinct external people with a registration. Status = latest
registration-history version on/before the snapshot. Spend = net posted ledger (credits negative).
Reach/impressions/clicks are anonymous event counts, not unique people. Campaign IDs C01-C07 are the 2025 campaigns
with actuals; B01-B05 are the planned 2026 bets from the strategy (budgets and target uplifts only).
Tables available to query_data: {tables}.
"""

_SAFE_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
             ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos, ast.Mod: operator.mod,
             ast.FloorDiv: operator.floordiv}


def safe_eval(expr: str) -> float:
    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in _SAFE_OPS:
            return _SAFE_OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in _SAFE_OPS:
            return _SAFE_OPS[type(n.op)](ev(n.operand))
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("round", "min", "max", "abs"):
            return {"round": round, "min": min, "max": max, "abs": abs}[n.func.id](*[ev(a) for a in n.args])
        raise ValueError("Only numbers, + - * / ** % //, round/min/max/abs are allowed")
    return ev(ast.parse(expr.replace(",", "").replace("₹", ""), mode="eval"))


def _records(df: pd.DataFrame, limit: int = 200) -> list[dict]:
    return json.loads(df.head(limit).to_json(orient="records", double_precision=4))


class Toolbox:
    """Tools bound to one database + snapshot date. `calls` records every call for the evidence panel."""

    def __init__(self, db_path: str | Path, as_of: str):
        self.db_path = str(db_path)
        self.as_of = as_of
        self.calls: list[dict] = []
        self.proposals: list[dict] = []

    def _con(self):
        return store.connect(self.db_path)

    def _log(self, name, args, result):
        self.calls.append({"tool": name, "args": args, "result_preview": str(result)[:600]})
        return result

    def _date(self, as_of: str) -> str:
        return (as_of or self.as_of)[:10]

    # ---- read tools -------------------------------------------------------
    def tool_functions(self):
        tb = self

        def get_overview(as_of: str = "") -> dict:
            """Headline funnel for a snapshot date (YYYY-MM-DD, end of day IST): identified people, registrations,
            registration status counts, verified attendees, walk-ins, spend, cost per registration/attendee,
            the target version in effect, progress vs targets, and a run-rate projection (assumption)."""
            con = tb._con()
            r = M.overview(con, tb._date(as_of))
            return tb._log("get_overview", {"as_of": as_of}, r)

        def get_campaign_metrics(as_of: str = "", campaign_id: str = "") -> dict:
            """Per-campaign metrics at a snapshot: impressions, clicks, sessions, identified people, registrations,
            confirmed/cancelled, verified attendees, spend, CTR, lead->registration, show-up rate, cost per
            lead/registration/attendee, share of spend and attendees, budget, status. Optional campaign_id filter."""
            con = tb._con()
            df = M.campaign_table(con, tb._date(as_of))
            if campaign_id:
                df = df[df.campaign_id.str.upper() == campaign_id.upper()]
            return tb._log("get_campaign_metrics", {"as_of": as_of, "campaign_id": campaign_id},
                           {"rows": _records(df)})

        def get_bottlenecks(as_of: str = "") -> dict:
            """For each campaign, the funnel stage furthest below the all-campaign average, with severity."""
            df = M.bottlenecks(tb._con(), tb._date(as_of))
            return tb._log("get_bottlenecks", {"as_of": as_of}, {"rows": _records(df)})

        def get_rule_status(as_of: str = "") -> dict:
            """Scale/change/stop rule verdicts (on track / watch / act) per campaign and metric with thresholds."""
            df = M.evaluate_rules(tb._con(), tb._date(as_of))
            return tb._log("get_rule_status", {"as_of": as_of}, {"rows": _records(df)})

        def get_recommendations(as_of: str = "") -> dict:
            """Rule-based ranked decisions (stop/change/scale/keep) per campaign with the evidence behind each."""
            r = M.recommendations(tb._con(), tb._date(as_of))
            return tb._log("get_recommendations", {"as_of": as_of}, {"rows": r})

        def get_daily_trend(metric: str, campaign_id: str = "", start_date: str = "", end_date: str = "") -> dict:
            """Daily values and cumulative totals. Overall metrics: identified_people, registrations,
            verified_attendees, spend_inr. With campaign_id: impressions, clicks, landing_page_sessions,
            registration_starts, marketing_spend_inr, registrations."""
            con = tb._con()
            end = end_date or tb.as_of
            df = M.campaign_daily(con, end, campaign_id) if campaign_id else M.daily_series(con, end)
            if metric not in df.columns:
                return tb._log("get_daily_trend", {"metric": metric}, {"error": f"Unknown metric. Options: {list(df.columns)}"})
            if start_date:
                df = df[df.date >= pd.Timestamp(start_date)]
            df = df[["date", metric]].copy()
            df["cumulative"] = df[metric].cumsum()
            df["date"] = df.date.dt.strftime("%Y-%m-%d")
            weekly = df.assign(week=pd.to_datetime(df.date).dt.to_period("W").astype(str)).groupby("week")[metric].sum()
            return tb._log("get_daily_trend", {"metric": metric, "campaign_id": campaign_id},
                           {"total": float(df[metric].sum()), "weekly": weekly.to_dict(), "last_14_days": _records(df.tail(14))})

        def list_tasks(status: str = "", owner_name: str = "", campaign_id: str = "") -> dict:
            """Tasks in the management tool, optionally filtered by status (todo/in_progress/done/blocked), owner or campaign."""
            df = store.read(tb._con(), "tasks")
            if status:
                df = df[df.status == status]
            if owner_name:
                df = df[df.owner_name.str.contains(owner_name, case=False, na=False)]
            if campaign_id:
                df = df[df.campaign_id == campaign_id]
            return tb._log("list_tasks", {"status": status, "owner": owner_name}, {"count": len(df), "rows": _records(df)})

        def query_data(sql: str) -> dict:
            """Run ONE read-only SQLite SELECT (or WITH ... SELECT) on the live database for questions the other
            tools do not cover. Tables: event, targets, campaigns, daily_marketing, people, interactions,
            registrations, registration_history, checkins, tasks, rules, change_log. Timestamps are text
            'YYYY-MM-DD HH:MM:SS'. Remember: only person_type='external' counts toward targets; attendance needs
            result='admitted' AND verification='verified'. Returns up to 200 rows."""
            s = sql.strip().rstrip(";")
            if not re.match(r"(?is)^\s*(select|with)\b", s) or ";" in s:
                return tb._log("query_data", {"sql": sql}, {"error": "Only a single SELECT/WITH query is allowed."})
            try:
                ro = sqlite3.connect(f"file:{tb.db_path}?mode=ro", uri=True)
                df = pd.read_sql_query(s, ro)
                ro.close()
                return tb._log("query_data", {"sql": sql}, {"row_count": len(df), "rows": _records(df)})
            except Exception as e:  # surface SQL errors so the model can fix its query
                return tb._log("query_data", {"sql": sql}, {"error": str(e)})

        def calculate(expression: str) -> dict:
            """Evaluate an arithmetic expression exactly, e.g. '274000/2050' or '(2200-2050)/2200*100'."""
            try:
                return tb._log("calculate", {"expression": expression}, {"result": safe_eval(expression)})
            except Exception as e:
                return tb._log("calculate", {"expression": expression}, {"error": str(e)})

        def simulate_budget_shift(moves_json: str, metric: str = "verified_attendees", as_of: str = "") -> dict:
            """Estimate outcome change if spend moves between campaigns. moves_json is a JSON object of
            campaign_id -> change in INR, e.g. '{"C02": -50000, "C04": 50000}'. Uses historical efficiency with
            diminishing returns (elasticity 0.6) - an ASSUMPTION, not a fitted model. metric: verified_attendees or registrations."""
            try:
                moves = {k.upper(): float(v) for k, v in json.loads(moves_json).items()}
            except Exception as e:
                return tb._log("simulate_budget_shift", {"moves": moves_json}, {"error": f"Bad JSON: {e}"})
            r = M.reallocate(tb._con(), tb._date(as_of), moves, metric)
            return tb._log("simulate_budget_shift", {"moves": moves}, r)

        # ---- write proposals (need user confirmation) ------------------------
        def propose_task(title: str, campaign_id: str = "", owner_name: str = "", due_date: str = "",
                         priority: str = "medium", reason: str = "") -> dict:
            """Propose a new task in the management tool. It is NOT created until the user clicks Confirm.
            due_date YYYY-MM-DD; priority low/medium/high; reason = the data evidence behind it."""
            p = dict(kind="task", title=title, campaign_id=campaign_id, owner_name=owner_name, due_date=due_date,
                     priority=priority if priority in ("low", "medium", "high") else "medium", reason=reason)
            tb.proposals.append(p)
            return tb._log("propose_task", p, {"status": "pending_user_confirmation", "proposal": p})

        def propose_campaign_change(campaign_id: str, status: str = "", budget_inr: float = -1,
                                    target_attendees: float = -1, reason: str = "") -> dict:
            """Propose a campaign change: status (active/paused/stopped/planned), allocated budget_inr, or
            target_attendees. Use -1 / empty to leave a field unchanged. Not applied until the user confirms."""
            fields = {}
            if status:
                fields["status"] = status
            if budget_inr is not None and budget_inr >= 0:
                fields["budget_inr"] = budget_inr
            if target_attendees is not None and target_attendees >= 0:
                fields["target_attendees"] = target_attendees
            p = dict(kind="campaign", campaign_id=campaign_id.upper(), fields=fields, reason=reason)
            tb.proposals.append(p)
            return tb._log("propose_campaign_change", p, {"status": "pending_user_confirmation", "proposal": p})

        return [get_overview, get_campaign_metrics, get_bottlenecks, get_rule_status, get_recommendations,
                get_daily_trend, list_tasks, query_data, calculate, simulate_budget_shift, propose_task,
                propose_campaign_change]


def apply_proposal(db_path, p: dict) -> str:
    con = store.connect(db_path)
    if p["kind"] == "task":
        tid = store.add_task(con, p["title"], p.get("campaign_id", ""), p.get("owner_name", ""),
                             p.get("due_date", ""), p.get("priority", "medium"), source="copilot",
                             reason=p.get("reason", ""))
        return f"Task #{tid} created"
    store.update_campaign(con, p["campaign_id"], **p["fields"])
    return f"{p['campaign_id']} updated: {p['fields']}"


def table_list(db_path) -> str:
    con = store.connect(db_path)
    rows = con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()
    out = []
    for (name,) in rows:
        cols = [r[1] for r in con.execute(f"PRAGMA table_info({name})").fetchall()]
        out.append(f"{name}({', '.join(cols)})")
    return "; ".join(out)


class Copilot:
    """Thin wrapper around a Gemini chat with automatic function calling."""

    def __init__(self, api_key: str, db_path, as_of: str, model: str = "gemini-2.5-flash"):
        from google import genai
        from google.genai import types

        self.toolbox = Toolbox(db_path, as_of)
        self.client = genai.Client(api_key=api_key)
        self.config = types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT.format(as_of=as_of, tables=table_list(db_path)),
            tools=self.toolbox.tool_functions(),
            temperature=0.2,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(maximum_remote_calls=12),
        )
        self.chat = self.client.chats.create(model=model, config=self.config)

    def ask(self, message: str, as_of: str | None = None) -> tuple[str, list[dict], list[dict]]:
        self.toolbox.calls, self.toolbox.proposals = [], []
        if as_of:
            self.toolbox.as_of = as_of
        resp = self.chat.send_message(f"[Dashboard snapshot date: {self.toolbox.as_of}]\n{message}")
        text = resp.text or "(no text returned — see the evidence panel for tool results)"
        return text, list(self.toolbox.calls), list(self.toolbox.proposals)
