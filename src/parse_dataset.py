"""
Rebuild the RISA "Attendee Dataset" tables from the Google Sheets PDF print.

The PDF prints every sheet column-group by column-group (all rows of the first
columns, then all rows of the next columns, ...). This script finds each block
by its header line, zips the blocks back together row by row, and writes one
clean CSV per source table into data/processed/.

Usage:
    pdftotext -layout "data/raw/Attendee_Dataset.pdf" data/raw/dataset.txt
    python src/parse_dataset.py data/raw/dataset.txt
"""
import csv
import re
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "data" / "processed"

# Header lines of each printed column-block, in the order they appear.
HEADERS = [
    "campaign_name owner_name activity_date impressions",             # 0 campaign_daily
    "campaign_name clicks reported_reach landing_page_sessions",      # 1
    "campaign_name registration_starts marketing_spend_inr platform", # 2
    "campaign_name activity_id campaign_id owner_id",                 # 3
    "person_name person_type first_seen_at first_touch_source",       # 4 people
    "person_name first_campaign_name owner_name person_id",           # 5
    "person_name first_campaign_id owner_id",                         # 6
    "person_name campaign_name owner_name",                           # 7 interactions
    "person_name occurred_at event_type",                             # 8
    "person_name detail",                                             # 9 (free text, not used)
    "person_name interaction_id person_id campaign_id owner_id",      # 10
    "person_name campaign_name owner_name",                           # 11 registrations
    "person_name registered_at registration_id person_id campaign_id",# 12
    "person_name owner_id",                                           # 13
    "person_name campaign_name owner_name",                           # 14 registration_history
    "person_name effective_at status history_id registration_id",     # 15
    "person_name person_id campaign_id owner_id",                     # 16
    "person_name campaign_name owner_name",                           # 17 checkins
    "person_name occurred_at result verification",                    # 18
    "person_name source event_id person_id registration_id",          # 19
    "person_name campaign_id owner_id",                               # 20
]

PERSON = r"[ELWNSX]\d{4}"   # E = registered, L = lead, W = walk-in, N/S/X = internal/staff/test
REG = r"RN?\d{4}"
CAMP = r"C\d\d"
OWNER = r"T\d\d"


def norm(line):
    return " ".join(line.replace("\f", " ").split())


def split_blocks(lines):
    starts, pos = [], 0
    for h in HEADERS:
        while norm(lines[pos]) != h:
            pos += 1
        starts.append(pos)
        pos += 1
    starts.append(len(lines))
    blocks = []
    for a, b in zip(starts, starts[1:]):
        rows = []
        for ln in lines[a:b]:
            t = norm(ln)
            if not t or re.match(r"^(campaign_name|person_name)\s", t):
                continue
            rows.append(t)
        blocks.append(rows)
    return blocks


def ids(line, pattern):
    return [t for t in line.split() if re.fullmatch(pattern, t)]


def first(line, pattern):
    found = ids(line, pattern)
    return found[0] if found else ""


def num(s):
    return int(s.replace(",", ""))


def build(blocks):
    t = {}
    t["campaign_daily"] = []
    for a, b, c, d in zip(*blocks[0:4]):
        m = re.search(r"(\d{4}-\d\d-\d\d)\s+(-?[\d,]+)$", a)
        clicks, reach, sessions = map(num, re.findall(r"-?[\d,]+", b)[-3:])
        m2 = re.search(r"(-?[\d,]+)\s+(-?[\d,]+)\s+(.*)$", c)
        t["campaign_daily"].append(dict(
            activity_id=first(d, r"[A-Z]{2}-C\d\d-\S+"), campaign_id=first(d, CAMP),
            owner_id=first(d, OWNER), activity_date=m.group(1), impressions=num(m.group(2)),
            clicks=clicks, reported_reach=reach, landing_page_sessions=sessions,
            registration_starts=num(m2.group(1)), marketing_spend_inr=num(m2.group(2)),
            platform=m2.group(3)))

    t["people"] = []
    for a, b, c in zip(*blocks[4:7]):
        m = re.search(r"\s(external|internal|staff|test)\s+(\d{4}-\d\d-\d\d \d\d:\d\d)\s+(\S+)$", " " + a)
        t["people"].append(dict(
            person_id=ids(b, PERSON)[-1], person_type=m.group(1), first_seen_at=m.group(2),
            first_touch_source=m.group(3), first_campaign_id=first(c, CAMP), owner_id=first(c, OWNER)))

    t["lead_interactions"] = []
    for b, c in zip(blocks[8], blocks[10]):
        m = re.search(r"(\d{4}-\d\d-\d\d \d\d:\d\d)\s+(\S+)$", b)
        t["lead_interactions"].append(dict(
            interaction_id=first(c, r"LI\d+"), person_id=first(c, PERSON), campaign_id=first(c, CAMP),
            occurred_at=m.group(1), event_type=m.group(2)))

    t["registrations"] = []
    for b in blocks[12]:
        t["registrations"].append(dict(
            registration_id=first(b, REG), person_id=first(b, PERSON), campaign_id=first(b, CAMP),
            registered_at=re.search(r"\d{4}-\d\d-\d\d \d\d:\d\d", b).group(0)))

    t["registration_history"] = []
    for b, c in zip(blocks[15], blocks[16]):
        m = re.search(r"(\d{4}-\d\d-\d\d \d\d:\d\d)\s+(\w+)\s+(RH\d+)\s+(" + REG + ")", b)
        t["registration_history"].append(dict(
            history_id=m.group(3), registration_id=m.group(4), effective_at=m.group(1),
            status=m.group(2), person_id=first(c, PERSON), campaign_id=first(c, CAMP)))

    t["checkins"] = []
    for b, c, d in zip(*blocks[18:21]):
        m = re.search(r"(\d{4}-\d\d-\d\d \d\d:\d\d)\s+(\w+)\s+(\w+)$", b)
        t["checkins"].append(dict(
            event_id=first(c, r"CHK\d+"), person_id=first(c, PERSON), registration_id=first(c, REG),
            occurred_at=m.group(1), result=m.group(2), verification=m.group(3),
            source=re.search(r"\s(manual|scanner)\s", f" {c} ").group(1), campaign_id=first(d, CAMP)))
    return t


def main(path):
    lines = Path(path).read_text(encoding="utf-8").split("\n")
    blocks = split_blocks(lines)
    # Column-blocks of the same table must have the same number of rows.
    for group in [(0, 1, 2, 3), (4, 5, 6), (7, 8, 10), (11, 12, 13), (14, 15, 16), (17, 18, 19, 20)]:
        sizes = {len(blocks[i]) for i in group}
        assert len(sizes) == 1, f"row mismatch in blocks {group}: {sizes}"
    OUT.mkdir(parents=True, exist_ok=True)
    for name, rows in build(blocks).items():
        with open(OUT / f"{name}.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
        print(f"{name:22s} {len(rows):6d} rows")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "data/raw/dataset.txt")
