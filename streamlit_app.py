"""
CampusFest Growth Center: analytics dashboard, campaign/task manager and embedded AI copilot.
Run:  streamlit run streamlit_app.py
"""
import json
import os
import tempfile
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from growth_center import metrics as M
from growth_center import store
from growth_center.copilot import Copilot, apply_proposal

st.set_page_config(page_title="CampusFest Growth Center", page_icon="📈", layout="wide")

DB = store.DEFAULT_DB
store.ensure_db(DB)
con = store.connect(DB)
EV = M.event_info(con)
H_START = pd.Timestamp(str(EV["history_start"])[:10]).date()
H_END = pd.Timestamp(str(EV["history_end"])[:10]).date()
SIGNAL_ICON = {"on track": "🟢 on track", "watch": "🟡 watch", "act": "🔴 act", "no data": "⚪ no data"}
DECISION_ICON = {"stop": "🔴 Stop / cut", "change": "🟡 Change", "scale": "🟢 Scale", "keep": "⚪ Keep"}


def inr(x):
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return "–"
    x = float(x)
    s = f"{abs(x):,.0f}"
    # Indian grouping
    n = s.replace(",", "")
    if len(n) > 3:
        head, tail = n[:-3], n[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts) + "," + tail
    return ("-₹" if x < 0 else "₹") + s


def pct(x):
    return "–" if x is None or (isinstance(x, float) and pd.isna(x)) else f"{x:.0%}"


# ------------------------------------------------------------------ sidebar
with st.sidebar:
    st.title("📈 Growth Center")
    st.caption(f"{EV['event_name']} · attendee growth · event {str(EV['event_starts_at'])[:10]}")
    page = st.radio("Go to", ["Overview", "Campaigns & diagnosis", "Decide", "Manage", "AI Copilot", "2026 plan"])
    as_of_d = st.date_input("Snapshot date (end of day, IST)", value=H_END, min_value=H_START, max_value=H_END,
                            help="Everything is computed as it was known at the end of this day.")
    AS_OF = as_of_d.isoformat()
    with st.expander("Projection assumptions"):
        show_up = st.slider("Assumed show-up for projection", 0.4, 0.95, 0.70, 0.01,
                            help="Assumption. 2025 overall registration→attendance was 69%.")
        walk_ins = st.number_input("Assumed walk-ins", 0, 2000, 0, 25)
    st.caption(f"Data: {store.meta(con, 'imported_from')} · imported {store.meta(con, 'imported_at')}")


