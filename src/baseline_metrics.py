"""
CampusFest 2025 baseline from the processed dataset, following the dataset's own rules:
  * deduplicate exact repeated source IDs (import retries count once)
  * count external people only (internal, staff and test excluded)
  * latest status version per registration
  * attendance = distinct person with an admitted AND verified check-in
  * spend = net posted ledger amount (credits are negative)

Writes outputs/baseline_by_channel.csv and outputs/baseline_summary.json.
"""
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATA, OUT = ROOT / "data" / "processed", ROOT / "outputs"

CHANNELS = {"C01": "Campus Ambassadors", "C02": "Paid Social", "C03": "Creator Partners",
            "C04": "College Partnerships", "C05": "Student Referrals", "C06": "Organic Search",
            "C07": "Community Groups"}

TARGETS = {"launch_plan_2025-01-15": dict(identified_people=3200, registrations=2800, verified_visitors=1800, budget_inr=240000),
           "revised_plan_2025-03-15": dict(identified_people=3600, registrations=3200, verified_visitors=2200, budget_inr=300000)}


def load():
    read = lambda n: pd.read_csv(DATA / f"{n}.csv", keep_default_na=False)
    raw = {n: read(n) for n in ["campaign_daily", "people", "lead_interactions", "registrations",
                                "registration_history", "checkins"]}
    keys = {"campaign_daily": "activity_id", "people": "person_id", "lead_interactions": "interaction_id",
            "registrations": "registration_id", "registration_history": "history_id", "checkins": "event_id"}
    dupes = {n: int(raw[n][keys[n]].duplicated().sum()) for n in raw}
    clean = {n: raw[n].drop_duplicates(keys[n]) for n in raw}
    return clean, dupes


def main():
    t, dupes = load()
    cd, pp, rg, rh, ck, li = (t["campaign_daily"], t["people"], t["registrations"],
                              t["registration_history"], t["checkins"], t["lead_interactions"])
    ext = set(pp.loc[pp.person_type == "external", "person_id"])

    last = rh.sort_values("effective_at").groupby("registration_id").tail(1)
    verified = ck[(ck.result == "admitted") & (ck.verification == "verified") & ck.person_id.isin(ext)]
    attendees = verified.drop_duplicates("person_id")

    df = cd.groupby("campaign_id")[["impressions", "clicks", "landing_page_sessions",
                                    "registration_starts", "marketing_spend_inr"]].sum()
    df["leads"] = pp[pp.person_id.isin(ext)].groupby("first_campaign_id").size()
    df["registrations"] = rg[rg.person_id.isin(ext)].groupby("campaign_id").person_id.nunique()
    df["confirmed_final"] = last[(last.status == "confirmed") & last.person_id.isin(ext)].groupby("campaign_id").size()
    df["attendees"] = attendees[attendees.campaign_id != ""].groupby("campaign_id").size()
    df["lead_to_reg"] = (df.registrations / df.leads).round(3)
    df["show_up_rate"] = (df.attendees / df.registrations).round(3)
    df["cost_per_reg"] = (df.marketing_spend_inr / df.registrations).round(0)
    df["cost_per_attendee"] = (df.marketing_spend_inr / df.attendees).round(0)
    df.insert(0, "channel", df.index.map(CHANNELS))
    OUT.mkdir(exist_ok=True)
    df.to_csv(OUT / "baseline_by_channel.csv")

    walk_ins = int((attendees.campaign_id == "").sum())
    conf_ext = set(last[(last.status == "confirmed")].person_id) & ext
    s = dict(
        duplicates_removed=dupes,
        identified_external_people=len(ext),
        registered_external_people=int(rg[rg.person_id.isin(ext)].person_id.nunique()),
        confirmed_at_end=len(conf_ext),
        confirmed_no_shows=len(conf_ext - set(attendees.person_id)),
        verified_attendees_total=int(len(attendees)),
        verified_attendees_registered=int(len(attendees)) - walk_ins,
        verified_walk_ins=walk_ins,
        spend_inr=int(cd.marketing_spend_inr.sum()),
        cost_per_verified_attendee=round(cd.marketing_spend_inr.sum() / len(attendees)),
        registration_to_attendance=round((len(attendees) - walk_ins) / rg[rg.person_id.isin(ext)].person_id.nunique(), 3),
        nurture_emails_sent=int((li.event_type == "nurture_email_sent").sum()),
        opt_outs=int((li.event_type == "opted_out").sum()),
        targets=TARGETS,
    )
    (OUT / "baseline_summary.json").write_text(json.dumps(s, indent=2))
    pd.set_option("display.width", 200)
    print(df[["channel", "marketing_spend_inr", "leads", "registrations", "attendees",
              "show_up_rate", "cost_per_reg", "cost_per_attendee"]].to_string())
    print(json.dumps({k: v for k, v in s.items() if k != "targets"}, indent=2))


if __name__ == "__main__":
    main()
