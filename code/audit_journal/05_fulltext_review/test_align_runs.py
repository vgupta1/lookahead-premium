#!/usr/bin/env python3
"""Tests for align_runs.py on perturbed copies of the pilot records.

The pilot has one hand record per paper, so these tests check the matching and voting
mechanics, not how often model runs agree (that comes from the smoke run). Quote positions
come from the pilot's .verify.csv files, so the tests need no PDF: a fragment is "on its
page" when it is a substring of a verified pilot quote on that page.

Run:  python3 test_align_runs.py
"""
import copy, csv, json
from collections import defaultdict
from pathlib import Path

import align_runs as A
import validate_pass1, validate_pass2
from quotecheck import dehyphenate, normalize

PILOT = Path(__file__).resolve().parents[3] / "data" / "audit_journal" / "05_fulltext_review" / "pilot"
PAPERS = {"EG": ("pass1_SF0089_claude_2026-12-09", "pass2_SF0089_claude_2026-12-10"),
          "PYEPO": ("pass1_SF0270_claude_2026-12-09", "pass2_SF0270_claude_2026-12-10"),
          "JAIR": ("pass1_SEED-JAIR_claude_2026-12-09", "pass2_SEED-JAIR_claude_2026-12-10")}


class SubstringLocator:
    """Stands in for align_runs.Locator: positions from the pilot's verification reports."""

    def __init__(self):
        self.bases = defaultdict(list)

    def add(self, evidence, report_csv):
        rows = {r["location"]: r for r in csv.DictReader(open(report_csv))}
        for loc, ev in evidence:
            row = rows.get(loc)
            if not row or row["ok"] != "True":
                continue
            frag = ev["evidence"].split(" :: ")[0] if ev["evidence_type"] == "equation" else ev["evidence"]
            text = normalize(frag)
            if row["variant"] == "dehyphenated":
                text = dehyphenate(text)
            self.bases[(ev["pdf_file"], ev["page"])].append((int(row["offset"]), text))

    def locate(self, ev):
        et = (ev or {}).get("evidence_type")
        if et not in ("quote", "equation"):
            return True, None
        frag = ev.get("evidence", "")
        if et == "equation":
            frag = frag.split(" :: ")[0]
        for text in (normalize(frag), dehyphenate(normalize(frag))):
            for off, base in self.bases.get((ev.get("pdf_file"), ev.get("page")), []):
                i = base.find(text)
                if text and i >= 0:
                    return True, (ev["pdf_file"], ev["page"], off + i, off + i + len(text))
        return False, None


def load(key):
    f1, f2 = PAPERS[key]
    p1 = json.loads((PILOT / f"{f1}.json").read_text())
    p2 = json.loads((PILOT / f"{f2}.json").read_text())
    loc = SubstringLocator()
    loc.add(list(validate_pass1.iter_evidence(p1)), PILOT / f"{f1}.verify.csv")
    ids = [e["experiment_id"] for e in p1["experiments"]]
    types = {e["experiment_id"]: e["metric_type"]["value"] for e in p1["experiments"]}
    v = validate_pass2.validate(p2, ids, types)
    assert not v.errors, v.errors
    loc.add(v.evidence, PILOT / f"{f2}.verify.csv")
    return p1, p2, loc


def three(rec):
    return [copy.deepcopy(rec) for _ in range(3)]


def slot(voted, eid, block, field):
    return next(e for e in voted["experiments"] if e["experiment_id"] == eid)[block][field]


def set_value(rec, eid, block, field, value):
    next(e for e in rec["experiments"] if e["experiment_id"] == eid)[block][field]["value"] = value


def kinds(log):
    return [x["kind"] for x in log]


