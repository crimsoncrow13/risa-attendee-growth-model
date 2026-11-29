# Attendee Growth Model: Bengaluru College Fest

**RISA Labs Growth APM assignment, Challenge A (Attendee Growth)**
Isha Singh Munda · IIT (BHU) Varanasi

This repo holds the quantitative model behind my 3-slide strategy: how many people can we get to *actually attend* a college fest in Bengaluru on a ₹3L marketing budget, and which five bets get us there.

| | Base | Stretch |
|---|---|---|
| Verified attendees | **2,944** | **4,508** |
| Registrations | 3,352 | 4,916 |
| Show-up rate | 83% | 87% |
| Cost per attendee | ₹102 | ₹67 |

Reference point: the 2025 dataset fest got **2,050** verified attendees on ₹2.74L (₹134 each). Keeping the 2025 channel mix at ₹3L would give about **2,158**.

---

## Repo structure

```
src/
  parse_dataset.py      # rebuilds the 6 source tables from the Google Sheets PDF print
  baseline_metrics.py   # 2025 funnel by channel, following the dataset's own rules
  growth_model.py       # base / stretch model, bet ranking, sensitivity, capacity check
data/
  raw/                  # put the dataset PDF here (not committed, see .gitignore)
  processed/            # clean CSVs produced by parse_dataset.py
outputs/
  baseline_by_channel.csv
  baseline_summary.json
  model_results.json
  model_summary.md      # the tables used on the slides
```

## How to run

```bash
pip install -r requirements.txt
# 1. PDF -> text (needs poppler-utils: apt install poppler-utils / brew install poppler)
pdftotext -layout "data/raw/Attendee_Dataset.pdf" data/raw/dataset.txt
# 2. text -> clean CSVs
python src/parse_dataset.py data/raw/dataset.txt
# 3. 2025 baseline
python src/baseline_metrics.py
# 4. model
python src/growth_model.py
```

The processed CSVs and outputs are committed, so steps 3–4 run without the PDF.

## Data handling (2025 baseline)

The dataset is a Google Sheets PDF that prints each sheet column-group by column-group. `parse_dataset.py` finds each block by its header line, checks that column-blocks of the same table have equal row counts, and zips them back together using the stable IDs.

Rules applied, taken from the dataset's own guidance:

| Rule | Effect |
|---|---|
| Exact repeated source IDs are import retries | Removed 2 spend rows, 4 status versions, 20 check-ins |
| Targets apply to distinct **external** people | Internal, staff and test records excluded |
| Latest status version per registration | 2,500 still confirmed at the end |
| Attendance = admitted **and** verified check-in, distinct person | 2,050 verified attendees (1,925 registered + 125 walk-ins) |
| Spend = net posted debits less credits | ₹2,74,000 (vendor credits are negative) |
| Attribution = the campaign recorded on the registration | Walk-ins without a campaign stay unattributed |

### 2025 funnel by channel (D = from data)

| Channel | Spend | Registrations | Attendees | Show-up | ₹/reg | ₹/attendee |
|---|---|---|---|---|---|---|
| Student Referrals | ₹19,000 | 350 | 275 | 79% | 54 | 69 |
| Organic Search | ₹14,000 | 250 | 195 | 78% | 56 | 72 |
| College Partnerships | ₹31,000 | 450 | 385 | 86% | 69 | 81 |
| Community Groups | ₹16,000 | 200 | 165 | 82% | 80 | 97 |
| Campus Ambassadors | ₹42,000 | 520 | 390 | 75% | 81 | 108 |
| Paid Social | ₹93,000 | 680 | 340 | 50% | 137 | 274 |
| Creator Partners | ₹59,000 | 350 | 175 | 50% | 169 | 337 |

Key findings:
- Paid social and creators took **55% of spend** but delivered **27% of attendees**, and half their registrants never showed up.
- **575 people** were still confirmed at the end but did not come.
- 229 opt-outs against 1,400 nurture emails sent, so more email is not the answer.

## Model

For each channel group:

```
reach -> registrations -> verified attendees
attendees = registrations × show-up
show-up   = 2025 show-up of that channel (D) + no-show programme uplift (A), capped at 92%
```

Referrals are built on everyone else's registrants (share rate × friends who register per sharer).

### Budget (₹3,00,000)

