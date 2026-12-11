#!/usr/bin/env python3
"""Validate a pass-1 extraction record (experiment enumeration) and verify its quotes.

Usage:
    python3 validate_pass1.py <record.json> --pdf <row_id_or_name>=<path/to/main.pdf> [...]

Each --pdf maps a name used in the record's evidence `pdf_file` fields to a PDF on disk.

Checks, in order:
  1. Structure: required keys, experiment_id format and sequence (E1..En),
     evidence objects complete, evidence_type in the closed vocabulary.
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
import argparse, csv, hashlib, json, re, subprocess, sys, unicodedata
from pathlib import Path

HERE = Path(__file__).resolve()
REPO = HERE.parents[3]                      # lookahead-premium-code/
ROOT = REPO.parent                          # Look Ahead Premium/
CACHE = ROOT / "papers" / "journal" / "_text_cache"
PILOT_CACHE = ROOT / "papers" / "journal" / "_text_cache_pilot"

EVIDENCE_TYPES = {"quote", "equation", "absence", "insufficient_information"}
EVIDENCE_KEYS = {"value", "evidence_type", "evidence", "pdf_file", "page", "section"}
EXP_KEYS = {"experiment_id", "sections", "figures_tables", "problem_name", "dataset_name"}
TOP_KEYS = {"row_id", "pdf_files", "header", "experiments", "judgment_calls",
            "non_experiment_exhibits", "notes"}
ARTIFACT_KINDS = {"code repository", "data", "journal supplement", "other"}
EXHIBIT_KINDS = {"metric_validation"}

LIGATURES = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi",
             "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st",
             "’": "'", "‘": "'", "“": '"', "”": '"',
             "–": "-", "—": "-", "­": "-"}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def pages_text(path):
    """List of page texts, cached by the file's sha256 (same extraction as check_arrivals.py)."""
    h = sha256(path)
    for cache in (CACHE, PILOT_CACHE):
        cf = cache / f"{h}.txt"
        if cf.exists():
            return cf.read_text().split("\f")
    PILOT_CACHE.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(["pdftotext", str(path), "-"], capture_output=True, text=True, errors="replace")
    cf = PILOT_CACHE / f"{h}.txt"
    cf.write_text(r.stdout)
    return cf.read_text().split("\f")


def normalize(s):
    s = unicodedata.normalize("NFC", s)  # pdftotext may emit combining accents (e.g. c + hacek)
    for k, v in LIGATURES.items():
        s = s.replace(k, v)
    return re.sub(r"\s+", " ", s).strip()


def dehyphenate(s):
    # join words broken across lines: "opti- mization" -> "optimization" (after normalize)
    return re.sub(r"(\w)- (\w)", r"\1\2", s)


def check_fragment(fragment, page_text):
    """Return (ok, offset, variant). Offset is into the normalized page text."""
    frag, page = normalize(fragment), normalize(page_text)
    if not frag:
        return False, -1, "empty"
    i = page.find(frag)
    if i >= 0:
        return True, i, "exact"
    frag2, page2 = dehyphenate(frag), dehyphenate(page)
    i = page2.find(frag2)
    if i >= 0:
        return True, i, "dehyphenated"
    return False, -1, "not_found"


def iter_evidence(rec):
    """Yield (location, evidence_object) for every evidence object in the record."""
    for i, ev in enumerate(rec.get("header", {}).get("artifact_urls") or []):
        if isinstance(ev, dict):
            yield f"header.artifact_urls[{i}]", ev
    for exp in rec.get("experiments", []):
        eid = exp.get("experiment_id", "?")
        for field in ("problem_name", "dataset_name"):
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
    pdf_map = {}
    for spec in args.pdf:
        name, _, path = spec.partition("=")
        pdf_map[name] = Path(path)

    errors = validate_structure(rec)
    for e in errors:
        print(f"STRUCTURE: {e}")

    rows, failures = [], 0
    pages_cache = {}
    for loc, ev in iter_evidence(rec):
        et = ev.get("evidence_type")
        if et not in ("quote", "equation"):
            rows.append({"location": loc, "evidence_type": et, "pdf_file": "", "page": "",
                         "ok": "", "offset": "", "variant": "unchecked"})
            continue
        fragment = ev.get("evidence", "")
        if et == "equation":
            fragment = fragment.split(" :: ")[0]
        name = ev.get("pdf_file", "")
        page_no = ev.get("page")
        if name not in pdf_map:
            print(f"VERIFY: {loc}: no --pdf mapping for {name!r}")
            failures += 1
            rows.append({"location": loc, "evidence_type": et, "pdf_file": name, "page": page_no,
                         "ok": False, "offset": -1, "variant": "no_pdf_mapping"})
            continue
        if name not in pages_cache:
            pages_cache[name] = pages_text(pdf_map[name])
        pages = pages_cache[name]
        if not isinstance(page_no, int) or not (1 <= page_no <= len(pages)):
            print(f"VERIFY: {loc}: page {page_no} out of range 1..{len(pages)} for {name}")
            failures += 1
            rows.append({"location": loc, "evidence_type": et, "pdf_file": name, "page": page_no,
                         "ok": False, "offset": -1, "variant": "page_out_of_range"})
            continue
        ok, offset, variant = check_fragment(fragment, pages[page_no - 1])
        if not ok:
            print(f"VERIFY: {loc}: fragment not found on {name} page {page_no}")
            failures += 1
        rows.append({"location": loc, "evidence_type": et, "pdf_file": name, "page": page_no,
                     "ok": ok, "offset": offset, "variant": variant})

    out = Path(args.record).with_suffix(".verify.csv")
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["location", "evidence_type", "pdf_file", "page",
                                          "ok", "offset", "variant"])
        w.writeheader()
        w.writerows(rows)

    checked = [r for r in rows if r["variant"] != "unchecked"]
    print(f"\n{Path(args.record).name}: {len(errors)} structure errors; "
          f"{len(checked) - failures}/{len(checked)} fragments verified; report: {out.name}")
    sys.exit(1 if (errors or failures) else 0)


if __name__ == "__main__":
    main()
