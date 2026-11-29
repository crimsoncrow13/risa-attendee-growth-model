"""
Analytics for the Growth Center. Every function reads the current database, so edits show up at once.

Definitions (from the dataset's own guidance):
  * A snapshot date means the end of that day (IST). Nothing after it is counted.
  * Targets: the latest target version effective on or before the snapshot.
  * People / registrations / attendees count distinct EXTERNAL person_ids only.
  * Registration status: latest history version per registration on or before the snapshot.
  * Verified attendee: distinct external person with an admitted AND verified check-in.
  * Attribution: campaign recorded on the record; check-ins with no campaign are walk-ins.
  * Spend: net posted ledger amount (credits are negative).
"""
from __future__ import annotations

import math
import sqlite3
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from . import store

ELASTICITY = 0.6  # assumption (A): diminishing returns when a channel's spend changes


def cut(as_of: str | date) -> str:
    return f"{str(as_of)[:10]} 23:59:59"


def event_info(con) -> dict:
    e = store.read(con, "event").iloc[0].to_dict()
    return e


def load(con, as_of) -> dict:
    """All source tables filtered to the snapshot."""
    c = cut(as_of)
    q = lambda sql, *p: pd.read_sql_query(sql, con, params=p)
    people = q("SELECT * FROM people WHERE first_seen_at <= ?", c)
    ext = set(people.loc[people.person_type == "external", "person_id"])
    regs = q("SELECT * FROM registrations WHERE registered_at <= ?", c)
    hist = q("SELECT * FROM registration_history WHERE effective_at <= ?", c)
    chk = q("SELECT * FROM checkins WHERE occurred_at <= ?", c)
    daily = q("SELECT * FROM daily_marketing WHERE activity_date <= ?", c)
    inter = q("SELECT * FROM interactions WHERE occurred_at <= ?", c)
    camps = q("SELECT * FROM campaigns")
    targets = q("SELECT * FROM targets ORDER BY effective_at")
    # person_type lookup must include people first seen later (walk-ins seen at the gate)
    all_types = q("SELECT person_id, person_type FROM people")
    ext_all = set(all_types.loc[all_types.person_type == "external", "person_id"])

    regs_ext = regs[regs.person_id.isin(ext_all)]
    last = hist.sort_values(["effective_at", "history_id"]).groupby("registration_id").tail(1)
    last = last[last.person_id.isin(ext_all)]
    ver = chk[(chk.result == "admitted") & (chk.verification == "verified") & chk.person_id.isin(ext_all)]
    attendees = ver.sort_values("occurred_at").drop_duplicates("person_id")
    return dict(people=people, ext=ext, regs=regs_ext, last_status=last, checkins=chk,
                attendees=attendees, daily=daily, interactions=inter, campaigns=camps, targets=targets)


def targets_in_effect(targets: pd.DataFrame, as_of) -> dict:
    t = targets[targets.effective_at <= cut(as_of)]
    row = (t.iloc[-1] if len(t) else targets.iloc[0]).to_dict()
    row["in_effect"] = bool(len(t))
    return row


def overview(con, as_of, assumed_show_up: float = 0.70, assumed_walk_ins: int = 0) -> dict:
    d = load(con, as_of)
    ev = event_info(con)
    tg = targets_in_effect(d["targets"], as_of)
    att = d["attendees"]
    status_counts = d["last_status"].status.value_counts().to_dict()
    out = dict(
        as_of=str(as_of)[:10],
        identified_external_people=len(d["ext"]),
        registered_external_people=int(d["regs"].person_id.nunique()),
        status_counts={k: int(v) for k, v in status_counts.items()},
        verified_attendees=int(len(att)),
        verified_walk_ins=int((att.campaign_id.fillna("") == "").sum()),
        spend_inr=int(d["daily"].marketing_spend_inr.sum()),
        targets=dict(version=tg["target_version"], effective_at=tg["effective_at"], in_effect=tg["in_effect"],
                     identified_people=int(tg["identified_external_people_goal"]),
                     registrations=int(tg["registration_goal"]),
                     verified_visitors=int(tg["unique_external_visitors_goal"]),
                     budget_inr=int(tg["marketing_budget_inr"])),
    )
    conf = set(d["last_status"].loc[d["last_status"].status == "confirmed", "person_id"])
    out["confirmed_no_shows"] = len(conf - set(att.person_id)) if out["verified_attendees"] else None
    out["cost_per_registration"] = _div(out["spend_inr"], out["registered_external_people"])
    out["cost_per_attendee"] = _div(out["spend_inr"], out["verified_attendees"])
    regd_att = out["verified_attendees"] - out["verified_walk_ins"]
    out["registration_to_attendance"] = _div(regd_att, out["registered_external_people"]) if regd_att else None
    out["lead_to_registration"] = _div(out["registered_external_people"], out["identified_external_people"])
    t = out["targets"]
    out["vs_target"] = {
        "identified_people": _div(out["identified_external_people"], t["identified_people"]),
        "registrations": _div(out["registered_external_people"], t["registrations"]),
        "verified_visitors": _div(out["verified_attendees"], t["verified_visitors"]),
        "budget_used": _div(out["spend_inr"], t["budget_inr"]),
    }
    out["projection"] = projection(con, as_of, d, ev, assumed_show_up, assumed_walk_ins)
    return out