# ------------------------------------------------------------------ pass 1
def test_pass1_identity():
    for key in PAPERS:
        p1, _, loc = load(key)
        fz = A.align_pass1(three(p1), loc)
        assert fz["alignment"]["status"] == "frozen" and not fz["alignment"]["log"], key
        assert [e["experiment_id"] for e in fz["experiments"]] == [e["experiment_id"] for e in p1["experiments"]]
        for a, b in zip(fz["experiments"], p1["experiments"]):
            assert a["alignment"]["agreement"] == "unanimous"
            for f in ("sections", "figures_tables", "problem_name", "metric_name", "metric_type"):
                assert a[f] == b[f], (key, f)
        assert not validate_pass1.validate_structure(fz), validate_pass1.validate_structure(fz)


def test_pass1_reordered_relabelled_run():
    """A run that lists the experiments in another order, under other IDs, with other
    spellings of the labels and other names, yields the same frozen experiments. PyEPO's E4
    and E5 share every label and differ only in metric type."""
    p1, _, loc = load("PYEPO")
    r2 = copy.deepcopy(p1)
    r2["experiments"].reverse()
    n = len(r2["experiments"])
    old_to_new = {e["experiment_id"]: f"E{i + 1}" for i, e in enumerate(r2["experiments"])}
    for e in r2["experiments"]:
        e["experiment_id"] = old_to_new[e["experiment_id"]]
        e["figures_tables"] = [x.replace("Fig. ", "Figure ") for x in e["figures_tables"]]
        e["problem_name"]["value"] = "another phrasing of " + e["problem_name"]["value"]
        if e.get("shares_runs_with"):
            e["shares_runs_with"] = [old_to_new[s] for s in e["shares_runs_with"]]
    fz = A.align_pass1([copy.deepcopy(p1), r2, copy.deepcopy(p1)], loc)
    assert len(fz["experiments"]) == n and fz["alignment"]["status"] == "frozen"
    for k, e in enumerate(fz["experiments"]):
        ids = e["alignment"]["run_ids"]
        assert ids["1"] == ids["3"] == f"E{k + 1}" and ids["2"] == f"E{n - k}", ids
        assert e["alignment"]["agreement"] == "unanimous"
        assert e["problem_name"]["value"] == p1["experiments"][k]["problem_name"]["value"]
        assert e["figures_tables"] == p1["experiments"][k]["figures_tables"]
    e4, e5 = fz["experiments"][3], fz["experiments"][4]
    assert e4["figures_tables"] == e5["figures_tables"]
    assert (e4["metric_type"]["value"], e5["metric_type"]["value"]) == ("regret-style", "solution-distance")


def test_pass1_panel_letters_and_experiments_without_figures():
    """Found in the model pilot: one run writes 'Figure 3b' where another writes 'Figure 3', and an
    experiment reported only in prose is given different section names by different runs."""
    assert A.label_key("Figure 3b") == A.label_key("Fig. 3") == ("figure", "3")
    assert A.label_key("Figure A1(a)") == A.label_key("Figure A1") == ("figure", "a1")
    assert A.label_key("Table 2") != A.label_key("Figure 2") and A.label_key("Figure 10c") != A.label_key("Figure 1")
    p1, _, loc = load("EG")
    r2, r3 = copy.deepcopy(p1), copy.deepcopy(p1)
    for e in r2["experiments"]:
        e["figures_tables"] = [x + "b" for x in e["figures_tables"]]
    fz = A.align_pass1([copy.deepcopy(p1), r2, r3], loc)
    assert [e["alignment"]["agreement"] for e in fz["experiments"]] == ["unanimous", "unanimous"]
    runs = three(p1)
    for k, r in enumerate(runs):                 # no figure, and every run names the section differently
        r["experiments"][1]["figures_tables"] = []
        r["experiments"][1]["sections"] = [f"Appendix, wording {k}"]
    fz = A.align_pass1(runs, loc)
    assert len(fz["experiments"]) == 2 and fz["experiments"][1]["alignment"]["agreement"] == "unanimous"


