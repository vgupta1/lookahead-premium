#!/usr/bin/env python3
"""Validate a pass-2 extraction record against the frozen pass-1 record, and verify quotes.

Usage:
    python3 validate_pass2.py <pass2.json> --pass1 <pass1.json> --pdf NAME=PATH [...]

Checks: experiments match the frozen IDs exactly; metric_name and metric_type are read from
the frozen pass-1 record and must not reappear here (ruling 12); sweeps carry sweep_ids
S1..Sn and type (a) claims cite them in sweep_links (ruling 17); closed vocabularies per field
(protocol §1.2, §1.4, §2, §4-§7, as ruled 2026-12-10 and 2026-12-12); conditional rules (ref_policy,
reference_solution, generator_block, deterministic-needs-quote, authors_describe_as);
sweeps and claim links reference frozen IDs; every quote/equation fragment appears on its
cited page (quotecheck.py engine). Writes <pass2>.verify.csv; exit 0 only if fully clean.
"""
import argparse, json, re, sys
from pathlib import Path

from quotecheck import QuoteChecker, parse_pdf_args

INSUF = "insufficient_information"
PRESUMPTION = "real data presumed stochastic (protocol §1.4, 2026-12-10)"
EV_TYPES = {"quote", "equation", "absence", "inference", "adjudication", INSUF}
EV_KEYS = {"value", "evidence_type", "evidence", "pdf_file", "page", "section"}

VOCAB = {
    "prediction_role": ({"objective coefficients", "constraint parameters", "both", "none"}, ()),
    "objective_in_prediction": ({"affine", "not affine", "unclear"}, ()),
    "setting": ({"offline", "online or bandit", "sequential"}, ()),
    "data_provenance": ({"synthetic", "real", "semi-synthetic"}, ()),
    "y_given_x": ({"stochastic", "deterministic", "mixed arms", "unknown"}, ()),
    "oracle": ({"look-ahead", "true-model", "none", "unknown", "not applicable"}, ()),
    "denominator": ({"look-ahead oracle cost", "true-model oracle cost",
                     "per-instance realized cost", "per-instance true-model cost",
                     "reference policy's look-ahead regret",
                     "reference policy's true-model regret", "reference policy's cost",
                     "evaluated policy's cost", "not stated",
                     "none", "unknown", "not applicable"}, ()),
    "ref_policy": ({"SAA (non-contextual training mean)", "random", "worst case",
                    "prediction-focused (two-stage MSE)"}, ("other",)),
    "aggregation": ({"ratio of sums", "mean of ratios", "mean", "sum", "cumulative",
                     "indicators", "population expectations", "unknown"}, ()),
    "metric_definition": ({"formula", "words only, exact", "partial", "none"}, ()),
    "optimization_sense": ({"minimize", "maximize"}, ()),
    "summary_over_replications": ({"mean", "median", "distribution plot", "single run",
                                   "unknown"}, ()),
    "optimal_value_can_change_sign": ({"yes", "no", "unknown", "not applicable"}, ()),
    "generator": ({"E&G shortest path", "E&G portfolio", "PyEPO shortest path",
                   "PyEPO knapsack", "PyEPO TSP", "PyEPO portfolio", "authors' own",
                   "unknown"}, ("other named generator",)),
    "generator_change": ({"unchanged", "parameters only", "functional form changed",
                          "unclear"}, ()),
    "generator_specified": ({"fully", "no"}, ("partially",)),
    "results_reported_as": ({"table", "plot only", "both", "prose only"}, ()),   # prose only: added 2026-12-14
    "library": ({"PyEPO", "predopt-benchmarks", "none stated"}, ("other named",)),
    "problem_type": ({"shortest path", "knapsack (incl. multi-dimensional)",
                      "TSP or routing", "matching or assignment", "portfolio",
                      "scheduling", "top-k or subset selection"}, ("other",)),
    "problem_origin": ({"real instance", "benchmark instance", "generated", "unclear"}, ()),
    "axis": ({"training-set size", "method or hyperparameter", "DGP parameter",
              "problem instance or size"}, ("other",)),
    "authors_describe_as": ({"conditional mean", "noise", "both", "unclear"}, ()),
}
BLOCKS = {
    "scope_and_data": ["predicted_quantity", "prediction_role", "objective_in_prediction",
                       "setting", "data_provenance", "y_given_x"],
    "metric": ["oracle", "denominator", "ref_policy",
               "aggregation", "metric_definition", "definition_cited_source",
               "reference_solution", "optimization_sense", "summary_over_replications",
               "optimal_value_can_change_sign"],
    "correction_feasibility": ["generator_specified", "results_reported_as",
                               "reported_precision"],
    "extras": ["library", "problem_type", "problem_origin"],
}
NULLABLE = {"ref_policy", "definition_cited_source", "reference_solution", "inspired_by",
            "reported_precision"}