def projection(con, as_of, d, ev, assumed_show_up, assumed_walk_ins) -> dict:
    snap = pd.Timestamp(str(as_of)[:10])
    start = pd.Timestamp(str(ev["event_starts_at"])[:10])
    end = pd.Timestamp(str(ev["event_ends_at"])[:10])
    regs = d["regs"].copy()
    regs["day"] = pd.to_datetime(regs.registered_at).dt.normalize()
    first_regs = regs.sort_values("registered_at").drop_duplicates("person_id")
    window = first_regs[first_regs.day > snap - pd.Timedelta(days=14)]
    reg_rate = len(window) / 14
    sp = d["daily"].copy()
    sp["day"] = pd.to_datetime(sp.activity_date).dt.normalize()
    spend_rate = sp.loc[sp.day > snap - pd.Timedelta(days=14), "marketing_spend_inr"].sum() / 14
    days_to_event = max(0, (start - snap).days)
    days_to_end = max(0, (end - snap).days)
    cur_regs = int(regs.person_id.nunique())
    if snap >= end:
        return dict(method="actual (event finished)", registrations=cur_regs,
                    verified_attendees=int(len(d["attendees"])), spend_inr=int(sp.marketing_spend_inr.sum()),
                    assumptions={})
    proj_regs = cur_regs + reg_rate * days_to_event
    if snap >= start:  # during the event
        proj_att = max(len(d["attendees"]), proj_regs * assumed_show_up + assumed_walk_ins)
    else:
        proj_att = proj_regs * assumed_show_up + assumed_walk_ins
    return dict(
        method="run-rate of the last 14 days carried to the event (assumption)",
        registrations=round(proj_regs), verified_attendees=round(proj_att),
        spend_inr=round(sp.marketing_spend_inr.sum() + spend_rate * days_to_end),
        assumptions=dict(daily_new_registrations_last_14d=round(reg_rate, 1),
                         daily_spend_last_14d=round(spend_rate), days_to_event=days_to_event,
                         assumed_show_up=assumed_show_up, assumed_walk_ins=assumed_walk_ins),
    )


def campaign_table(con, as_of) -> pd.DataFrame:
    d = load(con, as_of)
    camps = d["campaigns"].set_index("campaign_id")
    df = pd.DataFrame(index=camps.index)
    df["campaign_name"] = camps.campaign_name
    df["channel"] = camps.channel
    df["owner_name"] = camps.owner_name
    df["status"] = camps.status
    df["is_planned_bet"] = camps.is_planned_bet.fillna(0).astype(int)
    agg = d["daily"].groupby("campaign_id")[["impressions", "clicks", "landing_page_sessions",
                                             "registration_starts", "marketing_spend_inr"]].sum()
    df = df.join(agg)
    people = d["people"][d["people"].person_id.isin(d["ext"])]
    df["identified_people"] = people.groupby("first_campaign_id").size()
    df["registrations"] = d["regs"].groupby("campaign_id").person_id.nunique()
    ls = d["last_status"]
    for s in ["confirmed", "cancelled", "waitlisted", "interested"]:
        df[s] = ls[ls.status == s].groupby("campaign_id").size()
    att = d["attendees"]
    df["verified_attendees"] = att[att.campaign_id.fillna("") != ""].groupby("campaign_id").size()
    num = ["impressions", "clicks", "landing_page_sessions", "registration_starts", "marketing_spend_inr",
           "identified_people", "registrations", "confirmed", "cancelled", "waitlisted", "interested",
           "verified_attendees"]
    df[num] = df[num].fillna(0).astype(int)
    df = df.rename(columns={"marketing_spend_inr": "spend_inr", "landing_page_sessions": "sessions"})
    df["budget_inr"] = camps.budget_inr
    df["target_attendees"] = camps.target_attendees
    df["ctr"] = _sdiv(df.clicks, df.impressions)
    df["lead_to_registration"] = _sdiv(df.registrations, df.identified_people)
    event_started = cut(as_of) >= str(event_info(con)["event_starts_at"])
    df["show_up_rate"] = _sdiv(df.verified_attendees, df.registrations) if event_started else np.nan
    df["cancel_rate"] = _sdiv(df.cancelled, df.registrations)
    df["cost_per_lead"] = _sdiv(df.spend_inr, df.identified_people)
    df["cost_per_registration"] = _sdiv(df.spend_inr, df.registrations)
    df["cost_per_attendee"] = _sdiv(df.spend_inr, df.verified_attendees)
    tot_sp, tot_at = df.spend_inr.sum(), df.verified_attendees.sum()
    df["share_of_spend"] = df.spend_inr / tot_sp if tot_sp else np.nan
    df["share_of_attendees"] = df.verified_attendees / tot_at if tot_at else np.nan
    df["budget_used"] = _sdiv(df.spend_inr, df.budget_inr)
    return df.reset_index()


