"""
Attendee growth model for a Bengaluru college fest (RISA Growth APM, Challenge A).

Benchmarks (show-up rates, status quo) come from the CampusFest 2025 dataset via
outputs/baseline_by_channel.csv. Everything in ASSUMPTIONS is a labelled assumption.

Funnel per channel group:  reach -> registrations -> verified attendees
  attendees = registrations x show-up rate
  show-up   = 2025 show-up of that channel group + uplift from the no-show programme (cap 92%)

Writes outputs/model_results.json and outputs/model_summary.md.
"""
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"

TOTAL_BUDGET = 300_000          # A: same approved budget as the 2025 revised plan
VENUE_CAPACITY_PER_DAY = 5_000  # A
PEAK_DAY_SHARE = 0.70           # A: share of unique attendees who come on the busier day
SHOW_UP_CAP = 0.92              # A: ceiling on any channel's show-up rate
STATUS_QUO_ELASTICITY = 0.6     # A: diminishing returns when scaling the 2025 mix to the new budget

# Channel groups -> 2025 campaign ids (D)
GROUPS = {
    "college_passes":  ["C04"],          # College Partnerships
    "ambassadors":     ["C01"],          # Campus Ambassadors
    "search_listings": ["C06", "C07"],   # Organic Search + Community Groups
    "paid_retarget":   ["C02", "C03"],   # Paid Social + Creator Partners
    "referrals":       ["C05"],          # Student Referrals
}

BUDGET = {"college_passes": 75_000, "ambassadors": 55_000, "search_listings": 45_000,
          "paid_retarget": 50_000, "referrals": 45_000, "no_show_programme": 30_000}

ASSUMPTIONS = {  # all A
    "base": dict(colleges=35, reach_per_college=1000, college_conv=0.028,
                 ambassadors=45, regs_per_ambassador=15, ambassador_reach_each=400,
                 searchers=32_000, search_conv=0.020,
                 paid_reach=60_000, paid_cost_per_reg=140,
                 share_rate=0.22, friends_per_sharer=1.2, invites_per_sharer=4,
                 show_up_uplift=0.06, walk_ins=150),
    "stretch": dict(colleges=45, reach_per_college=1000, college_conv=0.032,
                    ambassadors=55, regs_per_ambassador=17, ambassador_reach_each=400,
                    searchers=40_000, search_conv=0.022,
                    paid_reach=75_000, paid_cost_per_reg=110,
                    share_rate=0.25, friends_per_sharer=1.3, invites_per_sharer=4,
                    show_up_uplift=0.10, walk_ins=250),
}

# Bet ranking: confidence weight per idea (A, judgement)
CONFIDENCE = {"no_show_programme": 0.8, "college_passes": 0.8, "referrals": 0.7,
              "search_listings": 0.6, "ambassadors": 0.6}
BET_NAMES = {"no_show_programme": "No-show rescue", "college_passes": "College and club group passes",
             "referrals": "Squad referral loop", "search_listings": "Search, listings and groups",
             "ambassadors": "Tiered campus ambassadors"}


def load_baseline():
    b = pd.read_csv(OUT / "baseline_by_channel.csv", index_col="campaign_id")
    s = json.loads((OUT / "baseline_summary.json").read_text())
    groups = {}
    for g, cids in GROUPS.items():
        sub = b.loc[cids]
        groups[g] = dict(spend=int(sub.marketing_spend_inr.sum()), regs=int(sub.registrations.sum()),
                         attendees=int(sub.attendees.sum()),
                         show_up=round(sub.attendees.sum() / sub.registrations.sum(), 2))
    return groups, s


def run_case(p, base):
    ch = {}
    ch["college_passes"] = dict(reach=p["colleges"] * p["reach_per_college"],
                                regs=round(p["colleges"] * p["reach_per_college"] * p["college_conv"]))
    ch["ambassadors"] = dict(reach=p["ambassadors"] * p["ambassador_reach_each"],
                             regs=p["ambassadors"] * p["regs_per_ambassador"])
    ch["search_listings"] = dict(reach=p["searchers"], regs=round(p["searchers"] * p["search_conv"]))
    ch["paid_retarget"] = dict(reach=p["paid_reach"], regs=round(BUDGET["paid_retarget"] / p["paid_cost_per_reg"]))
    first_wave = sum(c["regs"] for c in ch.values())          # referrals build on everyone else's registrants
    sharers = first_wave * p["share_rate"]
    ch["referrals"] = dict(reach=round(sharers * p["invites_per_sharer"]), regs=round(sharers * p["friends_per_sharer"]))

    for g, c in ch.items():
        show0 = base[g]["show_up"]
        c["show_up"] = round(min(show0 + p["show_up_uplift"], SHOW_UP_CAP), 2)
        c["attendees"] = round(c["regs"] * c["show_up"])
        c["attendees_at_2025_show_up"] = round(c["regs"] * show0)
        c["spend"] = BUDGET[g]
        c["cost_per_reg"] = round(c["spend"] / c["regs"])
        c["cost_per_attendee"] = round(c["spend"] / c["attendees"])

    regs = sum(c["regs"] for c in ch.values())
    reg_att = sum(c["attendees"] for c in ch.values())
    total = reg_att + p["walk_ins"]
    return dict(channels=ch, reach=sum(c["reach"] for c in ch.values()), registrations=regs,
                show_up=round(reg_att / regs, 3), registered_attendees=reg_att, walk_ins=p["walk_ins"],
                verified_attendees=total, cost_per_attendee=round(TOTAL_BUDGET / total),
                reach_to_reg=round(regs / sum(c["reach"] for c in ch.values()), 4),
                sensitivity_5pts_show_up=round(regs * 0.05),
                peak_day=round(total * PEAK_DAY_SHARE),
                fits_capacity=total * PEAK_DAY_SHARE <= VENUE_CAPACITY_PER_DAY)


