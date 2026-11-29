"""Checks the data rules, the numbers on the slides, and that edits flow through to analytics.
Run:  python tests/test_growth_center.py   (or: pytest tests/)
"""
import sys
import tempfile
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from growth_center import metrics as M  # noqa: E402
from growth_center import store  # noqa: E402
from growth_center.copilot import Toolbox, apply_proposal, safe_eval  # noqa: E402

DB = Path(tempfile.gettempdir()) / "gc_test.db"


def fresh():
    dup = store.import_excel(store.DEFAULT_XLSX, DB)
    return store.connect(DB), dup


def test_dedup_and_baseline():
    con, dup = fresh()
    assert dup["daily_marketing"] == 2 and dup["registration_history"] == 4 and dup["checkins"] == 20
    o = M.overview(con, "2025-04-20")
    assert o["identified_external_people"] == 3625
    assert o["registered_external_people"] == 2800
    assert o["verified_attendees"] == 2050 and o["verified_walk_ins"] == 125
    assert o["spend_inr"] == 274000
    assert o["confirmed_no_shows"] == 575
    assert o["targets"]["version"] == "Attendee revised plan"


def test_channel_numbers_match_slides():
    con, _ = fresh()
    df = M.campaign_table(con, "2025-04-20").set_index("campaign_id")
    assert round(df.loc["C02", "cost_per_attendee"]) == 274
    assert round(df.loc["C05", "cost_per_registration"]) == 54
    assert round(df.loc["C04", "show_up_rate"], 2) == 0.86


def test_snapshot_has_no_future_leakage():
    con, _ = fresh()
    o = M.overview(con, "2025-03-01")
    assert o["verified_attendees"] == 0
    assert o["targets"]["version"] == "Attendee launch plan"
    assert o["registered_external_people"] < 2800


def test_edits_update_analytics():
    con, _ = fresh()
    before = M.overview(con, "2025-04-20")["spend_inr"]
    store.add_spend(con, "C02", "2025-04-01 00:00:00", 10000)
    assert M.overview(con, "2025-04-20")["spend_inr"] == before + 10000
    # delete a campaign's spend rows through the editor path
    dm = store.read(con, "daily_marketing")
    keep = dm[dm.campaign_id == "C06"].iloc[:0]
    store.save_subset(con, "daily_marketing", "activity_id", keep, "campaign_id", "C06")
    assert M.campaign_table(con, "2025-04-20").set_index("campaign_id").loc["C06", "spend_inr"] == 0


def test_tasks_and_confirmed_proposals():
    con, _ = fresh()
    n = len(store.read(con, "tasks"))
    tb = Toolbox(DB, "2025-04-20")
    f = {x.__name__: x for x in tb.tool_functions()}
    p = f["propose_task"]("Pause paid social", "C02", "Arjun Verma", "2025-03-25", "high", "₹274 per attendee")
    assert len(store.read(con, "tasks")) == n  # nothing written before confirmation
    apply_proposal(DB, p["proposal"])
    assert len(store.read(con, "tasks")) == n + 1
    board = store.read(con, "tasks")
    board.loc[0, "status"] = "done"
    store.save_tasks(con, board.iloc[:-1])  # also deletes the last row
    t = store.read(con, "tasks")
    assert len(t) == n and t.iloc[0].status == "done"


def test_tools_are_read_only_and_exact():
    fresh()
    f = {x.__name__: x for x in Toolbox(DB, "2025-04-20").tool_functions()}
    assert "error" in f["query_data"]("DELETE FROM tasks")
    assert "error" in f["query_data"]("SELECT 1; DROP TABLE tasks")
    assert f["query_data"]("SELECT COUNT(*) n FROM campaigns")["rows"][0]["n"] == 12
    assert abs(safe_eval("274,000 / 2050") - 133.6585) < 1e-3
    assert f["simulate_budget_shift"]('{"C02": -40000, "C05": 40000}')["change"] > 0


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for t in tests:
        t()
        print("ok ", t.__name__)
    print(f"{len(tests)} tests passed")
