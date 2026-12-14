#!/usr/bin/env python3
"""Validate a pass-1 extraction record (experiment enumeration) and verify its quotes.

Usage:
    python3 validate_pass1.py <record.json> --pdf <row_id_or_name>=<path/to/main.pdf> [...]

Each --pdf maps a name used in the record's evidence `pdf_file` fields to a PDF on disk.

Checks, in order:
  1. Structure: required keys, experiment_id format and sequence (E1..En),
     evidence objects complete, evidence_type in the closed vocabulary; each experiment
     carries metric_name and metric_type (ruling 12, 2026-12-12).
  2. Quotes: every evidence object with evidence_type "quote" (and the fragment before
     " :: " for "equation") must appear on its cited page of its named PDF, after
     ligature/whitespace normalization. A dehyphenated match (line-break hyphens removed)
     is accepted and reported as such.
  3. The verifier, not the model, records where on the page each quote was found
     (character offset into the normalized page text), for human navigation.

Page text uses the SAME extraction as code/audit_journal/04_retrieve/check_arrivals.py:
`pdftotext <pdf> -`, pages split on form feeds, cached by the file's sha256 in
papers/journal/_text_cache/. A PDF not already in that cache is cached in
_text_cache_pilot/ beside it, so the corpus cache holds only corpus papers.

Output: a verification report CSV beside the record (<record>.verify.csv) and a summary
on stdout. Exit code 0 only if the structure is valid and every checked fragment verified.
"""
import argparse, json, sys
from pathlib import Path

from quotecheck import QuoteChecker, parse_pdf_args

EVIDENCE_TYPES = {"quote", "equation", "absence", "insufficient_information"}
EVIDENCE_KEYS = {"value", "evidence_type", "evidence", "pdf_file", "page", "section"}
EXP_KEYS = {"experiment_id", "sections", "figures_tables", "problem_name", "dataset_name",
            "metric_name", "metric_type"}   # metric identity: ruling 12, 2026-12-12
ID_FIELDS = ("problem_name", "dataset_name", "metric_name", "metric_type")
METRIC_TYPES = {"regret-style", "solution-distance", "insufficient_information"}
TOP_KEYS = {"row_id", "pdf_files", "header", "experiments", "judgment_calls",
            "non_experiment_exhibits", "notes"}
ARTIFACT_KINDS = {"code repository", "data", "journal supplement", "other"}
EXHIBIT_KINDS = {"metric_validation"}

LIGATURES = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi",
             "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st",
             "’": "'", "‘": "'", "“": '"', "”": '"',
             "–": "-", "—": "-", "­": "-"}


def iter_evidence(rec):
    """Yield (location, evidence_object) for every evidence object in the record."""
    for i, ev in enumerate(rec.get("header", {}).get("artifact_urls") or []):
        if isinstance(ev, dict):
            yield f"header.artifact_urls[{i}]", ev
    for exp in rec.get("experiments", []):
        eid = exp.get("experiment_id", "?")
        for field in ID_FIELDS:
            ev = exp.get(field)
            if isinstance(ev, dict):
                yield f"{eid}.{field}", ev


