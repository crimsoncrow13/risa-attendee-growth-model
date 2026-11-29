# Attendee Growth Model: Bengaluru College Fest

**RISA Labs Growth APM assignment, Challenge A (Attendee Growth)**
Isha Singh Munda · IIT (BHU) Varanasi

This repo holds the quantitative model behind my 3-slide strategy and the working Growth Center app (dashboard, campaign and task manager, AI copilot). The model answers: how many people can we get to *actually attend* a college fest in Bengaluru on a ₹3L marketing budget, and which five bets get us there.

| | Base | Stretch |
|---|---|---|
| Verified attendees | **2,944** | **4,508** |
| Registrations | 3,352 | 4,916 |
| Show-up rate | 83% | 87% |
| Cost per attendee | ₹102 | ₹67 |

Reference point: the 2025 dataset fest got **2,050** verified attendees on ₹2.74L (₹134 each). Keeping the 2025 channel mix at ₹3L would give about **2,158**.

---

## What is in this repo

1. **Growth model** (`src/`): the numbers behind the 3 slides (base 2,944 / stretch 4,508 attendees).
2. **Growth Center app** (`streamlit_app.py`, `growth_center/`): the working dashboard, campaign and task manager, and embedded AI copilot (Part 2). See [Part 2: Growth Center](#part-2-growth-center).

```
streamlit_app.py        # the app (Overview, Campaigns & diagnosis, Decide, Manage, AI Copilot, 2026 plan)
growth_center/
  store.py              # SQLite store: imports the Excel pack, dedups, saves every edit, change log
  metrics.py            # snapshot-aware funnel, campaign KPIs, targets, projection, bottlenecks, rules, simulator
  copilot.py            # Gemini copilot: tool calling on the live database, confirm-before-write actions
tests/
  test_growth_center.py # checks the data rules, slide numbers, edit propagation and tool safety
src/
  parse_dataset.py      # (first version) rebuilt the tables from a PDF print of the dataset
  baseline_metrics.py   # 2025 funnel by channel, following the dataset's own rules
  growth_model.py       # base / stretch model, bet ranking, sensitivity, capacity check
data/
  raw/Attendee_Dataset.xlsx  # original assignment pack, kept unchanged for testing
  processed/            # clean CSVs used by the model scripts
outputs/                # model tables used on the slides
```

## How to run the model

```bash
pip install -r requirements.txt
python src/baseline_metrics.py   # 2025 baseline from data/processed
python src/growth_model.py       # base / stretch model -> outputs/
```

`parse_dataset.py` rebuilt `data/processed/` from a PDF print of the dataset (`pdftotext -layout` then `python src/parse_dataset.py data/raw/dataset.txt`). The processed CSVs are committed, and the app reads the original `.xlsx` directly and reproduces the same baseline (checked in `tests/`).

## Data handling (2025 baseline)

I first worked from a PDF print of the dataset, which prints each sheet column-group by column-group. `parse_dataset.py` finds each block by its header line, checks that column-blocks of the same table have equal row counts, and zips them back together using the stable IDs.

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


---

## Part 2: Growth Center

**Live app:** see `PRODUCT_LINK.md` · **Stack:** Streamlit + SQLite + Plotly + Google Gemini (`google-genai`), deployed on Streamlit Community Cloud (free).

The app loads the original Excel pack into SQLite, applies the same data rules as the model, and recalculates every view from the saved data. A **snapshot date** in the sidebar shows everything as it was known at the end of that day, so there is no future leakage and the right target version is used.

| Requirement | Where in the app |
|---|---|
| 1. Measure | **Overview**: identified people, registrations, verified attendees and spend vs the target version in effect; funnel; cumulative registrations and spend vs goal over time; run-rate projection to the event |
| 2. Diagnose | **Campaigns & diagnosis**: per-campaign KPIs (CTR, lead→registration, show-up, ₹/registration, ₹/attendee, share of spend vs attendees), rule status per campaign, weakest funnel stage vs the all-campaign average, daily drill-down |
| 3. Decide | **Decide**: ranked stop / change / scale / keep decisions with the evidence, one-click "Create task", budget reallocation simulator, editable thresholds |
| 4. Manage | **Manage**: task board (owners, due dates, status, priority), campaign plan (status, budget, targets), log spend, edit any source table, upload a changed workbook or reset to the original, change log. Every save updates all analytics |
| 5. AI copilot | **AI Copilot**: see below |

### Decision rules (slide 3, applied live)

| Metric | Scale (on track) | Change (watch) | Stop (act) |
|---|---|---|---|
| Cost per registration | ≤ ₹60 | ₹60–120 | > ₹120 |
| Show-up rate | ≥ 75% | 55–75% | < 55% |
| Cost per attendee | ≤ ₹100 | ₹100–150 | > ₹150 |

A campaign with two or more "act" signals is recommended for stop/cut, one for change, all "on track" for scale. Thresholds can be edited in the app. On the 2025 data this flags Paid Social and Creator Partners (₹274 and ₹337 per attendee, 50% show-up) and recommends scaling Student Referrals and Organic Search, which matches the deck.

### AI copilot: how it is grounded

The copilot does not get a canned summary. Gemini calls Python tools that read the **current** database on every question:

| Tool | Purpose |
|---|---|
| `get_overview`, `get_campaign_metrics`, `get_daily_trend` | Funnel, targets, KPIs and trends at any snapshot date |
| `get_bottlenecks`, `get_rule_status`, `get_recommendations` | Diagnosis and scale/change/stop verdicts with evidence |
| `query_data` | One read-only SQL `SELECT` for questions the other tools do not cover (write statements are rejected) |
| `calculate` | Exact arithmetic, so numbers are not done "in the model's head" |
| `simulate_budget_shift` | What-if budget moves (labelled as an assumption) |
| `list_tasks` | Current task board |
| `propose_task`, `propose_campaign_change` | Creates a **proposal only**; it is saved after the user clicks Confirm |

The system prompt requires it to cite numbers only from tool results, state the snapshot used, label assumptions, and say when the data cannot answer (for example attendee age, gender, college or city, ticket revenue, unique reach, causal impact, or actuals for the planned 2026 bets). The evidence panel under every answer shows each tool call and its result, so reviewers can check the numbers. Follow-up questions keep the chat history.

**Example workflow (insight → action):**
1. "Which campaign is the biggest problem and why?" → Paid Social: ₹93,000 spent (34% of all spend) for 340 of the 2,050 attendees (17%), ₹274 per attendee, 50% show-up.
2. "What if we move ₹40,000 of it to Student Referrals?" → simulator estimate, labelled as an assumption.
3. "Create a task for the owner to cap it by Friday." → proposal card → Confirm → task appears in Manage → Tasks.
4. "What is the show-up rate for students from Christ University?" → the data has no college field, so it says so and offers show-up by campaign instead.

### Setup

```bash
pip install -r requirements.txt
cp .streamlit/secrets.toml.example .streamlit/secrets.toml   # add a free Gemini key from aistudio.google.com
streamlit run streamlit_app.py
python tests/test_growth_center.py                            # 6 checks
```

On first run the app builds `data/app.db` from `data/raw/Attendee_Dataset.xlsx`. **Manage → Data → Reset** restores the original data; **Upload** imports a changed workbook with the same sheets.

**Deploy:** push to GitHub → share.streamlit.io → New app → this repo, `streamlit_app.py` → Advanced settings → Secrets: `GEMINI_API_KEY = "..."`.

### Testing done

- `tests/test_growth_center.py` checks: deduplication counts (2 spend, 4 status, 20 check-in import copies), the 2025 baseline (3,625 people, 2,800 registered, 2,050 verified attendees incl. 125 walk-ins, ₹2,74,000, 575 confirmed no-shows), per-channel figures used on the slides, no future leakage at early snapshots, that edits to spend and records change the analytics, that tasks are only written after confirmation, and that SQL tools are read-only.
- Every page was run at snapshots from 15 Jan (before any target change) to 20 Apr 2025.
- I tested the copilot's tools directly without the model. Run the example workflow above on the live app before submitting.

## Known limitations

- **App storage:** SQLite on Streamlit Community Cloud lasts while the app is running and is rebuilt from the original Excel if the app restarts. Use *Download current database* to keep a copy; a hosted database (e.g. Supabase) would make it permanent.
- **Projection** carries the last 14 days' registration rate to the event and applies an assumed show-up (default 70%, editable). It is not a forecast model.
- **Budget simulator** uses a fixed diminishing-returns assumption (elasticity 0.6), not fitted response curves.
- **Copilot** answers depend on Gemini's free tier (rate limits) and can still phrase things imperfectly; the evidence panel shows the exact data behind every answer.
- **Planned 2026 bets** (B01–B05) have budgets and target uplifts but no actuals, by design.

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

- Model: Python 3, pandas, poppler `pdftotext`.
- App: Streamlit (open source), SQLite, Plotly, Google Gemini API via `google-genai` (free tier, Google AI Studio key), Streamlit Community Cloud (free) for hosting.
- AI assistance: slides and the app code were built with Claude; I reviewed the logic, checked every headline number against the dataset and wrote the tests that verify them.