| Bet | Budget | vs 2025 |
|---|---|---|
| College and club group passes | ₹75,000 | ₹31,000 |
| Tiered campus ambassadors | ₹55,000 | ₹42,000 |
| Search, listings and groups | ₹45,000 | ₹30,000 |
| Squad referral loop | ₹45,000 | ₹19,000 |
| Paid retargeting + micro-creators | ₹50,000 | ₹1,52,000 |
| No-show rescue programme | ₹30,000 | n/a |

### Assumptions (A)

| Driver | Base | Stretch | Check against 2025 |
|---|---|---|---|
| Partner colleges × reachable students × conversion | 35 × 1,000 × 2.8% | 45 × 1,000 × 3.2% | ₹77 / ₹52 per reg vs ₹69 |
| Ambassadors × registrations each | 45 × 15 | 55 × 17 | ₹81 / ₹59 per reg vs ₹81 |
| Searchers × conversion | 32,000 × 2.0% | 40,000 × 2.2% | ₹70 / ₹51 per reg vs ₹67 |
| Paid retargeting cost per registration | ₹140 | ₹110 | ₹137–169 in 2025 |
| Registrants who share × friends who register | 22% × 1.2 | 25% × 1.3 | n/a, new mechanic |
| Show-up uplift from no-show programme | +6 pts | +10 pts | 575 confirmed no-shows |
| Walk-ins | 150 | 250 | 125 in 2025 |
| Venue capacity per day | 5,000 | 5,000 | n/a |
| Share of attendees on the peak day | 70% | 70% | n/a |
| Status-quo scaling elasticity | 0.6 | n/a | n/a |

The base case is built so that unit costs are **no better than 2025**. The stretch case needs three named wins: 45 colleges signed, 25% of registrants sharing, and 87% show-up.

### City: Bengaluru

- Bengaluru Urban has **1,148 colleges**, the most of any district in India (AISHE 2023-24).
- About **5 lakh students** (A: 1,148 × 433, the AISHE 2023-24 average enrolment per college in Karnataka).
- Proven demand: Mount Carmel College's Cul-Ah fest reported about 10,000 footfall (Times of India).

### Bet ranking

Score = extra attendees per ₹1,000 (base) × confidence (A: 0.6–0.8, higher where 2025 data supports the mechanism).

| Rank | Bet | Extra (base / stretch) | Per ₹1k | Confidence | Score |
|---|---|---|---|---|---|
| 1 | No-show rescue | +202 / +434 | 6.7 | 0.8 | 5.4 |
| 2 | College and club group passes | +436 / +831 | 5.8 | 0.8 | 4.7 |
| 3 | Squad referral loop | +263 / +663 | 5.8 | 0.7 | 4.1 |
| 4 | Search, listings and groups | +157 / +449 | 3.5 | 0.6 | 2.1 |
| 5 | Tiered campus ambassadors | +94 / +289 | 1.7 | 0.6 | 1.0 |

The extra attendees add up exactly (the code asserts this):
- Base: 2,158 status quo + 1,152 from the bets − 366 from cutting paid = **2,944**
- Stretch: 2,158 + 2,666 − 316 = **4,508**

### Sensitivity and capacity

- ±5 points of show-up = ±168 (base) / ±246 (stretch) attendees.
- Stretch peak day ≈ 3,156, which fits under 5,000 per day.

## Known limitations

- The dataset is synthetic and from a different (fictional) fest, so it gives unit economics, not Bengaluru demand.
- Conversion and share rates for new mechanics (group passes, squad referrals) are assumptions to be tested in week 1–2 pilots.
- Diminishing returns are modelled simply (fixed elasticity for the status quo and capped show-up), not fitted.
- Attribution uses the campaign recorded on each registration. Multi-touch effects (for example an ambassador plus a referral) are not split.
- The Bengaluru student count is an estimate from the state average enrolment.

## Sources

- CampusFest 2025 Attendee Dataset (RISA Labs assignment pack; synthetic)
- AISHE 2023-24: Bengaluru Urban colleges (via Free Press Journal); Karnataka average enrolment (via Deccan Herald)
- Times of India (via inkl): Mount Carmel College Cul-Ah footfall

## Tools

Python 3, pandas, poppler `pdftotext`. Slides built in Claude.