# ------------------------------------------------------------------ pages
def page_overview():
    o = M.overview(con, AS_OF, show_up, walk_ins)
    t = o["targets"]
    st.header("Overview: are we on track?")
    st.caption(f"Snapshot {AS_OF} · targets: **{t['version']}** (effective {t['effective_at'][:10]})"
               + ("" if t["in_effect"] else " · ⚠️ no target in effect yet; showing the first plan"))
    c = st.columns(5)
    c[0].metric("Identified external people", f"{o['identified_external_people']:,}",
                f"{pct(o['vs_target']['identified_people'])} of {t['identified_people']:,}", delta_color="off")
    c[1].metric("Registered people", f"{o['registered_external_people']:,}",
                f"{pct(o['vs_target']['registrations'])} of {t['registrations']:,}", delta_color="off")
    c[2].metric("Verified attendees", f"{o['verified_attendees']:,}",
                f"{pct(o['vs_target']['verified_visitors'])} of {t['verified_visitors']:,}", delta_color="off")
    c[3].metric("Net spend", inr(o["spend_inr"]), f"{pct(o['vs_target']['budget_used'])} of {inr(t['budget_inr'])}",
                delta_color="off")
    c[4].metric("Cost per attendee", inr(o["cost_per_attendee"]),
                f"{inr(o['cost_per_registration'])} per registration", delta_color="off")

    left, right = st.columns([1, 1])
    with left:
        st.subheader("Funnel")
        sc = o["status_counts"]
        stages = ["Identified people", "Registered", "Confirmed (latest status)", "Verified attendees (registered)"]
        vals = [o["identified_external_people"], o["registered_external_people"], sc.get("confirmed", 0),
                o["verified_attendees"] - o["verified_walk_ins"]]
        fig = go.Figure(go.Funnel(y=stages, x=vals, textinfo="value+percent initial"))
        fig.update_layout(height=320, margin=dict(l=10, r=10, t=10, b=10))
        st.plotly_chart(fig, use_container_width=True)
        st.caption(f"+ {o['verified_walk_ins']} verified walk-ins (no campaign). "
                   f"Confirmed but did not attend: {o['confirmed_no_shows'] if o['confirmed_no_shows'] is not None else '–'}. "
                   f"Cancelled: {sc.get('cancelled', 0)}, waitlisted: {sc.get('waitlisted', 0)}.")
    with right:
        st.subheader("Projection to the event")
        p = o["projection"]
        st.metric("Projected verified attendees", f"{p['verified_attendees']:,}",
                  f"{p['verified_attendees'] - t['verified_visitors']:+,} vs target", delta_color="normal")
        st.metric("Projected registrations", f"{p['registrations']:,}",
                  f"{p['registrations'] - t['registrations']:+,} vs target")
        st.metric("Projected spend", inr(p["spend_inr"]), f"{inr(p['spend_inr'] - t['budget_inr'])} vs budget",
                  delta_color="inverse")
        st.caption(f"Method: {p['method']}. " + (", ".join(f"{k}={v}" for k, v in p["assumptions"].items())))

    s = M.daily_series(con, AS_OF)
    tg = store.read(con, "targets").sort_values("effective_at")

    def goal_on(day, col):
        eff = tg[tg.effective_at <= f"{day.date()} 23:59:59"]
        return (eff if len(eff) else tg.head(1)).iloc[-1][col]

    s["registration_goal"] = [goal_on(d, "registration_goal") for d in s.date]
    s["visitor_goal"] = [goal_on(d, "unique_external_visitors_goal") for d in s.date]
    s["budget"] = [goal_on(d, "marketing_budget_inr") for d in s.date]
    a, b = st.columns(2)
    with a:
        st.subheader("Cumulative registrations vs goal")
        fig = px.line(s, x="date", y=["cum_registrations", "registration_goal", "cum_verified_attendees", "visitor_goal"],
                      labels={"value": "people", "variable": ""})
        fig.update_layout(height=320, margin=dict(l=10, r=10, t=10, b=10), legend=dict(orientation="h"))
        st.plotly_chart(fig, use_container_width=True)
    with b:
        st.subheader("Cumulative spend vs approved budget")
        fig = px.line(s, x="date", y=["cum_spend_inr", "budget"], labels={"value": "INR", "variable": ""})
        fig.update_layout(height=320, margin=dict(l=10, r=10, t=10, b=10), legend=dict(orientation="h"))
        st.plotly_chart(fig, use_container_width=True)
    st.caption("Goals are the target version in effect on each day (launch plan, then revised plan from 15 Mar).")


def campaign_view():
    df = M.campaign_table(con, AS_OF)
    return df[df.is_planned_bet == 0].copy()