def daily_series(con, as_of) -> pd.DataFrame:
    d = load(con, as_of)
    ev = event_info(con)
    days = pd.date_range(str(ev["history_start"])[:10], str(as_of)[:10], freq="D")
    s = pd.DataFrame(index=days)
    s.index.name = "date"
    ppl = d["people"][d["people"].person_id.isin(d["ext"])]
    s["identified_people"] = pd.to_datetime(ppl.first_seen_at).dt.normalize().value_counts()
    first_regs = d["regs"].sort_values("registered_at").drop_duplicates("person_id")
    s["registrations"] = pd.to_datetime(first_regs.registered_at).dt.normalize().value_counts()
    s["verified_attendees"] = pd.to_datetime(d["attendees"].occurred_at).dt.normalize().value_counts()
    s["spend_inr"] = d["daily"].assign(day=pd.to_datetime(d["daily"].activity_date).dt.normalize()) \
        .groupby("day").marketing_spend_inr.sum()
    s = s.fillna(0)
    for c in list(s.columns):
        s[f"cum_{c}"] = s[c].cumsum()
    return s.reset_index()


def campaign_daily(con, as_of, campaign_id: str) -> pd.DataFrame:
    d = load(con, as_of)
    dm = d["daily"][d["daily"].campaign_id == campaign_id].copy()
    dm["date"] = pd.to_datetime(dm.activity_date).dt.normalize()
    g = dm.groupby("date")[["impressions", "clicks", "landing_page_sessions", "registration_starts",
                            "marketing_spend_inr"]].sum()
    r = d["regs"][d["regs"].campaign_id == campaign_id]
    g["registrations"] = pd.to_datetime(r.registered_at).dt.normalize().value_counts()
    return g.fillna(0).reset_index()


# ------------------------------------------------------------------ diagnose
STAGES = [("click_through", "clicks", "impressions"),
          ("click_to_session", "sessions", "clicks"),
          ("lead_to_registration", "registrations", "identified_people"),
          ("registration_to_attendance", "verified_attendees", "registrations")]


def bottlenecks(con, as_of) -> pd.DataFrame:
    """For each live campaign, compare each funnel stage with the all-campaign rate; flag the worst gap."""
    df = campaign_table(con, as_of)
    df = df[(df.is_planned_bet == 0)]
    tot = df[["impressions", "clicks", "sessions", "identified_people", "registrations",
              "verified_attendees"]].sum()
    started = cut(as_of) >= str(event_info(con)["event_starts_at"])
    rows = []
    for _, r in df.iterrows():
        gaps = {}
        for name, num, den in STAGES:
            if name == "registration_to_attendance" and not started:
                continue
            if r[den] <= 0 or tot[den] <= 0:
                continue
            rate, bench = r[num] / r[den], tot[num] / tot[den]
            gaps[name] = (rate, bench, rate / bench - 1 if bench else 0)
        if not gaps:
            continue
        worst = min(gaps, key=lambda k: gaps[k][2])
        rate, bench, gap = gaps[worst]
        rows.append(dict(campaign_id=r.campaign_id, campaign_name=r.campaign_name, bottleneck_stage=worst,
                         campaign_rate=round(rate, 4), all_campaign_rate=round(bench, 4),
                         gap_vs_average=round(gap, 3),
                         severity="act" if gap < -0.25 else "watch" if gap < -0.10 else "ok"))
    return pd.DataFrame(rows)


