#!/usr/bin/env python3
"""Tests for classify_run.py (session A, 2026-12-14). Synthetic papers, no records read.

1. Pointer resolution: sections, figure labels, problem names (also run together by
   pdftotext), whole-paper phrases, and a pointer that names nothing.
2. Gates in protocol order.
3. The bracket is computed over allocations of each paper's unknowns, so one unknown that
   decides both inclusion and contamination never yields an impossible outcome (VG's
   y_given_x example, 2026-12-14).
4. The worked example agreed with VG: 7 fixed papers, one vote, one silent and one review
   unknown give 40%; 40-50%, 40-60%, 40-70%.
5. Nesting on random papers: B(i) within B(i+ii) within B(i+ii+iii), point at the low end.
6. Pruning: unknowns on an experiment its other fields exclude cannot matter.
7. A silent aggregation on a metric with no denominator cannot be a ratio (P1).

Run: python3 test_classify_run.py   (also pytest-compatible)
"""
import os, random, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import classify_run as cr

LA = dict(oracle="look-ahead", denominator="look-ahead oracle cost", aggregation="ratio of sums")
CLEAN = dict(oracle="true-model", denominator="reference policy's true-model regret", aggregation="ratio of sums")
INC = dict(prediction_role="objective coefficients", setting="offline", objective_in_prediction="affine",
           y_given_x="stochastic")


def paper(pid, exps, claims=(), sweeps=()):
    """exps: list of (eid, fields) with fields a dict of field -> value, or ("vote", [values]) /
    ("silent", value) for an unknown. claims: dicts with type, links, location, sweep_links,
    interpreted, pointer."""
    p = cr.Paper(pid)
    p.n_runs = 3
    for eid, fields in exps:
        x = {"id": eid, "sections": fields.get("_sections", []), "figures_tables": fields.get("_figs", []),
             "problem_name": fields.get("_problem", ""), "dataset_name": fields.get("_dataset", ""),
             "metric_name": "", "metric_type": fields.get("_mtype", "regret-style"), "slots": {},
             "info": {"optimal_value_can_change_sign": "no", "problem_type": fields.get("_ptype")},
             "y_presumed": False}
        for f in cr.RULE_FIELDS:
            v = fields.get(f, {**INC, **LA}[f])
            if isinstance(v, tuple) and v[0] == "vote":
                x["slots"][f] = cr.make_slot(p, f, "unknown", "unsettled", v[1], f"{eid}.{f}")
            elif isinstance(v, tuple) and v[0] == "silent":
                x["slots"][f] = cr.make_slot(p, f, v[1], "unanimous", [v[1]], f"{eid}.{f}",
                                             no_denominator=(f == "aggregation" and fields.get("denominator") == "none"))
            else:
                x["slots"][f] = cr.Slot(v)
        p.exps.append(x)
    for sid, eid, axis in sweeps:
        p.sweeps.append({"id": sid, "exp": eid, "name": sid, "axis": cr.Slot(axis), "presented": "yes"})
    for i, c in enumerate(claims):
        loc = c.get("location", "proximal")
        t = c.get("type", "b")
        p.claims.append({"id": f"C{i + 1}", "quote": "", "page": 1, "section": "1",
                         "sweep_links": c.get("sweep_links", []), "single": False,
                         "type": cr.Slot(t), "location": cr.Slot(loc),
                         "interpreted": cr.Slot(c.get("interpreted", "yes" if t == "c" else None)),
                         "links": c.get("links") if loc == "proximal" else None,
                         "run_pointers": {r: c.get("pointer") for r in (1, 2, 3)} if loc == "distal" else {},
                         "run_links": {}, "further": False})
    return p


def headline(papers, pred="any", row="R2"):
    s, *_ = cr.classify_papers(papers)
    b = s["rows"][row][pred]
    f = lambda x: round(100 * x[0] / x[1]) if x[1] else None
    return f(b["point"]), [(f(b[k]["low"]), f(b[k]["high"])) for k, _ in cr.BRACKETS]


# ------------------------------------------------------------------ 1. pointers
def test_pointer_resolution():
    exps = [{"id": "E1", "sections": ["6", "6.1"], "figures_tables": ["Figure 4"],
             "problem_name": "shortest-path problem on a 5 × 5 grid", "dataset_name": "", "info": {}},
            {"id": "E2", "sections": ["6.2"], "figures_tables": ["Table 2", "Figure 5b"],
             "problem_name": "portfolio-selection problem", "dataset_name": "", "info": {}},
            {"id": "E3", "sections": ["7"], "figures_tables": [],
             "problem_name": "knapsack", "dataset_name": "", "info": {"problem_type": "knapsack (incl. multi-dimensional)"}}]
    r = cr.resolve_pointer
    assert r("In Section 6", exps) == ["E1", "E2"]                 # a generic pointer is not narrowed
    assert r("in §6.2", exps) == ["E2"]
    assert r("see Figure 5", exps) == ["E2"]                       # panels ignored
    assert r("Figures 4 and 5", exps) == ["E1", "E2"]
    assert r("the knapsack problem", exps) == ["E3"]
    assert r("numerical experiments on the shortest-path and portfoliooptimization problem", exps) == ["E1", "E2"]
    assert r("Empirical results presented in this article", exps) == ["E1", "E2", "E3"]
    assert r("several CIO problems", exps) == ["E1", "E2", "E3"]
    assert r("the test group", exps) is None
    assert r("for most problems other than the synthetic shortest path problem", exps) is None   # guard
    assert r(None, exps) is None