CLAIM_TYPES = {"a", "b", "c", "d1", "d2", "e"}
NA = "not applicable"
MIXED_PRECISION = "mixed or stated in words"
# fields a solution-distance metric may leave empty (the prompt asks only for the reference
# solution, the aggregation and the summary over replications)
SOLUTION_DISTANCE_OPTIONAL = {"metric_definition", "optimization_sense", "optimal_value_can_change_sign"}
_PRECISION = re.compile(r"^(\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s*(?:$|[(;,])")


def canonical_value(field, value):
    """The vocabulary value a recorded value stands for (added 2026-12-14, from the model pilot).

    Models often copy a label together with the gloss the prompt prints after it
    ("generated (stylized structure, parameters random or arbitrary)" for "generated"), or
    add their own remark in parentheses. Those are the same answer and must be compared as
    one value. Rules, in order: an exact vocabulary value; the longest vocabulary value the
    text begins with, when a space or punctuation follows it; the one vocabulary value that
    begins with the text followed by " ("; a listed prefix ("other", "partially"). Anything
    else is returned unchanged. `reported_precision` is reduced to its leading number
    ("0.01", "1e-04" -> "0.0001", "1 (integers)" -> "1"); a precision given in words, or one
    that differs across tables, is MIXED_PRECISION."""
    if value is None or not isinstance(value, str):
        return value
    v = value.strip()
    if field == "reported_precision":
        m = _PRECISION.match(v)
        if not m:
            return MIXED_PRECISION
        x = float(m.group(1))
        return str(int(x)) if x >= 1 and x == int(x) else format(x, ".12f").rstrip("0").rstrip(".")
    if field not in VOCAB or v == INSUF:
        return v
    vals, prefixes = VOCAB[field]
    if v in vals:
        return v
    hits = [x for x in vals if v.startswith(x) and v[len(x):len(x) + 1] in (" ", "(", ":", ";", ",")]
    if hits:
        return max(hits, key=len)
    longer = [x for x in vals if x.startswith(v + " (")]
    if len(longer) == 1:
        return longer[0]
    for p in prefixes:
        if v.startswith(p):
            return p
    if field == "results_reported_as" and "prose" in v.lower():
        return "prose only"
    return v


def vocab_ok(field, value):
    if field not in VOCAB or value == INSUF:
        return True
    vals, prefixes = VOCAB[field]
    c = canonical_value(field, value)
    return c in vals or c in prefixes


class V:
    def __init__(self):
        self.errors = []
        self.evidence = []   # (location, evidence_object)

    def err(self, msg):
        self.errors.append(msg)

    def field(self, loc, field, ev, nullable=False):
        """Check one field's evidence object; register it for quote checking."""
        if ev is None:
            if not (nullable or field in NULLABLE):
                self.err(f"{loc}.{field}: null but not nullable")
            return
        if not isinstance(ev, dict):
            self.err(f"{loc}.{field}: not an evidence object")
            return
        if ev.get("value") == NA and "evidence_type" not in ev:
            return                      # a bare "not applicable" needs no evidence
        missing = EV_KEYS - ev.keys()
        if missing:
            self.err(f"{loc}.{field}: evidence missing {sorted(missing)}")
        et = ev.get("evidence_type")
        if et not in EV_TYPES:
            self.err(f"{loc}.{field}: evidence_type {et!r} invalid (note: 'repository' is reserved)")
        if et in ("quote", "equation") and (not isinstance(ev.get("page"), int) or ev["page"] < 1):
            self.err(f"{loc}.{field}: page must be a positive int for {et!r}")
        if not vocab_ok(field, ev.get("value")):
            self.err(f"{loc}.{field}: value {ev.get('value')!r} not in vocabulary")
        self.evidence.append((f"{loc}.{field}", ev))