def evaluate_rules(con, as_of) -> pd.DataFrame:
    df = campaign_table(con, as_of)
    df = df[(df.is_planned_bet == 0)]
    rules = store.read(con, "rules")
    out = []
    for _, r in df.iterrows():
        for _, rule in rules.iterrows():
            v = r.get(rule.metric)
            if v is None or (isinstance(v, float) and math.isnan(v)):
                verdict, action = "no data", "Not enough data for this metric at this snapshot"
            else:
                hi = rule.direction == "higher_is_better"
                good = v >= rule.scale_at if hi else v <= rule.scale_at
                bad = v < rule.stop_at if hi else v > rule.stop_at
                verdict = "scale" if good else "stop" if bad else "change"
                action = {"scale": rule.scale_action, "change": rule.change_action, "stop": rule.stop_action}[verdict]
            out.append(dict(campaign_id=r.campaign_id, campaign_name=r.campaign_name, metric=rule.metric,
                            value=None if verdict == "no data" else round(float(v), 3),
                            scale_at=rule.scale_at, stop_at=rule.stop_at, verdict=verdict,
                            signal={"scale": "on track", "change": "watch", "stop": "act",
                                    "no data": "no data"}[verdict], suggested_action=action))
    return pd.DataFrame(out)


def recommendations(con, as_of) -> list[dict]:
    """Turn rule verdicts + bottlenecks into a short ranked list of actions."""
    ev = evaluate_rules(con, as_of)
    bn = bottlenecks(con, as_of)
    camp = campaign_table(con, as_of).set_index("campaign_id")
    recs = []
    for cid, g in ev.groupby("campaign_id"):
        v = g[g.verdict != "no data"]
        if v.empty:
            continue
        n_stop, n_scale = (v.verdict == "stop").sum(), (v.verdict == "scale").sum()
        decision = "stop" if n_stop >= 2 else "change" if n_stop == 1 else "scale" if n_scale == len(v) else "keep"
        evidence = "; ".join(f"{r.metric}={_fmt(r.metric, r.value)} ({r.signal})" for r in v.itertuples())
        b = bn[bn.campaign_id == cid]
        if len(b) and b.iloc[0].severity != "ok":
            evidence += f"; weakest stage {b.iloc[0].bottleneck_stage} is {b.iloc[0].gap_vs_average:+.0%} vs average"
        recs.append(dict(campaign_id=cid, campaign_name=camp.loc[cid, "campaign_name"], decision=decision,
                         spend_inr=int(camp.loc[cid, "spend_inr"]), evidence=evidence,
                         owner_name=camp.loc[cid, "owner_name"]))
    order = {"stop": 0, "change": 1, "scale": 2, "keep": 3}
    return sorted(recs, key=lambda r: (order[r["decision"]], -r["spend_inr"]))


def reallocate(con, as_of, moves: dict[str, float], metric: str = "verified_attendees") -> dict:
    """Estimate the effect of changing spend per campaign. moves = {campaign_id: delta_inr}.
    Uses outcome_new = outcome * (spend_new / spend)^ELASTICITY  (assumption, not fitted)."""
    df = campaign_table(con, as_of).set_index("campaign_id")
    rows, before, after = [], 0, 0
    for cid, r in df[df.is_planned_bet == 0].iterrows():
        base_out, sp = float(r[metric]), float(r.spend_inr)
        delta = float(moves.get(cid, 0))
        new_sp = max(0.0, sp + delta)
        if sp > 0:
            new_out = base_out * (new_sp / sp) ** ELASTICITY if new_sp > 0 else 0.0
        else:
            new_out = base_out  # no spend history: cannot estimate a response
        rows.append(dict(campaign_id=cid, campaign_name=r.campaign_name, spend_before=sp, spend_after=new_sp,
                         outcome_before=base_out, outcome_after=round(new_out)))
        before += base_out
        after += new_out
    return dict(metric=metric, elasticity_assumption=ELASTICITY, total_before=round(before),
                total_after=round(after), change=round(after - before), rows=rows,
                caveat="Estimate from historical average cost with diminishing returns; not a fitted model.")


# ------------------------------------------------------------------ helpers
def _div(a, b):
    return round(a / b, 4) if b else None


def _sdiv(a: pd.Series, b: pd.Series) -> pd.Series:
    return (a / b.replace(0, np.nan)).astype(float)


def _fmt(metric, v):
    if v is None:
        return "n/a"
    if "rate" in metric or metric in ("ctr", "share_of_spend", "share_of_attendees"):
        return f"{v:.0%}"
    return f"₹{v:,.0f}"