def status_quo(base, summary):
    """2025 channel mix scaled to the new budget with diminishing returns."""
    f = (TOTAL_BUDGET / summary["spend_inr"]) ** STATUS_QUO_ELASTICITY
    per = {g: round(v["attendees"] * f) for g, v in base.items()}
    total = round(sum(v["attendees"] for v in base.values()) * f) + summary["verified_walk_ins"]
    return per, total


def contributions(case, base, sq_per, case_name, walk_ins_2025):
    """Extra attendees per bet vs the status quo. Bet 1 = show-up lift across all channels."""
    ch = case["channels"]
    c = {g: ch[g]["attendees_at_2025_show_up"] - sq_per[g] for g in GROUPS}
    c["search_listings"] += case["walk_ins"] - walk_ins_2025      # walk-ins credited to listings / on-ground
    c["no_show_programme"] = case["registered_attendees"] - sum(ch[g]["attendees_at_2025_show_up"] for g in GROUPS)
    return c


def main():
    base, summary = load_baseline()
    sq_per, sq_total = status_quo(base, summary)
    results = {"status_quo_at_new_budget": sq_total, "baseline_2025": summary, "channel_groups_2025": base,
               "budget": BUDGET, "assumptions": ASSUMPTIONS}
    for name, p in ASSUMPTIONS.items():
        case = run_case(p, base)
        contrib = contributions(case, base, sq_per, name, summary["verified_walk_ins"])
        case["contributions_vs_status_quo"] = contrib
        assert sq_total + sum(contrib.values()) == case["verified_attendees"], "decomposition must add up"
        results[name] = case

    bets = []
    for g in CONFIDENCE:
        extra = results["base"]["contributions_vs_status_quo"][g]
        per_k = extra / (BUDGET[g] / 1000)
        bets.append(dict(bet=BET_NAMES[g], key=g, budget=BUDGET[g],
                         extra_base=extra, extra_stretch=results["stretch"]["contributions_vs_status_quo"][g],
                         extra_per_1k=round(per_k, 1), confidence=CONFIDENCE[g], score=round(per_k * CONFIDENCE[g], 1)))
    bets.sort(key=lambda x: -x["score"])
    results["ranked_bets"] = bets

    (OUT / "model_results.json").write_text(json.dumps(results, indent=2, default=int))
    write_summary(results)
    print((OUT / "model_summary.md").read_text())


def write_summary(r):
    b, s = r["base"], r["stretch"]
    L = ["# Model summary", "",
         f"Status quo (2025 mix at ₹{TOTAL_BUDGET:,}): **{r['status_quo_at_new_budget']:,}** verified attendees", "",
         "| Funnel | Base | Stretch |", "|---|---|---|",
         f"| People reached | {b['reach']:,} | {s['reach']:,} |",
         f"| Registrations | {b['registrations']:,} | {s['registrations']:,} |",
         f"| Reach → registration | {b['reach_to_reg']:.1%} | {s['reach_to_reg']:.1%} |",
         f"| Show-up rate | {b['show_up']:.0%} | {s['show_up']:.0%} |",
         f"| Walk-ins | {b['walk_ins']} | {s['walk_ins']} |",
         f"| **Verified attendees** | **{b['verified_attendees']:,}** | **{s['verified_attendees']:,}** |",
         f"| Cost per attendee | ₹{b['cost_per_attendee']} | ₹{s['cost_per_attendee']} |",
         f"| ±5 pts show-up | ±{b['sensitivity_5pts_show_up']} | ±{s['sensitivity_5pts_show_up']} |",
         f"| Peak day vs {VENUE_CAPACITY_PER_DAY:,} capacity | {b['peak_day']:,} | {s['peak_day']:,} |",
         "", "## Ranked bets", "",
         "| Rank | Bet | Budget | Extra (base / stretch) | Per ₹1k | Confidence | Score |", "|---|---|---|---|---|---|---|"]
    for i, x in enumerate(r["ranked_bets"], 1):
        L.append(f"| {i} | {x['bet']} | ₹{x['budget']:,} | +{x['extra_base']} / +{x['extra_stretch']} | {x['extra_per_1k']} | {x['confidence']} | {x['score']} |")
    pb, ps = b["contributions_vs_status_quo"]["paid_retarget"], s["contributions_vs_status_quo"]["paid_retarget"]
    L += ["", f"Paid social + creators cut: {pb} (base) / {ps} (stretch) attendees vs status quo.", "",
          "## Channel detail (base)", "", "| Group | Spend | Reach | Regs | Show-up | Attendees | ₹/attendee |", "|---|---|---|---|---|---|---|"]
    for g, c in b["channels"].items():
        L.append(f"| {g} | ₹{c['spend']:,} | {c['reach']:,} | {c['regs']:,} | {c['show_up']:.0%} | {c['attendees']:,} | ₹{c['cost_per_attendee']} |")
    (OUT / "model_summary.md").write_text("\n".join(L) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