def test_unpointed_and_fallback():
    # a pointer that resolves to nothing falls back to the unpointed rule and marks the claim unpointed
    p = paper("P", [("E1", {"_problem": "shortest path"}), ("E2", {"_problem": "knapsack", **CLEAN})],
              claims=[{"type": "b", "location": "distal", "pointer": "the test group"},
                      {"type": "b", "location": "distal", "pointer": "the knapsack problem"}])
    s, er, claims, *_ = cr.classify_papers([p])
    c1, c2 = claims
    assert c1["pointed"] == "no" and c1["links"] == "E1,E2"
    assert c2["pointed"] == "yes" and c2["links"] == "E2" and c2["potentially_contaminated"] == "no"
    # row R1 drops the unpointed claim; R2 keeps it
    assert headline([p], row="R1")[0] == 0 and headline([p], row="R2")[0] == 100


# ------------------------------------------------------------------ 2. gates
def test_gate_order():
    def g(**f):
        return cr.gate({"slots": {k: cr.Slot(v) for k, v in {**INC, **f}.items()}}, {})
    assert g() is None
    assert g(prediction_role="none", setting="sequential") == "Gate A"
    assert g(setting="online or bandit", objective_in_prediction="not affine") == "offline"
    assert g(prediction_role="constraint parameters") == "scope"
    assert g(prediction_role="other (transition dynamics)") == "scope"     # P2
    assert g(objective_in_prediction="not affine", y_given_x="deterministic") == "scope"
    assert g(y_given_x="deterministic") == "Gate B"
    assert g(y_given_x="mixed arms") is None


# ------------------------------------------------------------------ 3. shared unknowns
def test_one_unknown_two_effects():
    """y_given_x unknown on the paper's only experiment: excluded, or included and contaminated;
    never included and clean."""
    w = paper("W", [("E1", {"y_given_x": ("silent", "unknown")})], claims=[{"type": "b", "links": ["E1"]}])
    atoms, allocs = cr.allocations(w)
    outs = {cr.outcome(w, A, "R2", "any") for A in allocs}
    assert outs == {"X", "C"}
    # with 4 contaminated and 4 clean fixed papers: low end 4/8 = 50% (W excluded), high 5/9
    base = [paper(f"C{i}", [("E1", {})], claims=[{"type": "b", "links": ["E1"]}]) for i in range(4)] + \
           [paper(f"K{i}", [("E1", CLEAN)], claims=[{"type": "b", "links": ["E1"]}]) for i in range(4)]
    pt, brs = headline(base + [w])
    assert pt == 50 and brs[1] == (50, 56)        # never 4/9 = 44%, which an impossible clean W would give


# ------------------------------------------------------------------ 4. VG's worked example
def test_worked_example_nested_brackets():
    fixed = [paper(f"C{i}", [("E1", {})], claims=[{"type": "b", "links": ["E1"]}]) for i in range(4)] + \
            [paper(f"K{i}", [("E1", CLEAN)], claims=[{"type": "b", "links": ["E1"]}]) for i in range(3)]
    # P: a vote unknown on aggregation (mean of ratios contaminates a TM-clean metric, F7)
    P = paper("P", [("E1", {**CLEAN, "aggregation": ("vote", ["ratio of sums", "mean of ratios"])})],
              claims=[{"type": "b", "links": ["E1"]}])
    # Q: the paper never says how instances combine
    Q = paper("Q", [("E1", {**CLEAN, "aggregation": ("silent", "unknown")})],
              claims=[{"type": "b", "links": ["E1"]}])
    # R: its only trend claim runs along a sweep with axis `other`
    R = paper("R", [("E1", {})], claims=[{"type": "a", "links": ["E1"], "sweep_links": ["S1"]}],
              sweeps=[("S1", "E1", "other")])
    pt, brs = headline(fixed + [P, Q, R])
    assert pt == 40 and brs == [(40, 50), (40, 60), (40, 70)], (pt, brs)


