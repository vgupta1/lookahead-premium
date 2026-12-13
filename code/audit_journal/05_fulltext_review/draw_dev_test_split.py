#!/usr/bin/env python3
"""Draw the development / sealed-test split for the full-text extraction (protocol §9).

Population: the corpus rows that have a main PDF (arrival_checks_2026-10-27.csv), minus the
hand-labelled development papers, which are development papers by construction and must
never enter the test set. From the sorted population, `random.Random(SEED).sample` draws 40
rows: the first 20 are DEV, the next 20 are TEST. The first 12 DEV rows are the pilot papers
(VG, 2026-12-13: exactly 12, no redraw for a paper that turns out to have no experiment).

The test set is SEALED: its papers are extracted with everyone else's in the full run, but
no prompt, rule or model choice may be tuned on them; they are read by a human once, blind,
for the accuracy estimate. Re-running this script reproduces the file byte for byte.

Output: data/audit_journal/05_fulltext_review/dev_test_split_2026-12-13.csv
"""
import csv, random
from pathlib import Path

SEED = 20261213
N_DEV, N_TEST, N_PILOT = 20, 20, 12
HAND = {"SF0089": "E&G, hand-labelled pilot paper", "SF0270": "PyEPO, hand-labelled pilot paper"}
OUTSIDE_CORPUS = {"SEED-JAIR": "PredOpt survey (papers/Mandi2024_JAIRSurveyBenchmark.pdf), hand-labelled pilot paper; not a corpus row"}

REPO = Path(__file__).resolve().parents[3]
ARRIVALS = REPO / "data" / "audit_journal" / "04_retrieve" / "arrival_checks_2026-10-27.csv"
OUT = REPO / "data" / "audit_journal" / "05_fulltext_review" / "dev_test_split_2026-12-13.csv"


def main():
    rows = [r["row_id"] for r in csv.DictReader(open(ARRIVALS)) if r["main_sha256"]]
    assert len(rows) == len(set(rows)) == 316, len(rows)
    population = sorted(r for r in rows if r not in HAND)
    drawn = random.Random(SEED).sample(population, N_DEV + N_TEST)
    out = [{"row_id": r, "set": "dev_hand", "draw_order": "", "pilot": "yes", "note": n}
           for r, n in {**HAND, **OUTSIDE_CORPUS}.items()]
    for k, r in enumerate(drawn):
        out.append({"row_id": r, "set": "dev" if k < N_DEV else "test", "draw_order": k + 1,
                    "pilot": "yes" if k < N_PILOT else "no", "note": ""})
    with open(OUT, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["row_id", "set", "draw_order", "pilot", "note"])
        w.writeheader()
        w.writerows(out)
    print(f"population {len(population)}; seed {SEED}; wrote {OUT.name}: "
          f"{N_DEV} dev ({N_PILOT} pilot), {N_TEST} test, {len(HAND) + len(OUTSIDE_CORPUS)} hand papers")


if __name__ == "__main__":
    main()