def validate_structure(rec):
    errors = []
    missing = TOP_KEYS - rec.keys()
    if missing:
        errors.append(f"missing top-level keys: {sorted(missing)}")
    hdr = rec.get("header", {})
    for k in ("appendix_start_page", "separate_supplement", "artifact_urls"):
        if k not in hdr:
            errors.append(f"header missing {k}")
    urls = hdr.get("artifact_urls")
    if urls is not None:
        if not isinstance(urls, list):
            errors.append("header.artifact_urls must be a list")
        else:
            for i, ev in enumerate(urls):
                if ev.get("evidence_type") == "absence" and ev.get("artifact_kind") is None:
                    continue            # "none stated": the absence object has no kind
                if ev.get("artifact_kind") not in ARTIFACT_KINDS:
                    errors.append(f"header.artifact_urls[{i}]: artifact_kind {ev.get('artifact_kind')!r} not in {sorted(ARTIFACT_KINDS)}")
    for i, ex in enumerate(rec.get("non_experiment_exhibits") or []):
        if ex.get("kind") not in EXHIBIT_KINDS:
            errors.append(f"non_experiment_exhibits[{i}]: kind {ex.get('kind')!r} not in {sorted(EXHIBIT_KINDS)}")
        if not ex.get("label"):
            errors.append(f"non_experiment_exhibits[{i}]: label required")
    exps = rec.get("experiments", [])
    if not isinstance(exps, list) or not exps:
        errors.append("experiments must be a non-empty list")
        exps = []
    for i, exp in enumerate(exps):
        want = f"E{i + 1}"
        if exp.get("experiment_id") != want:
            errors.append(f"experiment {i}: id {exp.get('experiment_id')!r}, expected {want!r}")
        missing = EXP_KEYS - exp.keys()
        if missing:
            errors.append(f"{exp.get('experiment_id', i)}: missing {sorted(missing)}")
        for k in ("sections", "figures_tables"):
            if k in exp and not isinstance(exp[k], list):
                errors.append(f"{exp.get('experiment_id', i)}.{k} must be a list")
        mt = exp.get("metric_type")
        if isinstance(mt, dict) and mt.get("value") not in METRIC_TYPES:
            errors.append(f"{exp.get('experiment_id', i)}.metric_type: value {mt.get('value')!r} not in {sorted(METRIC_TYPES)}")
        if "note" in exp and not isinstance(exp["note"], str):
            errors.append(f"{exp.get('experiment_id', i)}.note must be a string")
    all_ids = {e.get("experiment_id") for e in exps}
    for exp in exps:
        srw = exp.get("shares_runs_with")
        if srw is None:
            continue
        if not isinstance(srw, list):
            errors.append(f"{exp.get('experiment_id')}.shares_runs_with must be a list")
            continue
        for sid in srw:
            if sid == exp.get("experiment_id") or sid not in all_ids:
                errors.append(f"{exp.get('experiment_id')}.shares_runs_with: bad id {sid!r}")
    for loc, ev in iter_evidence(rec):
        missing = EVIDENCE_KEYS - ev.keys()
        if missing:
            errors.append(f"{loc}: evidence missing {sorted(missing)}")
        et = ev.get("evidence_type")
        if et not in EVIDENCE_TYPES:
            errors.append(f"{loc}: evidence_type {et!r} not in {sorted(EVIDENCE_TYPES)}")
        if et in ("quote", "equation"):
            if not isinstance(ev.get("page"), int) or ev["page"] < 1:
                errors.append(f"{loc}: page must be a positive int for evidence_type {et!r}")
        if "note" in ev and not isinstance(ev["note"], str):
            errors.append(f"{loc}: note must be a string")
    if not isinstance(rec.get("judgment_calls", []), list):
        errors.append("judgment_calls must be a list")
    return errors


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("record")
    ap.add_argument("--pdf", action="append", default=[],
                    metavar="NAME=PATH", help="map an evidence pdf_file name to a PDF on disk")
    args = ap.parse_args()

    rec = json.loads(Path(args.record).read_text())
    checker = QuoteChecker(parse_pdf_args(args.pdf))

    errors = validate_structure(rec)
    for e in errors:
        print(f"STRUCTURE: {e}")

    for loc, ev in iter_evidence(rec):
        checker.check(loc, ev)
    rows, failures = checker.rows, checker.failures

    out = Path(args.record).with_suffix(".verify.csv")
    checker.write_report(out)

    checked = [r for r in rows if r["variant"] != "unchecked"]
    print(f"\n{Path(args.record).name}: {len(errors)} structure errors; "
          f"{len(checked) - failures}/{len(checked)} fragments verified; report: {out.name}")
    sys.exit(1 if (errors or failures) else 0)


if __name__ == "__main__":
    main()