# ------------------------------------------------------------------ 5. nesting on random papers
def test_nesting_random():
    rng = random.Random(20261214)
    choices = [("vote", ["stochastic", "deterministic"]), ("silent", "unknown"), "stochastic", "deterministic"]
    for trial in range(20):
        papers = []
        for i in range(rng.randint(3, 8)):
            exps, claims, sweeps = [], [], []
            for j in range(rng.randint(1, 3)):
                f = {"y_given_x": rng.choice(choices),
                     "aggregation": rng.choice([("vote", ["ratio of sums", "mean of ratios"]),
                                                ("silent", "unknown"), "ratio of sums"]),
                     **rng.choice([LA, {k: v for k, v in CLEAN.items() if k != "aggregation"}])}
                exps.append((f"E{j + 1}", f))
                sweeps.append((f"S{j + 1}", f"E{j + 1}", rng.choice(["DGP parameter", "other", "training-set size"])))
                claims.append({"type": rng.choice(["a", "b", "d1", "e"]), "links": [f"E{j + 1}"],
                               "sweep_links": [f"S{j + 1}"]})
            papers.append(paper(f"T{trial}P{i}", exps, claims, sweeps))
        summary, *_ = cr.classify_papers(papers)       # once per trial; both shares read from it
        f = lambda x: round(100 * x[0] / x[1]) if x[1] else None
        for pred in ("any", "premium"):
            b = summary["rows"]["R2"][pred]
            pt, brs = f(b["point"]), [(f(b[k]["low"]), f(b[k]["high"])) for k, _ in cr.BRACKETS]
            if pt is None:
                continue
            prev = (pt, pt)
            for lo, hi in brs:
                assert lo == pt and lo <= prev[0] and hi >= prev[1], (trial, pred, pt, brs)
                prev = (lo, hi)


# ------------------------------------------------------------------ 6. pruning
def test_prune_dead_unknowns():
    p = paper("D", [("E1", {"objective_in_prediction": "not affine", "aggregation": ("silent", "unknown"),
                            "oracle": ("silent", "unknown")}),
                    ("E2", {})], claims=[{"type": "b", "links": ["E2"]}])
    cr.prune(p)
    atoms, allocs = cr.allocations(p)
    assert atoms == [] and len(allocs) == 1 and len(p.dead_atoms) == 2


# ------------------------------------------------------------------ 6b. solution-distance only
def test_solution_distance_only_outside_denominator():
    """VG, 2026-12-14: a paper whose only included experiments are solution-distance is left out of
    the headline count (not counted as clean)."""
    c = paper("C", [("E1", {})], claims=[{"type": "b", "links": ["E1"]}])
    k = paper("K", [("E1", CLEAN)], claims=[{"type": "b", "links": ["E1"]}])
    sd = paper("S", [("E1", {"_mtype": "solution-distance"}), ("E2", {"objective_in_prediction": "not affine"})],
               claims=[{"type": "b", "links": ["E1"]}])
    assert headline([c, k, sd])[0] == 50                  # 1/2, not 1/3
    s, *_ = cr.classify_papers([c, k, sd])
    assert s["side"]["sd_only_papers"] == [1, 1] and s["side"]["denominator_papers"] == [2, 2]


# ------------------------------------------------------------------ 6c. dissent check
def test_dissent_check():
    """A value settled 2 to 1 is flipped to the outvoted call's answer; the paper is reported when its
    outcome changes, and the record is left as voted afterwards."""
    p = paper("F", [("E1", {})], claims=[{"type": "b", "links": ["E1"]}])
    p.exps[0]["slots"]["objective_in_prediction"] = cr.make_slot(
        p, "objective_in_prediction", "affine", "majority", ["affine", "not affine", "affine"], "E1.objective_in_prediction")
    p.exps[0]["slots"]["oracle"] = cr.make_slot(
        p, "oracle", "look-ahead", "majority", ["look-ahead", "unknown", "look-ahead"], "E1.oracle")
    assert p.exps[0]["slots"]["oracle"].dissent == []          # a silent answer is not a flip
    s, *_ = cr.classify_papers([p])
    d = s["_dissent_rows"]
    assert len(d) == 1 and d[0]["changes_paper"] == "yes"
    assert d[0]["count_any"] == "included, contaminated" and d[0]["flipped_any"] == "excluded"
    assert p.exps[0]["slots"]["objective_in_prediction"].value == "affine"


# ------------------------------------------------------------------ 7. no denominator, no ratio
def test_silent_aggregation_without_denominator():
    p = paper("N", [("E1", {"oracle": "none", "denominator": "none", "aggregation": ("silent", "unknown")})])
    assert p.exps[0]["slots"]["aggregation"].domain == ["mean or sum", "indicators"]
    p = paper("M", [("E1", {"aggregation": ("silent", "unknown")})])
    assert "mean of ratios" in p.exps[0]["slots"]["aggregation"].domain


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
        print(f"ok  {fn.__name__}")
    print(f"\nall {len(fns)} test groups passed")