def test_pass1_majority_and_single_run_experiments():
    p1, _, loc = load("JAIR")
    r2, r3 = copy.deepcopy(p1), copy.deepcopy(p1)
    del r2["experiments"][6]                         # run 2 misses E7: still frozen, by majority
    extra = copy.deepcopy(p1["experiments"][0])      # run 3 adds an experiment nobody else has
    extra.update(experiment_id="E8", figures_tables=["Table 99"], sections=["9.9"])
    r3["experiments"].append(extra)
    r3["experiments"][0]["figures_tables"].append("Figure 77")   # a label one run adds is not kept
    fz = A.align_pass1([copy.deepcopy(p1), r2, r3], loc)
    assert len(fz["experiments"]) == 7
    assert fz["experiments"][6]["alignment"]["agreement"] == "majority"
    assert "Figure 77" not in fz["experiments"][0]["figures_tables"]
    dropped = [x for x in fz["alignment"]["log"] if x["kind"] == "experiment_not_frozen"]
    assert len(dropped) == 1 and dropped[0]["run"] == 3 and dropped[0]["figures_tables"] == ["Table 99"]


def test_pass1_split_by_one_run():
    """One run merges two experiments that the other two keep apart: the two are frozen."""
    p1, _, loc = load("EG")
    r3 = copy.deepcopy(p1)
    merged = r3["experiments"][0]
    merged["figures_tables"] += r3["experiments"][1]["figures_tables"]
    del r3["experiments"][1]
    fz = A.align_pass1([copy.deepcopy(p1), copy.deepcopy(p1), r3], loc)
    assert len(fz["experiments"]) == 2
    assert [e["alignment"]["agreement"] for e in fz["experiments"]] == ["unanimous", "majority"]
    assert fz["experiments"][0]["figures_tables"] == p1["experiments"][0]["figures_tables"]


def test_pass1_nothing_found_twice():
    p1, _, loc = load("EG")
    runs = []
    for r in range(5):
        rec = copy.deepcopy(p1)
        for i, e in enumerate(rec["experiments"]):
            e["figures_tables"] = [f"Table {10 * r + i}"]
            e["sections"] = [f"{r}.{i}"]
        runs.append(rec)
    fz = A.align_pass1(runs[:3], loc)
    assert fz["alignment"]["status"] == "needs_further_runs" and not fz["experiments"]
    assert A.align_pass1(runs, loc)["alignment"]["status"] == "to_vg"
    runs[3], runs[4] = copy.deepcopy(runs[0]), copy.deepcopy(runs[0])    # runs 1, 4, 5 agree
    fz = A.align_pass1(runs, loc)
    assert fz["alignment"]["status"] == "frozen" and len(fz["experiments"]) == 2
    assert fz["alignment"]["runs_voting"] == [1, 2, 3, 4, 5]


# ------------------------------------------------------------------ pass 2: fields
def test_pass2_identity():
    for key in PAPERS:
        p1, p2, loc = load(key)
        v = A.align_pass2(p1, three(p2), loc)
        al = v["alignment"]
        assert al["further_runs"] == "not needed" and not al["unsettled"] and not al["log"], (key, al)
        assert len(v["sweeps"]) == len(p2["sweeps"]) and not v["single_run_claims"]
        assert len(v["claims"]) == len(p2["claims"]), key
        assert sorted(c["claim_type"] for c in v["claims"]) == sorted(c["claim_type"] for c in p2["claims"])
        rows = A.agreement_rows(v)
        assert rows and all(r["agreement"] == "unanimous" for r in rows), key
        for e, src in zip(v["experiments"], p2["experiments"]):
            for block in ("scope_and_data", "metric", "correction_feasibility", "extras"):
                for f, s in e[block].items():
                    want = src[block][f]["value"] if src[block].get(f) else None
                    assert s["value"] == want, (key, f)
        for s, src in zip(v["sweeps"], p2["sweeps"]):
            assert (s["sweep_id"], s["axis"]["value"]) == (src["sweep_id"], src["axis"])
        by_quote = defaultdict(list)
        for c in p2["claims"]:
            by_quote[(c["quote"], c["claim_type"])].append(c)
        for c in v["claims"]:
            src = by_quote[(c["quote"], c["claim_type"])][0]
            assert c["location"]["value"] == src["location"]
            if src["location"] == "proximal":
                assert c["links"] == src["links"], (key, c["claim_id"])
            assert c["sweep_links"] == src["sweep_links"], (key, c["claim_id"])