def validate(rec, frozen_ids, frozen_types):
    v = V()
    got = [e.get("experiment_id") for e in rec.get("experiments", [])]
    if got != frozen_ids:
        v.err(f"experiment IDs {got} != frozen {frozen_ids}")

    for exp in rec.get("experiments", []):
        eid = exp.get("experiment_id", "?")
        for block, fields in BLOCKS.items():
            b = exp.get(block)
            if not isinstance(b, dict):
                v.err(f"{eid}: missing block {block}")
                continue
            for f in fields:
                v.field(f"{eid}.{block}", f, b.get(f), nullable=(
                    frozen_types.get(eid) == "solution-distance" and f in SOLUTION_DISTANCE_OPTIONAL))
        sd = exp.get("scope_and_data") or {}
        met = exp.get("metric") or {}
        gen = exp.get("generator_block")
        val = lambda blk, f: (blk.get(f) or {}).get("value") if isinstance(blk.get(f), dict) else None

        prov = val(sd, "data_provenance")
        if prov == "real":
            if gen not in (None, {}):
                v.err(f"{eid}: generator_block must be null for real data")
        elif prov in ("synthetic", "semi-synthetic"):
            if not isinstance(gen, dict):
                v.err(f"{eid}: generator_block required for {prov}")
            else:
                for f in ("generator", "generator_change", "inspired_by"):
                    v.field(f"{eid}.generator_block", f, gen.get(f))
        if val(sd, "y_given_x") == "deterministic" and prov in ("real", "semi-synthetic"):
            ev = sd.get("y_given_x") or {}
            if ev.get("evidence_type") != "quote":
                v.err(f"{eid}: y_given_x=deterministic on {prov} data requires quote evidence")
        yev = sd.get("y_given_x")
        if isinstance(yev, dict) and yev.get("evidence_type") == "adjudication" and (
                not str(yev.get("evidence", "")).startswith(PRESUMPTION)):
            v.err(f"{eid}: adjudication on y_given_x must begin with the presumption string")
        for f in ("metric_type", "metric_name"):
            if f in met:
                v.err(f"{eid}.metric.{f}: frozen in pass 1, must not appear in pass 2")
        mt = frozen_types.get(eid)
        if mt == "solution-distance":
            if (met.get("reference_solution") or {}) in (None, {}):
                v.err(f"{eid}: reference_solution required for solution-distance")
            for f in ("oracle", "denominator"):
                if val(met, f) != "not applicable":
                    v.err(f"{eid}.metric.{f}: must be 'not applicable' for solution-distance")
        elif mt == "regret-style":
            if (canonical_value("denominator", val(met, "denominator")) in ("reference policy's look-ahead regret",
                                            "reference policy's true-model regret",
                                            "reference policy's cost")
                    and met.get("ref_policy") is None):
                v.err(f"{eid}: ref_policy required for a reference-policy denominator")

    sweep_exp = {}
    for i, sw in enumerate(rec.get("sweeps", [])):
        loc = f"sweeps[{i}]"
        if sw.get("sweep_id") != f"S{i + 1}":
            v.err(f"{loc}: sweep_id {sw.get('sweep_id')!r}, expected 'S{i + 1}'")
        sweep_exp[sw.get("sweep_id")] = sw.get("experiment_id")
        if sw.get("experiment_id") not in frozen_ids:
            v.err(f"{loc}: experiment_id {sw.get('experiment_id')!r} not frozen")
        if not vocab_ok("axis", sw.get("axis")):
            v.err(f"{loc}: axis {sw.get('axis')!r} not in vocabulary")
        v.field(loc, "parameter_quote", sw.get("parameter_quote"))
        ada = sw.get("authors_describe_as")
        if sw.get("axis") == "DGP parameter":
            if ada is not None and isinstance(ada, dict):
                v.field(loc, "authors_describe_as", ada)
        elif ada is not None:
            v.err(f"{loc}: authors_describe_as only for DGP-parameter sweeps")
        if sw.get("presented") not in ("yes", "no"):
            v.err(f"{loc}: presented must be yes/no")

    seen_claim_keys = set()
    for i, cl in enumerate(rec.get("claims", [])):
        loc = f"claims[{i}]"
        key = (cl.get("quote"), cl.get("claim_type"))
        if key in seen_claim_keys:
            v.err(f"{loc}: duplicate (quote, claim_type) — one record per type, types distinct")
        seen_claim_keys.add(key)
        if cl.get("claim_type") not in CLAIM_TYPES:
            v.err(f"{loc}: claim_type {cl.get('claim_type')!r} invalid")
        if (cl.get("interpreted") is not None) != (cl.get("claim_type") == "c"):
            v.err(f"{loc}: interpreted set iff claim_type is c")
        locn = cl.get("location")
        if locn not in ("proximal", "distal"):
            v.err(f"{loc}: location {locn!r} invalid")
        links = cl.get("links") or []
        if locn == "proximal":
            if not links:
                v.err(f"{loc}: proximal claim needs links")
            for lid in links:
                if lid not in frozen_ids:
                    v.err(f"{loc}: link {lid!r} not frozen")
            if cl.get("pointer") is not None:
                v.err(f"{loc}: pointer is distal-only")
        else:
            if links:
                v.err(f"{loc}: distal claims are linked in code, not here")
        if cl.get("claim_type") in ("a", "b"):
            if not cl.get("axis"):
                v.err(f"{loc}: axis required for claim types a and b")
        elif cl.get("axis") is not None:
            v.err(f"{loc}: axis is for claim types a and b only")
        sl = cl.get("sweep_links")
        if cl.get("claim_type") == "a":
            if not isinstance(sl, list):
                v.err(f"{loc}: sweep_links (a list) required for claim type a")
            else:
                if not sl and not cl.get("note"):
                    v.err(f"{loc}: empty sweep_links needs a note saying why")
                for sid in sl:
                    if sid not in sweep_exp:
                        v.err(f"{loc}: sweep_links {sid!r} is not a recorded sweep")
                    elif locn == "proximal" and sweep_exp[sid] not in links:
                        v.err(f"{loc}: sweep {sid} belongs to {sweep_exp[sid]}, not a linked experiment")
        elif sl is not None:
            v.err(f"{loc}: sweep_links is for claim type a only")
        v.evidence.append((loc, {"value": "", "evidence_type": "quote",
                                 "evidence": cl.get("quote", ""),
                                 "pdf_file": cl.get("pdf_file", ""),
                                 "page": cl.get("page"), "section": cl.get("section", "")}))
    return v


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("record")
    ap.add_argument("--pass1", required=True)
    ap.add_argument("--pdf", action="append", default=[], metavar="NAME=PATH")
    args = ap.parse_args()

    rec = json.loads(Path(args.record).read_text())
    p1 = json.loads(Path(args.pass1).read_text())
    frozen = [e["experiment_id"] for e in p1["experiments"]]
    frozen_types = {e["experiment_id"]: (e.get("metric_type") or {}).get("value")
                    for e in p1["experiments"]}

    v = validate(rec, frozen, frozen_types)
    for e in v.errors:
        print(f"STRUCTURE: {e}")

    checker = QuoteChecker(parse_pdf_args(args.pdf))
    for loc, ev in v.evidence:
        checker.check(loc, ev)

    out = Path(args.record).with_suffix(".verify.csv")
    checker.write_report(out)
    checked = [r for r in checker.rows if r["variant"] != "unchecked"]
    print(f"\n{Path(args.record).name}: {len(v.errors)} structure errors; "
          f"{len(checked) - checker.failures}/{len(checked)} fragments verified; report: {out.name}")
    sys.exit(1 if (v.errors or checker.failures) else 0)


if __name__ == "__main__":
    main()