def page_campaigns():
    st.header("Campaigns & diagnosis")
    st.caption(f"Snapshot {AS_OF}. Attribution = campaign recorded on the registration / check-in.")
    df = campaign_view()
    show = df[["campaign_id", "campaign_name", "owner_name", "status", "spend_inr", "clicks", "identified_people",
               "registrations", "confirmed", "cancelled", "verified_attendees", "lead_to_registration", "show_up_rate",
               "cost_per_registration", "cost_per_attendee", "share_of_spend", "share_of_attendees"]]
    st.dataframe(show, hide_index=True, use_container_width=True, column_config={
        "spend_inr": st.column_config.NumberColumn("Spend ₹", format="%d"),
        "lead_to_registration": st.column_config.NumberColumn("Lead→reg", format="%.2f"),
        "show_up_rate": st.column_config.NumberColumn("Show-up", format="%.2f"),
        "cost_per_registration": st.column_config.NumberColumn("₹/reg", format="%.0f"),
        "cost_per_attendee": st.column_config.NumberColumn("₹/attendee", format="%.0f"),
        "share_of_spend": st.column_config.NumberColumn("Spend share", format="%.2f"),
        "share_of_attendees": st.column_config.NumberColumn("Attendee share", format="%.2f"),
    })
    a, b = st.columns(2)
    with a:
        st.subheader("Share of spend vs share of attendees")
        m = df.melt(id_vars="campaign_name", value_vars=["share_of_spend", "share_of_attendees"])
        if m.value.notna().any():
            fig = px.bar(m, x="campaign_name", y="value", color="variable", barmode="group",
                         labels={"value": "share", "campaign_name": "", "variable": ""})
            fig.update_layout(height=340, yaxis_tickformat=".0%", legend=dict(orientation="h"))
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.info("No attendees yet at this snapshot.")
    with b:
        metric = "cost_per_attendee" if df.verified_attendees.sum() else "cost_per_registration"
        st.subheader(f"{metric.replace('_', ' ').title()} by campaign")
        fig = px.bar(df.sort_values(metric), x=metric, y="campaign_name", orientation="h", labels={"campaign_name": ""})
        fig.update_layout(height=340)
        st.plotly_chart(fig, use_container_width=True)

    st.subheader("Rule status (scale / change / stop thresholds from the strategy)")
    ev = M.evaluate_rules(con, AS_OF)
    if len(ev):
        piv = ev.pivot(index="campaign_name", columns="metric", values="signal").map(lambda s: SIGNAL_ICON.get(s, s))
        st.dataframe(piv, use_container_width=True)
    st.subheader("Bottlenecks: weakest funnel stage vs the all-campaign average")
    bn = M.bottlenecks(con, AS_OF)
    st.dataframe(bn, hide_index=True, use_container_width=True)

    st.subheader("Drill down")
    cid = st.selectbox("Campaign", df.campaign_id, format_func=lambda c: f"{c} · {df.set_index('campaign_id').campaign_name[c]}")
    cd = M.campaign_daily(con, AS_OF, cid)
    if len(cd):
        y = st.multiselect("Series", ["registrations", "marketing_spend_inr", "clicks", "landing_page_sessions",
                                      "registration_starts", "impressions"], default=["registrations"])
        if y:
            fig = px.line(cd, x="date", y=y)
            fig.update_layout(height=300, legend=dict(orientation="h"))
            st.plotly_chart(fig, use_container_width=True)
    else:
        st.info("No daily activity recorded for this campaign by this date.")


def page_decide():
    st.header("Decide: what to scale, change or stop")
    recs = M.recommendations(con, AS_OF)
    if not recs:
        st.info("Not enough data at this snapshot for rule-based decisions.")
    for i, r in enumerate(recs):
        with st.container(border=True):
            c1, c2 = st.columns([4, 1])
            c1.markdown(f"**{DECISION_ICON[r['decision']]} · {r['campaign_name']}** ({r['campaign_id']}, "
                        f"owner {r['owner_name']}, spend {inr(r['spend_inr'])})")
            c1.caption(r["evidence"])
            if r["decision"] != "keep" and c2.button("Create task", key=f"rec{i}"):
                verb = {"stop": "Cut / pause", "change": "Fix", "scale": "Scale"}[r["decision"]]
                tid = store.add_task(con, f"{verb} {r['campaign_name']}", r["campaign_id"], r["owner_name"],
                                     (date.today() + timedelta(days=3)).isoformat(),
                                     "high" if r["decision"] == "stop" else "medium", "rule", r["evidence"])
                st.success(f"Task #{tid} created — see Manage → Tasks")

    st.subheader("Budget reallocation simulator")
    st.caption("Move spend between campaigns and see the estimated effect. Assumption: outcome scales with "
               f"(new spend / old spend)^{M.ELASTICITY} (diminishing returns). Not a fitted model.")
    df = campaign_view()
    metric = st.radio("Outcome", ["verified_attendees", "registrations"], horizontal=True,
                      index=0 if df.verified_attendees.sum() else 1)
    cols = st.columns(4)
    moves = {}
    for i, r in enumerate(df.itertuples()):
        moves[r.campaign_id] = cols[i % 4].number_input(f"{r.campaign_name} (Δ₹)", value=0, step=5000,
                                                        key=f"mv{r.campaign_id}")
    res = M.reallocate(con, AS_OF, moves, metric)
    net = sum(moves.values())
    c = st.columns(3)
    c[0].metric("Before", f"{res['total_before']:,}")
    c[1].metric("After (estimate)", f"{res['total_after']:,}", f"{res['change']:+,}")
    c[2].metric("Net budget change", inr(net))
    st.dataframe(pd.DataFrame(res["rows"]), hide_index=True, use_container_width=True)

    with st.expander("Edit decision thresholds"):
        rules = store.read(con, "rules")
        ed = st.data_editor(rules, hide_index=True, use_container_width=True, disabled=["rule_id"], key="rules_ed")
        if st.button("Save thresholds"):
            store.replace_table(con, "rules", ed, "rule_id")
            st.success("Saved. Rule status and recommendations now use the new thresholds.")
            st.rerun()