def test_field_majority_keeps_all_evidence():
    p1, p2, loc = load("EG")
    runs = three(p2)
    set_value(runs[2], "E1", "metric", "aggregation", "mean of ratios")
    s = slot(A.align_pass2(p1, runs, loc), "E1", "metric", "aggregation")
    assert s["agreement"] == "majority" and s["value"] == p2["experiments"][0]["metric"]["aggregation"]["value"]
    roles = {(tuple(e["runs"]), e["role"]) for e in s["evidence"]}
    assert roles == {((1, 2), "majority"), ((3,), "dissent")}, roles
    assert [e.get("primary") for e in s["evidence"] if e["role"] == "majority"] == [True]


def test_three_way_split_then_further_runs():
    p1, p2, loc = load("EG")
    runs = three(p2)
    set_value(runs[1], "E1", "metric", "aggregation", "mean of ratios")
    set_value(runs[2], "E1", "metric", "aggregation", "sum")
    set_value(runs[2], "E2", "metric", "oracle", "true-model")          # settled 2-1 by the base runs
    v3 = A.align_pass2(p1, runs, loc)
    s = slot(v3, "E1", "metric", "aggregation")
    assert s["value"] == A.UNKNOWN and s["agreement"] == "unsettled"
    assert v3["alignment"]["further_runs"] == "needed"
    assert v3["alignment"]["unsettled"] == ["E1.metric.aggregation"]
    r4, r5 = copy.deepcopy(p2), copy.deepcopy(p2)
    for r in (r4, r5):
        set_value(r, "E1", "metric", "aggregation", "mean of ratios")
        set_value(r, "E2", "metric", "oracle", "true-model")            # must not overturn a settled slot
    v5 = A.align_pass2(p1, runs + [r4, r5], loc)
    s = slot(v5, "E1", "metric", "aggregation")
    assert s["value"] == "mean of ratios" and s["agreement"] == "majority" and s["further_runs_used"]
    a, b = slot(v5, "E2", "metric", "oracle"), slot(v3, "E2", "metric", "oracle")
    assert all(a[k] == b[k] for k in ("value", "agreement", "evidence")) and "further_runs_used" not in a
    assert set(a["run_values"]) == {"1", "2", "3", "4", "5"}      # runs 4 and 5 are recorded, not counted
    assert v5["alignment"]["further_runs"] == "used"
    r4b = copy.deepcopy(r4)
    set_value(r4b, "E1", "metric", "aggregation", "cumulative")         # 1-2-1-1: still nothing
    v5b = A.align_pass2(p1, runs + [r4b, r5], loc)
    assert slot(v5b, "E1", "metric", "aggregation")["value"] == A.UNKNOWN
    assert v5b["alignment"]["further_runs"].startswith("used; unsettled")


def test_failed_quote_does_not_vote():
    p1, p2, loc = load("EG")
    runs = three(p2)
    f = next(k for k, ev in p2["experiments"][0]["metric"].items()
             if isinstance(ev, dict) and ev["evidence_type"] in ("quote", "equation") and k in A.VOCAB)
    runs[1]["experiments"][0]["metric"][f]["evidence"] = "a sentence that is not in the paper"
    v = A.align_pass2(p1, runs, loc)
    s = slot(v, "E1", "metric", f)
    assert s["agreement"] == "majority" and s["run_values"]["2"] == {
        "value": p2["experiments"][0]["metric"][f]["value"], "voted": False, "why": "quote not verified"}
    other = next(x for x in A.VOCAB[f][0] if x != p2["experiments"][0]["metric"][f]["value"])
    set_value(runs[2], "E1", "metric", f, other)       # now 1 verified vote each way: nothing settles
    assert slot(A.align_pass2(p1, runs, loc), "E1", "metric", f)["agreement"] == "unsettled"


