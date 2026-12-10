"""Reproduction tests: every exhibit in the paper, checked against what it prints.

Run everything (about two minutes, dominated by the portfolio self-test):

    pytest -q                       # or:  python3 tests/test_reproduction.py

Run only the fast checks (a few seconds):

    pytest -q -m "not slow"

The tests are the paper's own consistency conditions, not unit tests of the
implementation.  Each one either recomputes a published number from the source
data or checks an identity that must hold whatever the numbers are.
"""

import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "code"))

import aggregation_example as agg          # noqa: E402
import literature_audit as audit           # noqa: E402
import make_autopsy_table as autopsy       # noqa: E402
import portfolio_autopsy as pf             # noqa: E402
import pyepo_premium as pp                 # noqa: E402
import shortest_path_autopsy as sp         # noqa: E402
import two_action_construction as two      # noqa: E402


# --------------------------------------------------------------------------
# Table 1 -- the literature audit
# --------------------------------------------------------------------------

def test_audit_table1_is_fully_generated():
    """Every cell of Table 1 -- rows, Papers, contaminated, synthetic -- comes out of audit.csv
    and matches the totals the paper prints (EXPECTED in literature_audit.py)."""
    assert audit.check(audit.load())


def test_audit_every_counted_paper_has_evidence():
    """Each paper in Table 1 has evidence rows for the eight classification fields."""
    import pandas as pd
    t = audit.load()
    ev = pd.read_csv(os.path.join(os.path.dirname(audit.AUDIT), "evidence.csv"), dtype=str).fillna("")
    need = {"metric_name", "oracle", "denominator", "aggregation", "noise", "synthetic",
            "contaminated", "formula_stated"}
    for key in t.key:
        have = set(ev[ev.key == key].field)
        assert need <= have, (key, sorted(need - have))


def test_audit_references_cover_every_paper():
    """references.csv names every paper in audit.csv -- title, authors, venue, year and a DOI or
    arXiv identifier -- and names nothing else."""
    import pandas as pd
    folder = os.path.dirname(audit.AUDIT)
    keys = pd.read_csv(audit.AUDIT, dtype=str).key
    refs = pd.read_csv(os.path.join(folder, "references.csv"), dtype=str).fillna("")
    assert refs.key.is_unique and set(refs.key) == set(keys)
    for col in ("title", "authors", "venue", "year", "audited_copy"):
        assert (refs[col] != "").all(), col
    assert ((refs.doi != "") | (refs.arxiv != "")).all()


# --------------------------------------------------------------------------
# Figure 1 and Table 3 -- the shortest-path autopsy
# --------------------------------------------------------------------------

def test_shortest_path_medians_match_the_paper():
    """The medians we plot are the ones the paper quotes, recomputed from their CSV."""
    med = sp.load_medians(sp.EBAR)
    for method, per_deg in sp.PUBLISHED.items():
        for deg, published in per_deg.items():
            assert abs(med[method][deg] - published) < 0.01, (method, deg)


def test_shortest_path_corrected_reproduces_their_noiseless_control():
    """The correction uses no fitted model and never sees the control.

    Their own ebar = 0 runs already report True-Model Regret, because the two
    oracles coincide when the DGP is noiseless.  Correcting the ebar = 0.5 runs
    has to land on them.

    The tolerance is 0.7 percentage points, against reported values that run from
    15.5 down to 7.5 and back up to 21.8.  The residual is Monte Carlo error in the
    premium plus the difference between two sets of their replications, and it is
    largest where the corrected value is largest.
    """
    rep, ctl = sp.selftest(verbose=False)
    for method in ("SPOplus", "LS"):
        for deg in sp.DEGREES:
            corrected = sp.correct(rep[method][deg], sp.ETA[deg])
            assert abs(corrected - ctl[method][deg]) < 0.7, (method, deg)


def test_shortest_path_premium_vanishes_without_noise():
    """LAP = 0 identically when Y is a deterministic function of X."""
    assert abs(sp.compute_eta(deg=4, ebar=0.0, n_trials=8, n_test=500)) < 1e-9


# --------------------------------------------------------------------------
# Table 4 -- the portfolio autopsy
# --------------------------------------------------------------------------

