#!/usr/bin/env python3
"""Shared quote-verification engine for the pass-1 and pass-2 validators.

Page text uses the SAME extraction as code/audit_journal/04_retrieve/check_arrivals.py:
`pdftotext <pdf> -`, pages split on form feeds, cached by the file's sha256 in
papers/journal/_text_cache/. A PDF not already in that cache is cached in
_text_cache_pilot/ beside it, so the corpus cache holds only corpus papers.

Normalization (protocol §9): Unicode NFC, then ligatures/quotes/dashes, then whitespace
collapse. A dehyphenated match (line-break hyphens removed) is accepted and reported.

A match with the f-ligatures dropped is accepted and reported too (added 2026-12-13). The
text layer the API hands the model can lose ligature glyphs that pdftotext keeps: on
SW0072 the model read, and faithfully quoted, "specifc" and "fnal" where pdftotext gives
"specific" and "final". Both sides are compared with each f, and any f, i or l letters
right after it, reduced to a single f; the offset reported is still a position in the
normalized page text.
"""
import hashlib, re, subprocess, unicodedata
from pathlib import Path

HERE = Path(__file__).resolve()
REPO = HERE.parents[3]                      # lookahead-premium-code/
ROOT = REPO.parent                          # Look Ahead Premium/
CACHE = ROOT / "papers" / "journal" / "_text_cache"
PILOT_CACHE = ROOT / "papers" / "journal" / "_text_cache_pilot"

LIGATURES = {"\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi",
             "\ufb04": "ffl", "\ufb05": "st", "\ufb06": "st",
             "\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"',
             "\u2013": "-", "\u2014": "-", "\u00ad": "-"}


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


_F_LIGATURE = re.compile(r"f[fil]+")


def drop_f_ligatures(s):
    """Reduce an f and the f, i, l letters that follow it to a single f. Returns (text, starts):
    starts[k] is the position in s of the k-th character of the result, with len(s) appended.
    The rule is deliberately idempotent: a text that already lost its ligatures ("ofine" for
    "offline") and the intact text reduce to the same string ("ofne")."""
    out, starts, pos = [], [], 0
    for m in _F_LIGATURE.finditer(s):
        out.append(s[pos:m.start()])
        starts.extend(range(pos, m.start()))
        out.append("f")
        starts.append(m.start())
        pos = m.end()
    out.append(s[pos:])
    starts.extend(range(pos, len(s) + 1))
    return "".join(out), starts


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
    frag3, (page3, starts) = drop_f_ligatures(frag)[0], drop_f_ligatures(page)
    i = page3.find(frag3)
    if i >= 0:
        return True, starts[i], "ligatures_dropped"
    return False, -1, "not_found"


class QuoteChecker:
    """Checks evidence fragments against mapped PDFs; collects report rows."""

    def __init__(self, pdf_map):
        self.pdf_map = dict(pdf_map)
        self._pages = {}
        self.rows = []
        self.failures = 0

    def pages(self, name):
        if name not in self._pages:
            self._pages[name] = pages_text(self.pdf_map[name])
        return self._pages[name]

    def check(self, location, ev):
        """ev: an evidence object (dict). Checks quote/equation fragments; logs others unchecked."""
        et = ev.get("evidence_type")
        if et not in ("quote", "equation"):
            self.rows.append({"location": location, "evidence_type": et, "pdf_file": "",
                              "page": "", "ok": "", "offset": "", "variant": "unchecked"})
            return True
        fragment = ev.get("evidence", "")
        if et == "equation":
            fragment = fragment.split(" :: ")[0]
        name, page_no = ev.get("pdf_file", ""), ev.get("page")
        if name not in self.pdf_map:
            print(f"VERIFY: {location}: no --pdf mapping for {name!r}")
            self.failures += 1
            self.rows.append({"location": location, "evidence_type": et, "pdf_file": name,
                              "page": page_no, "ok": False, "offset": -1, "variant": "no_pdf_mapping"})
            return False
        pages = self.pages(name)
        if not isinstance(page_no, int) or not (1 <= page_no <= len(pages)):
            print(f"VERIFY: {location}: page {page_no} out of range 1..{len(pages)} for {name}")
            self.failures += 1
            self.rows.append({"location": location, "evidence_type": et, "pdf_file": name,
                              "page": page_no, "ok": False, "offset": -1, "variant": "page_out_of_range"})
            return False
        ok, offset, variant = check_fragment(fragment, pages[page_no - 1])
        if not ok:
            print(f"VERIFY: {location}: fragment not found on {name} page {page_no}")
            self.failures += 1
        self.rows.append({"location": location, "evidence_type": et, "pdf_file": name,
                          "page": page_no, "ok": ok, "offset": offset, "variant": variant})
        return ok

    def write_report(self, out_path):
        import csv
        with open(out_path, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["location", "evidence_type", "pdf_file", "page",
                                              "ok", "offset", "variant"])
            w.writeheader()
            w.writerows(self.rows)


def parse_pdf_args(specs):
    m = {}
    for spec in specs:
        name, _, path = spec.partition("=")
        m[name] = Path(path)
    return m