def test_other_text_votes_on_category():
    p1, p2, loc = load("EG")
    runs = three(p2)
    for r, text in zip(runs, ("other (grid routing)", "other (routing on a grid)", "other (path problem)")):
        set_value(r, "E1", "extras", "problem_type", text)
    s = slot(A.align_pass2(p1, runs, loc), "E1", "extras", "problem_type")
    assert s["agreement"] == "unanimous" and s["value"] == "other (grid routing)"


def test_label_copied_with_its_gloss_is_the_same_answer():
    """Found in the model pilot: runs write 'generated (stylized structure, ...)' for 'generated',
    or describe a precision in different words. These are one answer, not a disagreement."""
    from validate_pass2 import canonical_value as cv, vocab_ok, MIXED_PRECISION
    assert cv("problem_origin", "generated (stylized structure, parameters random or arbitrary)") == "generated"
    assert cv("prediction_role", "none (the learned model replaces the solver)") == "none"
    assert cv("aggregation", "mean of ratios (per instance)") == "mean of ratios" and cv("aggregation", "mean (over instances)") == "mean"
    assert cv("denominator", "not stated (normalized, by what is not said)") == "not stated"
    assert cv("problem_type", "knapsack") == "knapsack (incl. multi-dimensional)"
    assert cv("generator", "authors' own (MNIST rendering)") == "authors' own"
    assert cv("axis", "other: training epochs") == "other" and cv("results_reported_as", "prose only (no table)") == "prose only"
    assert [cv("reported_precision", x) for x in ("0.01", "1e-04 (scientific)", "1 (integers)", "0.0001 (Table 3); 0.001 (Table 4)")] == ["0.01", "0.0001", "1", "0.0001"]
    assert cv("reported_precision", "3 significant figures in scientific notation") == MIXED_PRECISION
    assert vocab_ok("problem_origin", "real instance (constraints and parameters from the application)")
    assert not vocab_ok("problem_origin", "synthetic")
    p1, p2, loc = load("EG")
    runs = three(p2)
    set_value(runs[1], "E1", "extras", "problem_origin",
              p2["experiments"][0]["extras"]["problem_origin"]["value"] + " (stylized structure, parameters random or arbitrary)")
    old = p2["experiments"][0]["correction_feasibility"]["reported_precision"]
    for r, text in zip(runs, ("0.01", "0.01 (two decimals)", "1e-02")):
        r["experiments"][0]["correction_feasibility"]["reported_precision"] = {**(old or p2["experiments"][0]["extras"]["problem_origin"]), "value": text}
    v = A.align_pass2(p1, runs, loc)
    s = slot(v, "E1", "extras", "problem_origin")
    assert s["agreement"] == "unanimous" and s["value"] == p2["experiments"][0]["extras"]["problem_origin"]["value"]
    s = slot(v, "E1", "correction_feasibility", "reported_precision")
    assert s["agreement"] == "unanimous" and s["value"] == "0.01"


def test_conditional_field_voted_among_parent_majority():
    p1, p2, loc = load("EG")
    runs = three(p2)
    den = copy.deepcopy(p2["experiments"][0]["metric"]["denominator"])
    for r, pol in zip(runs, ("SAA (non-contextual training mean)", "SAA (non-contextual training mean)", None)):
        m = r["experiments"][0]["metric"]
        if pol:
            m["denominator"]["value"] = "reference policy's look-ahead regret"
            m["ref_policy"] = {**den, "value": pol}
    v = A.align_pass2(p1, runs, loc)
    assert slot(v, "E1", "metric", "denominator")["value"] == "reference policy's look-ahead regret"
    s = slot(v, "E1", "metric", "ref_policy")
    assert s["value"] == "SAA (non-contextual training mean)" and s["agreement"] == "majority"
    assert s["run_values"]["3"]["why"] == "parent value differs"