def test_portfolio_cache_is_the_published_run():
    cache = pf.read_cache()
    eta = pf.eta_table(cache)
    assert len(eta) == len(pf.TAUS) * len(pf.DEGREES)
    for (tau, deg), (mean, se, n) in eta.items():
        assert n == 50, (tau, deg, n)
        assert se < 0.00025, (tau, deg, se)      # 0.025 percentage points
        assert mean > 0, (tau, deg, mean)        # the premium is nonnegative


def test_portfolio_decomposition_is_an_identity():
    """NReg^LA = (1 - eta) NReg^TM + eta, in the constant-sign portfolio setting."""
    eta = pf.eta_table(pf.read_cache())
    med = pf.reported_medians()
    for (tau, deg), (e, _, _) in eta.items():
        for key, _ in pf.METHODS:
            reported = med[(tau, deg)][key]
            assert abs((1 - e) * pf.correct(reported, e) + e - reported) < 1e-12


@pytest.mark.slow
def test_portfolio_cells_recompute():
    """Two cached cells, recomputed from their seeds alone."""
    assert pf.selftest(pf.read_cache(), k=2, tol=1e-7)


# --------------------------------------------------------------------------
# The PyEPO benchmarks -- knapsack and TSP
# --------------------------------------------------------------------------

def test_pyepo_generators_are_pyepo_1_3_7():
    """The copied generators reproduce PyEPO's own draws bit for bit.

    Runs only where PyEPO is installed (it pulls in PyTorch, so the repository does
    not require it).  The pinned version is the one the copies were taken from.
    """
    pyepo = pytest.importorskip("pyepo")
    from importlib.metadata import version
    if version("pyepo") != pp.PYEPO_VERSION:
        pytest.skip(f"PyEPO {version('pyepo')} installed; the copies are of {pp.PYEPO_VERSION}")
    import pyepo.data.knapsack as K
    import pyepo.data.tsp as T
    for seed in (0, pp.BASE_SEED):
        for deg in pp.DEGREES:
            for w in (0.0, pp.NOISE):
                k = pp.KNAPSACK
                theirs = K.genData(300, k["num_features"], k["num_items"], k["dim"], deg, w, seed)
                ours = pp.knapsack_genData(300, k["num_features"], k["num_items"], k["dim"], deg, w, seed)
                assert all(np.array_equal(a, b) for a, b in zip(theirs, ours[:3])), (deg, w, seed)
                t = pp.TSP
                theirs = T.genData(300, t["num_features"], t["num_nodes"], deg, w, seed)
                ours = pp.tsp_genData(300, t["num_features"], t["num_nodes"], deg, w, seed)
                assert all(np.array_equal(a, b) for a, b in zip(theirs, ours[:2])), (deg, w, seed)


def test_pyepo_knapsack_conditional_mean_is_not_the_zero_noise_draw():
    """E[ceil(v eps)] in closed form, against simulation, and against ceil(v).

    The ceiling comes after the noise, so the zero-noise draw is not E[c | x]; the
    closed form is.  Checked at fixed v against 400,000 draws of eps.
    """
    rng = np.random.default_rng(0)
    v = rng.uniform(0.05, 12.0, 200)
    for w in (0.25, 0.5):
        eps = rng.uniform(1 - w, 1 + w, (1, 400_000))
        sim = np.ceil(v[:, None] * eps)
        exact = pp.expected_ceiling_uniform(v * (1 - w), v * (1 + w))
        se = sim.std(axis=1) / np.sqrt(eps.shape[1])
        assert np.all(np.abs(exact - sim.mean(axis=1)) < 5 * se + 1e-12), w
        assert np.abs(exact - np.ceil(v)).max() > 0.1, w     # the trap is real
    assert np.array_equal(pp.expected_ceiling_uniform(v, v), np.ceil(v))


def test_pyepo_premium_vanishes_without_noise():
    """LAP = 0 when Y is a deterministic function of X: validates the f* path end to end.

    TSP's is zero only to PyEPO's four-decimal rounding of the costs.
    """
    pytest.importorskip("gurobipy")
    for problem in pp.PROBLEMS:
        for deg in (1, 6):
            row = pp.one_cell((problem, deg, 0.0, 0, 200))
            assert abs(row["eta"]) < 1e-6, (problem, deg, row["eta"])