def page_manage():
    st.header("Manage execution")
    tab_t, tab_c, tab_d, tab_log = st.tabs(["Tasks", "Campaigns", "Data", "Change log"])
    camps = store.read(con, "campaigns")
    cids = [""] + camps.campaign_id.tolist()

    with tab_t:
        tasks = store.read(con, "tasks")
        c = st.columns(4)
        c[0].metric("Open", int((tasks.status != "done").sum()))
        c[1].metric("Blocked", int((tasks.status == "blocked").sum()))
        today = date.today().isoformat()
        dd = tasks.due_date.fillna("").astype(str)
        overdue = tasks[(tasks.status != "done") & dd.ne("") & (dd < today)]
        c[2].metric("Overdue", len(overdue))
        c[3].metric("Done", int((tasks.status == "done").sum()))
        with st.form("new_task", clear_on_submit=True):
            st.markdown("**Add task**")
            f = st.columns([3, 1, 1, 1, 1])
            title = f[0].text_input("Title")
            cid = f[1].selectbox("Campaign", cids)
            owner = f[2].text_input("Owner")
            due = f[3].date_input("Due", value=None)
            prio = f[4].selectbox("Priority", ["medium", "high", "low"])
            if st.form_submit_button("Add") and title.strip():
                store.add_task(con, title, cid, owner, due.isoformat() if due else "", prio)
                st.rerun()
        st.markdown("**Task board** (edit cells, add or delete rows, then Save)")
        tasks["due_date"] = pd.to_datetime(tasks.due_date, errors="coerce").dt.date
        ed = st.data_editor(
            tasks, hide_index=True, use_container_width=True, num_rows="dynamic", key="tasks_ed",
            disabled=["task_id", "created_at", "updated_at"],
            column_config={
                "status": st.column_config.SelectboxColumn(options=["todo", "in_progress", "blocked", "done"]),
                "priority": st.column_config.SelectboxColumn(options=["high", "medium", "low"]),
                "campaign_id": st.column_config.SelectboxColumn(options=cids),
                "due_date": st.column_config.DateColumn(),
            })
        if st.button("Save task board", type="primary"):
            r = store.save_tasks(con, ed)
            st.success(f"Saved ({r['added']} added, {r['deleted']} deleted).")
            st.rerun()

    with tab_c:
        st.caption("Status, budget allocation and targets drive the dashboard (budget used, rule status, plan).")
        edit_cols = ["campaign_id", "campaign_name", "channel", "owner_name", "status", "budget_inr",
                     "target_registrations", "target_attendees", "priority_rank", "notes"]
        ed = st.data_editor(camps[edit_cols], hide_index=True, use_container_width=True, key="camp_ed",
                            disabled=["campaign_id", "campaign_name", "channel"],
                            column_config={"status": st.column_config.SelectboxColumn(
                                options=["active", "paused", "stopped", "planned", "completed"])})
        if st.button("Save campaigns", type="primary"):
            n = 0
            orig = camps.set_index("campaign_id")
            for r in ed.to_dict("records"):
                cid = r.pop("campaign_id")
                r.pop("campaign_name"), r.pop("channel")
                changed = {k: (None if pd.isna(v) else v) for k, v in r.items()
                           if str(orig.loc[cid, k]) != str(v) and not (pd.isna(orig.loc[cid, k]) and pd.isna(v))}
                if changed:
                    store.update_campaign(con, cid, **changed)
                    n += 1
            st.success(f"Saved {n} campaign(s).")
            st.rerun()

    with tab_d:
        st.markdown("**Log spend / activity**")
        with st.form("spend", clear_on_submit=True):
            f = st.columns(6)
            cid = f[0].selectbox("Campaign", camps.campaign_id.tolist())
            d = f[1].date_input("Date", value=as_of_d)
            spend = f[2].number_input("Net spend ₹", value=0, step=500)
            clicks = f[3].number_input("Clicks", value=0, step=10)
            sessions = f[4].number_input("Sessions", value=0, step=10)
            starts = f[5].number_input("Reg. starts", value=0, step=1)
            if st.form_submit_button("Add record"):
                aid = store.add_spend(con, cid, f"{d.isoformat()} 00:00:00", int(spend), 0, int(clicks),
                                      int(sessions), int(starts))
                st.success(f"Added {aid}")
                st.rerun()
        st.markdown("**Edit source records** (changes recalculate every view)")
        tables = {"daily_marketing": "activity_id", "registrations": "registration_id",
                  "registration_history": "history_id", "checkins": "event_id", "people": "person_id",
                  "interactions": "interaction_id", "targets": "effective_at"}
        tbl = st.selectbox("Table", list(tables))
        key = tables[tbl]
        full = store.read(con, tbl)
        fcol = "campaign_id" if "campaign_id" in full.columns else "first_campaign_id" if "first_campaign_id" in full.columns else None
        fval = None
        if fcol:
            fval = st.selectbox(f"Filter by {fcol}", sorted(full[fcol].fillna("").unique().tolist()))
            view = full[full[fcol].fillna("") == fval]
        else:
            view = full
        st.caption(f"{len(view):,} rows")
        ed = st.data_editor(view, hide_index=True, use_container_width=True, num_rows="dynamic", key=f"src_{tbl}_{fval}")
        if st.button("Save records", type="primary"):
            try:
                r = store.save_subset(con, tbl, key, ed, fcol, fval)
                st.success(f"Saved: {r}")
                st.rerun()
            except Exception as e:
                st.error(str(e))

        st.markdown("**Replace or reset the dataset**")
        up = st.file_uploader("Upload a workbook with the same sheets as the original pack", type=["xlsx"])
        c1, c2 = st.columns(2)
        if up is not None and c1.button("Import uploaded workbook"):
            tmp = Path(tempfile.gettempdir()) / up.name
            tmp.write_bytes(up.getvalue())
            con.close()
            try:
                dup = store.import_excel(tmp, DB)
                st.success(f"Imported. Duplicates removed: {dup}")
            except Exception as e:
                st.error(str(e))
                store.import_excel(store.DEFAULT_XLSX, DB)
            st.session_state.pop("copilot", None)
            st.rerun()
        if c2.button("Reset to the original dataset"):
            con.close()
            store.import_excel(store.DEFAULT_XLSX, DB)
            st.session_state.pop("copilot", None)
            st.rerun()
        st.download_button("Download current database (SQLite)", DB.read_bytes(), "growth_center.db")

    with tab_log:
        log = pd.read_sql_query("SELECT * FROM change_log ORDER BY id DESC LIMIT 300", con)
        st.dataframe(log, hide_index=True, use_container_width=True)