# ------------------------------------------------------------------ pass 2: sweeps
def test_sweeps_matched_on_printed_name_and_axis_voted():
    p1, p2, loc = load("EG")
    runs = three(p2)
    r2, r3 = runs[1], runs[2]
    deg2 = next(s for s in r2["sweeps"] if s["experiment_id"] == "E1" and s["parameter_quote"]["value"] == "deg")
    deg2["parameter_quote"]["value"] = "polynomial degree deg"
    deg2["axis"] = "problem instance or size"              # one run misreads the axis
    deg2["authors_describe_as"] = None
    r3["sweeps"].reverse()                                 # another order, hence other sweep IDs
    for i, s in enumerate(r3["sweeps"]):
        s["_old"], s["sweep_id"] = s["sweep_id"], f"S{i + 1}"
    remap = {s.pop("_old"): s["sweep_id"] for s in r3["sweeps"]}
    for c in r3["claims"]:
        if c.get("sweep_links"):
            c["sweep_links"] = [remap[x] for x in c["sweep_links"]]
    extra = copy.deepcopy(p2["sweeps"][0])
    extra.update(sweep_id=f"S{len(r2['sweeps']) + 1}")
    extra["parameter_quote"]["value"] = "batch size"       # a sweep only run 2 records
    r2["sweeps"].append(extra)
    v = A.align_pass2(p1, runs, loc)
    assert len(v["sweeps"]) == len(p2["sweeps"])
    deg = next(s for s in v["sweeps"] if s["experiment_id"] == "E1" and s["parameter_quote"]["value"] == "deg")
    assert deg["axis"]["value"] == "DGP parameter" and deg["axis"]["agreement"] == "majority"
    assert deg["alignment"]["agreement"] == "unanimous"
    assert deg["authors_describe_as"]["agreement"] == "majority"       # runs 1 and 3, the parent majority
    assert deg["alignment"]["run_sweep_ids"]["3"] != deg["alignment"]["run_sweep_ids"]["1"]
    assert [x for x in v["alignment"]["log"] if x["kind"] == "single_run_sweep"][0]["name"] == "batch size"
    for c, src in zip(sorted(v["claims"], key=lambda c: c["quote"] + c["claim_type"]),
                      sorted(p2["claims"], key=lambda c: c["quote"] + c["claim_type"])):
        assert c["sweep_links"] == src["sweep_links"], c["claim_id"]   # links follow the remapped IDs


def test_ambiguous_sweep_name_is_left_unmatched():
    p1, p2, loc = load("EG")
    runs = three(p2)
    e1 = [s for s in runs[0]["sweeps"] if s["experiment_id"] == "E1"]
    e1[1]["parameter_quote"]["value"], e1[2]["parameter_quote"]["value"] = "noise level", "noise width"
    for r in runs[1:]:
        s = [s for s in r["sweeps"] if s["experiment_id"] == "E1"]
        s[1]["parameter_quote"]["value"] = "noise"         # matches both of run 1's names
        del r["sweeps"][r["sweeps"].index(s[2])]
        for i, x in enumerate(r["sweeps"]):
            x["sweep_id"] = f"S{i + 1}"
        for c in r["claims"]:
            c["sweep_links"] = [] if c["claim_type"] == "a" else None
    v = A.align_pass2(p1, runs, loc)
    assert "ambiguous_sweep_name" in kinds(v["alignment"]["log"])
    names = [s["parameter_quote"]["value"] for s in v["sweeps"] if s["experiment_id"] == "E1"]
    assert "noise" in names and "noise level" not in names and "noise width" not in names


# ------------------------------------------------------------------ pass 2: claims
def _trim(c, k=4):
    words = c["quote"].split()
    c["quote"] = " ".join(words[: max(len(words) - 3, k)])