def test_pyepo_cache_is_the_published_run():
    """Every cell has the same number of replications, and the inequalities hold.

    LAP > 0 in every replication.  LAP <= neg_cov_bound and VoC >= 0 hold in
    expectation but are not finite-sample identities, so they are checked on each
    cell's mean; the script's report counts replication-level exceptions.
    """
    cache = pp.read_cache()
    if len(cache) == 0:
        pytest.skip("no PyEPO cache yet; run `make pyepo`")
    eta = pp.eta_table(cache)
    assert set(eta) == {(p, d) for p in pp.PROBLEMS for d in pp.DEGREES}
    assert len({n for (_, _, _, n) in eta.values()}) == 1
    assert (cache.LAP > 0).all()
    assert (cache.eta_se > 0).all() and (cache.eta_se < cache.eta).all()
    means = cache.groupby(["problem", "deg", "n_test"])[["LAP", "neg_cov_bound", "VoC"]].mean()
    assert (means.LAP <= means.neg_cov_bound).all()
    assert (means.VoC > 0).all()


@pytest.mark.slow
def test_pyepo_cells_recompute():
    """Two cached cells, recomputed from their seeds alone."""
    pytest.importorskip("gurobipy")
    cache = pp.read_cache()
    if len(cache) == 0:
        pytest.skip("no PyEPO cache yet; run `make pyepo`")
    assert pp.selftest(cache, k=2)


# --------------------------------------------------------------------------
# Appendix E -- the two-action construction
# --------------------------------------------------------------------------

def test_two_action_construction():
    """The true-model oracle costs 1 at every kappa; the premium is analytic at kappa = 1."""
    two.selftest()


# --------------------------------------------------------------------------
# Example 1 and the aggregation frequencies
# --------------------------------------------------------------------------

def test_example_1_is_exact():
    out = agg.example()
    for name, (r, s, m) in out.items():
        pr, ps, pm = agg.PUBLISHED_EXAMPLE[name]
        assert (abs(r - pr) < 5e-3, abs(s - ps) < 5e-2, abs(m - pm) < 5e-2) == (True,) * 3


def test_ratio_of_sums_ranks_as_true_model_regret_does():
    """The property Example 1 turns on, over random benchmarks rather than four numbers."""
    res = agg.frequencies(n_benchmarks=20_000, verbose=False)   # asserts it internally
    assert 10.0 < res["overall"] < 30.0


# --------------------------------------------------------------------------
# Table 3 -- generated, and compared with what the paper prints
# --------------------------------------------------------------------------

def test_autopsy_table_generates():
    s = autopsy.shortest_path()
    p = autopsy.portfolio()
    assert set(s["eta"]) == set(sp.DEGREES)
    assert set(p["eta"]) == set(pf.DEGREES)
    # No corrected value may be negative once the premium is estimated properly.
    for key in ("SPOplus", "LS", "Baseline"):
        assert min(p[key]["corr"].values()) > -0.05, key


# --------------------------------------------------------------------------
# Talk figures (outputs/talk/) -- the numbers they draw are the tables' numbers
# --------------------------------------------------------------------------

def test_talk_shift_figure_draws_tab_shift():
    rep = sp.load_medians(sp.EBAR)
    sp.check_talk_shift(sp.talk_shift_values(rep, sp.load_zstar()))


def test_talk_portfolio_figure_draws_tab_portfolio():
    pf.check_talk(pf.talk_values(pf.eta_table(pf.read_cache()), pf.reported_medians()))


def test_talk_figures_are_byte_reproducible(tmp_path, monkeypatch):
    """Two builds of the same slide are the same bytes, PDF and PNG."""
    import talk_style
    rep = sp.load_medians(sp.EBAR)
    built = []
    for k in range(2):
        monkeypatch.setattr(talk_style, "TALKDIR", str(tmp_path / str(k)))
        built.append([open(f, "rb").read() for f in sp.build_talk_fig1(rep, after=True)])
    assert built[0] == built[1]


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