SUGGESTED = [
    "How are we doing against target, and will we hit it?",
    "Which campaign is the biggest problem and why?",
    "If we move ₹40,000 from Paid Social to Student Referrals, what happens to attendees?",
    "Create a task for the owner of the worst campaign to fix it by next Friday.",
    "What is the attendance rate for female students from Christ University?",
]


def get_api_key():
    try:
        k = st.secrets.get("GEMINI_API_KEY", "")
    except Exception:
        k = ""
    return k or os.environ.get("GEMINI_API_KEY", "") or st.session_state.get("user_key", "")


def get_model():
    try:
        return st.secrets.get("GEMINI_MODEL", "") or os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
    except Exception:
        return os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")


def page_copilot():
    st.header("AI Growth Analyst & Copilot")
    st.caption("Answers by calling tools on the live database (metrics, rules, SQL, calculator, simulator). "
               "Tasks and campaign changes are proposed and only saved when you confirm.")
    key = get_api_key()
    if not key:
        st.warning("No Gemini API key configured. Add GEMINI_API_KEY to Streamlit secrets, or paste one for this session.")
        k = st.text_input("Gemini API key (free from Google AI Studio)", type="password")
        if k:
            st.session_state.user_key = k
            st.rerun()
        return
    if "copilot" not in st.session_state:
        try:
            st.session_state.copilot = Copilot(key, str(DB), AS_OF, get_model())
            st.session_state.messages = []
            st.session_state.pending = []
        except Exception as e:
            st.error(f"Could not start the AI model: {e}")
            return
    cp = st.session_state.copilot
    c1, c2 = st.columns([4, 1])
    c1.caption(f"Model: {get_model()} · snapshot {AS_OF}")
    if c2.button("New conversation"):
        for k in ("copilot", "messages", "pending"):
            st.session_state.pop(k, None)
        st.rerun()

    for m in st.session_state.messages:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])
            if m.get("calls"):
                with st.expander(f"Evidence: {len(m['calls'])} tool call(s)"):
                    for c in m["calls"]:
                        st.code(f"{c['tool']}({json.dumps(c['args'], ensure_ascii=False)})\n→ {c['result_preview']}",
                                language="text")

    for i, p in enumerate(list(st.session_state.pending)):
        with st.container(border=True):
            if p["kind"] == "task":
                st.markdown(f"**Proposed task:** {p['title']}  \nCampaign {p['campaign_id'] or '–'} · owner "
                            f"{p['owner_name'] or '–'} · due {p['due_date'] or '–'} · {p['priority']}")
            else:
                st.markdown(f"**Proposed change to {p['campaign_id']}:** {p['fields']}")
            if p.get("reason"):
                st.caption(f"Reason: {p['reason']}")
            a, b, _ = st.columns([1, 1, 4])
            if a.button("✅ Confirm", key=f"ok{i}"):
                try:
                    msg = apply_proposal(str(DB), p)
                    st.session_state.messages.append({"role": "assistant", "content": f"✅ {msg} (confirmed by user)."})
                except Exception as e:
                    st.session_state.messages.append({"role": "assistant", "content": f"⚠️ Could not apply: {e}"})
                st.session_state.pending.pop(i)
                st.rerun()
            if b.button("✖ Reject", key=f"no{i}"):
                st.session_state.pending.pop(i)
                st.session_state.messages.append({"role": "assistant", "content": "Proposal rejected; nothing was changed."})
                st.rerun()

    st.markdown("Try: " + " · ".join(f"`{q}`" for q in SUGGESTED))
    q = st.chat_input("Ask about performance, problems, decisions or tasks…")
    if q:
        st.session_state.messages.append({"role": "user", "content": q})
        with st.spinner("Analysing the live data…"):
            try:
                text, calls, props = cp.ask(q, AS_OF)
            except Exception as e:
                text, calls, props = f"⚠️ The AI call failed: {e}", [], []
        st.session_state.messages.append({"role": "assistant", "content": text, "calls": calls})
        st.session_state.pending.extend(props)
        st.rerun()