def test_claims_matched_by_position():
    p1, p2, loc = load("JAIR")
    runs = three(p2)
    for c in runs[1]["claims"]:
        _trim(c)                                    # run 2 quotes a shorter span of every sentence
    dropped = runs[2]["claims"].pop(0)              # run 3 misses the first claim
    runs[2]["claims"][0]["location"] = "distal" if runs[2]["claims"][0]["location"] == "proximal" else "proximal"
    only1 = copy.deepcopy(p2["experiments"][0]["scope_and_data"]["predicted_quantity"])
    runs[0]["claims"].append({"quote": only1["evidence"], "pdf_file": only1["pdf_file"], "page": only1["page"],
                              "section": only1["section"], "claim_type": "c", "interpreted": "no",
                              "location": "proximal", "pointer": None, "axis": None, "links": ["E1"],
                              "sweep_links": None})
    v = A.align_pass2(p1, runs, loc)
    assert len(v["claims"]) == len(p2["claims"])
    first = next(c for c in v["claims"] if c["quote"] == dropped["quote"])
    assert first["agreement"] == "majority" and set(first["run_quotes"]) == {"1", "2"}
    assert first["run_quotes"]["2"]["quote"] != first["run_quotes"]["1"]["quote"]
    second = next(c for c in v["claims"] if c["quote"] == p2["claims"][1]["quote"])
    assert second["location"]["agreement"] == "majority" and second["location"]["value"] == p2["claims"][1]["location"]
    assert len(v["single_run_claims"]) == 1 and v["single_run_claims"][0]["run"] == 1
    assert all(c["quote"] != only1["evidence"] for c in v["claims"])


def test_multi_typed_sentence_votes_each_type():
    p1, p2, loc = load("EG")
    quotes = [c["quote"] for c in p2["claims"]]
    twin = next(q for q in quotes if quotes.count(q) > 1)
    types = sorted(c["claim_type"] for c in p2["claims"] if c["quote"] == twin)
    runs = three(p2)
    runs[2]["claims"] = [c for c in runs[2]["claims"] if not (c["quote"] == twin and c["claim_type"] == types[1])]
    v = A.align_pass2(p1, runs, loc)
    got = {c["claim_type"]: c["agreement"] for c in v["claims"] if c["quote"] == twin}
    assert got == {types[0]: "unanimous", types[1]: "majority"}, got
    runs[1]["claims"] = [c for c in runs[1]["claims"] if not (c["quote"] == twin and c["claim_type"] == types[1])]
    v = A.align_pass2(p1, runs, loc)        # the second type is now one run's reading: not kept
    assert [c["claim_type"] for c in v["claims"] if c["quote"] == twin] == [types[0]]
    assert not v["single_run_claims"]       # the passage itself is recorded by all three runs


def test_type_split_then_further_runs():
    p1, p2, loc = load("JAIR")
    target = next(c for c in p2["claims"] if c["claim_type"] == "d1")
    runs = three(p2)

    def retype(rec, t):
        c = next(c for c in rec["claims"] if c["quote"] == target["quote"])
        c["claim_type"] = t
        c["interpreted"] = "yes" if t == "c" else None
    retype(runs[1], "d2")
    retype(runs[2], "c")
    v3 = A.align_pass2(p1, runs, loc)
    c = next(c for c in v3["claims"] if c["quote"] == target["quote"])
    assert c["claim_type"] == A.UNKNOWN and c["agreement"] == "unsettled"
    assert set(c["type_votes"]) == {"d1", "d2", "c"} and v3["alignment"]["further_runs"] == "needed"
    assert len(v3["claims"]) == len(p2["claims"])           # the sentence is not lost
    r4, r5 = copy.deepcopy(p2), copy.deepcopy(p2)
    retype(r4, "d2")
    retype(r5, "d2")
    v5 = A.align_pass2(p1, runs + [r4, r5], loc)
    c = next(c for c in v5["claims"] if c["quote"] == target["quote"])
    assert c["claim_type"] == "d2" and c["agreement"] == "majority" and c["further_runs_used"]
    if target["location"] == "proximal":
        assert c["links"] == target["links"]
    retype(r5, "e")
    v5 = A.align_pass2(p1, runs + [r4, r5], loc)
    c = next(c for c in v5["claims"] if c["quote"] == target["quote"])
    assert c["claim_type"] == A.UNKNOWN and v5["alignment"]["further_runs"].startswith("used; unsettled")


def test_links_voted_entry_by_entry():
    p1, p2, loc = load("PYEPO")
    target = next(c for c in p2["claims"] if c["location"] == "proximal" and len(c["links"]) >= 2)
    runs = three(p2)
    c2 = next(c for c in runs[1]["claims"] if c["quote"] == target["quote"] and c["claim_type"] == target["claim_type"])
    c2["links"] = c2["links"][:1] + ["E5"]
    if c2.get("sweep_links"):
        c2["sweep_links"] = c2["sweep_links"][:1]
    v = A.align_pass2(p1, runs, loc)
    c = next(c for c in v["claims"] if c["quote"] == target["quote"] and c["claim_type"] == target["claim_type"])
    assert c["links"] == target["links"] and c["sweep_links"] == target["sweep_links"]
    assert A.vote_entries({1: ["a", "b"], 2: ["b", "c"], 3: ["c", "a", "d"]}, 3) == ["a", "b", "c"]


def test_quote_with_dropped_ligatures_verifies():
    """The API's text layer can lose ligature glyphs (SW0072: 'specifc', 'fnal'); the model then
    quotes what it read. Such a quote verifies, at its position in the normalized page text."""
    from quotecheck import check_fragment, drop_f_ligatures
    page = "An efficient first\nstep. Whether the agent can reach a specific destination, in the final\noffline run."
    ok, off, variant = check_fragment("the agent can reach a specifc destination, in the fnal ofine run", page)
    assert ok and variant == "ligatures_dropped"
    assert off == normalize(page).index("the agent can reach")
    assert check_fragment("reach a specific destination", page)[2] == "exact"
    assert not check_fragment("reach a terrific destination", page)[0]
    from quotecheck import locate_fragment
    # pdftotext drops the glyphs of a displayed formula into the sentence, and writes accents apart
    page2 = "then we define the normalized test SPO loss of a previously trained ∑ntest \x02SPO (f̂ (x̃i ),c̃i ) model f̂ by Norm"
    ok, start, end, variant = locate_fragment("then we define the normalized test SPO loss of a previously trained model", page2)
    assert ok and variant == "words_in_order" and normalize(page2)[start:end].endswith("model") and start == 0
    assert locate_fragment("adopted from the work of Pogančić et al. (2020)", "was adopted from the work of Poganˇci´c et al. (2020).")[3] == "spacing_and_symbols"
    assert locate_fragment("considering different sectors of the market", "by considering di\x16erent sectors of the market")[3] == "spacing_and_symbols"
    assert not locate_fragment("then we define the normalized test loss of a newly trained model", page2)[0]
    assert not locate_fragment("SPO loss model", page2)[0]                 # too short for the loose variants
    text, starts = drop_f_ligatures("office file")
    assert text == "ofce fe" and starts == [0, 1, 4, 5, 6, 7, 10, 11]
    assert drop_f_ligatures("ofine")[0] == drop_f_ligatures("offline")[0] == "ofne"


def test_unverified_claim_quote_is_dropped():
    p1, p2, loc = load("EG")
    runs = three(p2)
    runs[0]["claims"][0]["quote"] = "words the paper does not contain"
    v = A.align_pass2(p1, runs, loc)
    assert "claim_quote_not_verified" in kinds(v["alignment"]["log"])
    assert len(v["claims"]) == len(p2["claims"])


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    for name, fn in tests:
        fn()
        print(f"ok  {name}")
    print(f"\nall {len(tests)} tests passed")