def page_plan():
    st.header("2026 plan: Bengaluru, ₹3 lakh")
    r = store.model_results()
    if r:
        st.caption("From the quantitative model in /src (growth_model.py). Base = unit costs no better than 2025.")
        st.json({k: r[k] for k in r if k in ("status_quo_at_new_budget", "budget")}, expanded=True)
    camps = store.read(con, "campaigns")
    bets = camps[camps.is_planned_bet == 1][["campaign_id", "campaign_name", "status", "budget_inr",
                                             "target_attendees", "stretch_attendees", "priority_rank"]]
    st.subheader("Ranked bets (editable in Manage → Campaigns)")
    st.dataframe(bets.sort_values("priority_rank"), hide_index=True, use_container_width=True)
    st.caption(f"Allocated to bets: {inr(bets.budget_inr.sum())} · base uplift {int(bets.target_attendees.sum()):,}"
               f" · stretch uplift {int(bets.stretch_attendees.sum()):,} attendees (assumptions).")
    tasks = store.read(con, "tasks")
    st.subheader("Tasks linked to the bets")
    st.dataframe(tasks[tasks.campaign_id.isin(bets.campaign_id)], hide_index=True, use_container_width=True)


{"Overview": page_overview, "Campaigns & diagnosis": page_campaigns, "Decide": page_decide,
 "Manage": page_manage, "AI Copilot": page_copilot, "2026 plan": page_plan}[page]()
