#!/usr/bin/env python3
"""Tests for classify_claims.py — the three suites of claim_exposure_rules.md §8.

1. Simulation: a small exact world (two decisions, two contexts, two-point
   noise, everything enumerated) on which each §0 transformation is applied
   directly. For representative metrics, each claim type's supporting number
   is asserted to move exactly when the §3 cell says it can, and to be
   invariant (to 1e-9) when the cell says the metric is clean.
2. The tab:Claims cross-check (§5) as unit tests.
3. Vocabulary completeness: every combination of the closed lists classifies
   without error, pre-port denominators and pre-P1 aggregations included.

Run: python3 test_classify_claims.py   (also pytest-compatible)
"""

import sys, os, itertools
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import classify_claims as cc

EPS = 1e-9


# ------------------------------------------------------------ the exact world

class World:
    """Two decisions z in {0,1}, cost y[z]; contexts x in {0,1}, p = 1/2 each;
    Y = f*(x) + independent two-point (+/- sigma) noise per coordinate.
    Everything is an exact enumeration over 8 atoms."""

    def __init__(self, f_star=((10.0, 12.0), (12.0, 10.0)), sigma=2.0):
        self.f_star = [list(f) for f in f_star]
        self.sigma = sigma
        self.atoms = []           # (prob, x, (y0, y1))
        for x in (0, 1):
            for s0 in (-1, 1):
                for s1 in (-1, 1):
                    y = (f_star[x][0] + sigma * s0, f_star[x][1] + sigma * s1)
                    self.atoms.append((0.125, x, y))

    # transformations (claim_exposure_rules.md section 0)
    def with_sigma(self, sigma):
        return World(tuple(tuple(f) for f in self.f_star), sigma)

    def shifted(self, a):
        w = World.__new__(World)
        w.f_star = [[v + a for v in f] for f in self.f_star]
        w.sigma = self.sigma
        w.atoms = [(p, x, (y[0] + a, y[1] + a)) for p, x, y in self.atoms]
        return w

    def scaled(self, c):
        w = World.__new__(World)
        w.f_star = [[v * c for v in f] for f in self.f_star]
        w.sigma = self.sigma * c
        w.atoms = [(p, x, (y[0] * c, y[1] * c)) for p, x, y in self.atoms]
        return w

    # primitives
    def e_cost(self, pi):
        return sum(p * y[pi[x]] for p, x, y in self.atoms)

    def evy(self):
        return sum(p * min(y) for p, x, y in self.atoms)

    def evf(self):
        return 0.5 * min(self.f_star[0]) + 0.5 * min(self.f_star[1])

    def reg_la(self, pi):
        return self.e_cost(pi) - self.evy()

    def reg_tm(self, pi):
        return self.e_cost(pi) - self.evf()

    def mean_of_ratios(self, pi):
        return sum(p * (y[pi[x]] - min(y)) / min(y) for p, x, y in self.atoms)


PI_STAR = {0: 0, 1: 1}   # argmin f*
PI_ALT = {0: 1, 1: 0}    # the other decision everywhere (RegTM = 2)
PI_SAA = {0: 0, 1: 0}    # argmin E[Y] = (11, 11), tie broken to 0 (RegTM = 1)

R1 = World(sigma=2.0)    # LAP = 0.5
R2 = World(sigma=4.0)    # LAP = 1.5; same f*, so every RegTM is unchanged


def moved(a, b):
    return abs(a - b) > 1e-6


def same(a, b):
    return abs(a - b) <= EPS


def check_cell(expect_modes, ct, **kw):
    c = cc.classify(ct, **kw)
    assert c.status == "classified", (ct, kw, c.review_reason)
    got = {m for m, v in c.modes.items() if v is True}
    assert got == set(expect_modes), (ct, kw, c.modes)
    return c


# ------------------------------------------------------- 1. simulation suite

def test_world_sanity():
    assert same(R1.evf(), 10.0)
    assert same(R1.evy(), 9.5) and same(R2.evy(), 8.5)
    for w in (R1, R2):
        assert same(w.reg_tm(PI_STAR), 0.0)
        assert same(w.reg_tm(PI_ALT), 2.0)
        assert same(w.reg_tm(PI_SAA), 1.0)
    assert same(R1.reg_la(PI_STAR), 0.5) and same(R2.reg_la(PI_STAR), 1.5)


def test_premium_transformation():
    """Change the noise (R1 -> R2); f* and every RegTM fixed."""
    # (a) trend: look-ahead numerator manufactures a trend; clean metrics don't.
    assert moved(R1.reg_la(PI_ALT), R2.reg_la(PI_ALT))                    # raw LA
    assert moved(R1.reg_la(PI_ALT) / R1.evy(), R2.reg_la(PI_ALT) / R2.evy())
    assert same(R1.reg_tm(PI_ALT) / R1.evf(), R2.reg_tm(PI_ALT) / R2.evf())   # NRegTM
    assert same(R1.reg_tm(PI_ALT) / R1.reg_tm(PI_SAA),
                R2.reg_tm(PI_ALT) / R2.reg_tm(PI_SAA))                    # RRegSAA
    check_cell({"premium", "shift"}, "a", oracle="look-ahead",
               denominator="look-ahead oracle cost",
               aggregation="ratio of sums", dgp_varies=True)
    check_cell({"premium", "scale"}, "a", oracle="look-ahead", denominator="none",
               aggregation="ratio of sums", dgp_varies=True)   # raw LA: shift-clean, scale via units
    check_cell(set(), "a", oracle="true-model",
               denominator="reference policy's true-model regret",
               aggregation="ratio of sums", dgp_varies=True)
    # F9: with the DGP fixed (dgp_varies False), even the LA metric is clean.
    check_cell(set(), "a", oracle="look-ahead",
               denominator="look-ahead oracle cost",
               aggregation="ratio of sums", dgp_varies=False)

    # (d1) gap as a difference: the premium cancels (F2) unless a premium
    # denominator reintroduces it (F3).
    d_raw_1 = R1.reg_la(PI_ALT) - R1.reg_la(PI_STAR)
    d_raw_2 = R2.reg_la(PI_ALT) - R2.reg_la(PI_STAR)
    assert same(d_raw_1, d_raw_2) and same(d_raw_1, 2.0)
    assert moved(d_raw_1 / R1.evy(), d_raw_2 / R2.evy())
    check_cell(set(), "d1", oracle="look-ahead", denominator="none",
               aggregation="ratio of sums")
    check_cell({"premium", "shift"}, "d1", oracle="look-ahead",
               denominator="look-ahead oracle cost", aggregation="ratio of sums")

    # (d2) gap as a ratio: compressed toward 1 through the numerators (F4);
    # a method-independent denominator cancels; the TM ratio is clean.
    r_la_1 = R1.reg_la(PI_ALT) / R1.reg_la(PI_SAA)
    r_la_2 = R2.reg_la(PI_ALT) / R2.reg_la(PI_SAA)
    assert moved(r_la_1, r_la_2) and abs(r_la_2 - 1) < abs(r_la_1 - 1)
    nla = lambda w, pi: w.reg_la(pi) / w.evy()
    assert same(nla(R1, PI_ALT) / nla(R1, PI_SAA), r_la_1)       # denominator cancels
    assert same(R1.reg_tm(PI_ALT) / R1.reg_tm(PI_SAA),
                R2.reg_tm(PI_ALT) / R2.reg_tm(PI_SAA))
    check_cell({"premium"}, "d2", oracle="look-ahead",
               denominator="look-ahead oracle cost", aggregation="ratio of sums")
    check_cell(set(), "d2", oracle="true-model",
               denominator="true-model oracle cost", aggregation="ratio of sums")

    # (e) captured share: compressed toward 0 (F4); the TM share is clean.
    s1 = 1 - R1.reg_la(PI_STAR) / R1.reg_la(PI_SAA)
    s2 = 1 - R2.reg_la(PI_STAR) / R2.reg_la(PI_SAA)
    assert moved(s1, s2) and s2 < s1
    assert same(1 - R1.reg_tm(PI_STAR) / R1.reg_tm(PI_SAA),
                1 - R2.reg_tm(PI_STAR) / R2.reg_tm(PI_SAA))
    check_cell({"premium"}, "e", oracle="look-ahead",
               denominator="reference policy's look-ahead regret",
               aggregation="ratio of sums")
    check_cell(set(), "e", oracle="true-model",
               denominator="reference policy's true-model regret",
               aggregation="ratio of sums")

    # (c) level: a zero-RegTM policy still reports a moving positive level (F1).
    l1, l2 = R1.reg_la(PI_STAR) / R1.evy(), R2.reg_la(PI_STAR) / R2.evy()
    assert l1 > 0 and l2 > 0 and moved(l1, l2)
    assert same(R1.reg_tm(PI_STAR) / R1.reg_tm(PI_SAA), 0.0)
    check_cell({"premium", "shift"}, "c", oracle="look-ahead",
               denominator="look-ahead oracle cost",
               aggregation="ratio of sums", interpreted="yes")


def test_shift_transformation():
    """Add a constant to every cost: no decision and no regret changes (F5)."""
    S = R1.shifted(100.0)
    for pi in (PI_STAR, PI_ALT, PI_SAA):
        assert same(R1.reg_la(pi), S.reg_la(pi))
        assert same(R1.reg_tm(pi), S.reg_tm(pi))
    # (a)/(b): per-regime shift moves any cost-level-normalized metric,
    # true-model ones included; regret-over-regret is invariant.
    assert moved(R1.reg_tm(PI_ALT) / R1.evf(), S.reg_tm(PI_ALT) / S.evf())
    assert same(R1.reg_tm(PI_ALT) / R1.reg_tm(PI_SAA),
                S.reg_tm(PI_ALT) / S.reg_tm(PI_SAA))
    check_cell({"shift"}, "b", oracle="true-model",
               denominator="true-model oracle cost", aggregation="ratio of sums")
    # (d1): the common denominator resizes the gap; the raw gap is invariant.
    assert moved((R1.reg_la(PI_ALT) - R1.reg_la(PI_STAR)) / R1.evy(),
                 (S.reg_la(PI_ALT) - S.reg_la(PI_STAR)) / S.evy())
    assert same(R1.reg_la(PI_ALT) - R1.reg_la(PI_STAR),
                S.reg_la(PI_ALT) - S.reg_la(PI_STAR))
    # (d2): a ratio of two costs is pushed toward 1; a ratio of regrets is not.
    cr, cs = R1.e_cost(PI_ALT) / R1.e_cost(PI_STAR), S.e_cost(PI_ALT) / S.e_cost(PI_STAR)
    assert moved(cr, cs) and abs(cs - 1) < abs(cr - 1)
    assert same(R1.reg_la(PI_ALT) / R1.reg_la(PI_SAA),
                S.reg_la(PI_ALT) / S.reg_la(PI_SAA))
    check_cell({"shift"}, "d2", oracle="none", denominator="none",
               aggregation="ratio of sums")
    # (e): regret over regret, invariant.
    assert same(1 - R1.reg_la(PI_STAR) / R1.reg_la(PI_SAA),
                1 - S.reg_la(PI_STAR) / S.reg_la(PI_SAA))
    # (c): the level is driven toward zero.
    assert moved(R1.reg_la(PI_ALT) / R1.evy(), S.reg_la(PI_ALT) / S.evy())
    check_cell({"shift", "scale"}, "c", oracle="none", denominator="none",
               aggregation="mean or sum", interpreted="yes")   # raw cost level: F5 shift, J1 scale


def test_scale_transformation():
    """Multiply every cost by c: every ratio is invariant (F6); raw values scale."""
    C = R1.scaled(1000.0)
    assert same(R1.reg_la(PI_ALT) / R1.evy(), C.reg_la(PI_ALT) / C.evy())
    assert same(R1.reg_tm(PI_ALT) / R1.reg_tm(PI_SAA),
                C.reg_tm(PI_ALT) / C.reg_tm(PI_SAA))
    assert same(1000.0 * R1.reg_la(PI_ALT), C.reg_la(PI_ALT))
    check_cell({"premium", "scale"}, "b", oracle="look-ahead",
               denominator="none", aggregation="ratio of sums")
    c = cc.classify("c", oracle="none", denominator="none",
                    aggregation="mean or sum", interpreted="yes")
    assert c.modes["scale"] is True and c.modes["shift"] is True   # J1 + F5


def test_aggregation_transformation():
    """Error relocation (rules section 1.7a example, noiseless): the mean of
    ratios flips a ranking the ratio of sums preserves."""
    atoms = [(0.5, 0, (1.0, 2.0)), (0.5, 1, (10.0, 12.0))]
    A = {0: 1, 1: 0}   # wrong on the small-stakes instance
    B = {0: 0, 1: 1}   # wrong on the large-stakes instance
    cost = lambda pi: sum(p * y[pi[x]] for p, x, y in atoms)
    evy = sum(p * min(y) for p, x, y in atoms)
    ros = lambda pi: (cost(pi) - evy) / evy
    mor = lambda pi: sum(p * (y[pi[x]] - min(y)) / min(y) for p, x, y in atoms)
    reg = lambda pi: cost(pi) - evy       # noiseless: TM regret = LA regret
    assert reg(A) < reg(B)                 # A is better in truth
    assert ros(A) < ros(B)                 # ratio of sums agrees
    assert mor(A) > mor(B)                 # mean of ratios flips it (F7)
    c = cc.classify("f", oracle="look-ahead",
                    denominator="per-instance realized cost",
                    aggregation="mean of ratios")
    assert c.modes["aggregation"] is True and c.modes["premium"] is False
    c2 = cc.classify("d1", oracle="look-ahead",
                     denominator="per-instance realized cost",
                     aggregation="mean of ratios")
    assert c2.modes["aggregation"] is True


def test_sign_side_flag():
    """J3: sign is a side flag, never a contamination mode."""
    c = cc.classify("c", oracle="look-ahead",
                    denominator="look-ahead oracle cost",
                    aggregation="ratio of sums", interpreted="yes",
                    optimal_value_can_change_sign="yes")
    assert c.sign_flag is True and "sign" not in c.modes
    c2 = cc.classify("e", oracle="look-ahead",
                     denominator="reference policy's look-ahead regret",
                     aggregation="ratio of sums",
                     optimal_value_can_change_sign="yes")
    assert c2.sign_flag is False       # regret denominator: no cost_in_den


# -------------------------------------------- 2. the tab:Claims cross-check

def test_tab_claims_crosscheck():
    # "A beats B", mean of ratios -> (f): aggregation only.
    c = cc.classify("f", oracle="look-ahead",
                    denominator="per-instance realized cost",
                    aggregation="mean of ratios")
    assert c.modes == {"premium": False, "shift": False, "scale": False,
                       "aggregation": True}
    # "A reduces normalized regret from B's y% to x%" -> (d1): premium + shift.
    check_cell({"premium", "shift"}, "d1", oracle="look-ahead",
               denominator="look-ahead oracle cost", aggregation="ratio of sums")
    # "A performs best in regimes with large [XXX]" -> (a): premium (+ shift).
    c = cc.classify("a", oracle="look-ahead",
                    denominator="look-ahead oracle cost",
                    aggregation="ratio of sums", dgp_varies=True)
    assert c.modes["premium"] is True
    # "A better method might recover an additional X" -> (c, interpreted).
    c = cc.classify("c", oracle="look-ahead",
                    denominator="look-ahead oracle cost",
                    aggregation="ratio of sums", interpreted="yes")
    assert c.modes["premium"] is True and c.counts_in_headline is True
    # "Problem P is harder than problem Q" -> (b): premium, shift; scale when raw.
    check_cell({"premium", "scale"}, "b", oracle="look-ahead",
               denominator="none", aggregation="ratio of sums")
    # "A achieves 15% normalized regret" -> (c, interpreted = no): shift,
    # excluded from the headline (J2).
    c = cc.classify("c", oracle="look-ahead",
                    denominator="look-ahead oracle cost",
                    aggregation="ratio of sums", interpreted="no")
    assert c.modes["shift"] is True and c.counts_in_headline is False
    # "A captures x% of the available improvement" -> (e): premium.
    check_cell({"premium"}, "e", oracle="look-ahead",
               denominator="reference policy's look-ahead regret",
               aggregation="ratio of sums")
    # The recommended metric is clean for every type except (f).
    for ct in ("a", "b", "c", "d1", "d2", "e"):
        c = cc.classify(ct, oracle="true-model",
                        denominator="reference policy's true-model regret",
                        aggregation="ratio of sums", dgp_varies=True,
                        interpreted="yes")
        assert c.potentially_contaminated is False, (ct, c.modes)


def test_review_routes():
    # (e) with a non-reference denominator is an inconsistent record.
    c = cc.classify("e", oracle="look-ahead",
                    denominator="look-ahead oracle cost",
                    aggregation="ratio of sums")
    assert c.status == "review" and c.review_reason == "e-denominator-mismatch"
    # (f) on a non-mean-of-ratios metric likewise.
    c = cc.classify("f", oracle="look-ahead",
                    denominator="look-ahead oracle cost",
                    aggregation="ratio of sums")
    assert c.status == "review" and c.review_reason == "f-aggregation-mismatch"
    # J4: indicator aggregations route to review.
    c = cc.classify("b", oracle="look-ahead",
                    denominator="look-ahead oracle cost",
                    aggregation="indicators")
    assert c.status == "review" and c.review_reason == "indicators-J4"


def test_unknown_propagation():
    c = cc.classify("b", oracle="unknown", denominator="not stated",
                    aggregation="unknown")
    assert c.potentially_contaminated is None
    assert all(v is None for v in c.modes.values())
    # A known True decides the claim even with unknowns elsewhere.
    c = cc.classify("b", oracle="look-ahead", denominator="not stated",
                    aggregation="unknown")
    assert c.modes["premium"] is True and c.potentially_contaminated is True


def test_preport_translation():
    c = cc.classify("a", oracle="look-ahead", denominator="oracle's cost",
                    aggregation="ratio of sums", dgp_varies=True)
    assert c.denominator_translated_from == "oracle's cost"
    assert c.modes["premium"] is True and c.modes["shift"] is True
    c = cc.classify("c", oracle="none", denominator="raw",
                    aggregation="mean", interpreted="yes")
    assert c.modes["scale"] is True        # raw -> none (J5)
    assert c.aggregation_translated_from == "mean"   # pre-P1 -> mean or sum
    # The old coupled value is undefined for a cost-reporting paper.
    c = cc.classify("c", oracle="none", denominator="oracle's cost",
                    aggregation="mean or sum", interpreted="yes")
    assert c.denominator_translated_from == "oracle's cost"
    assert c.modes["premium"] is None      # the old value is undefined here, so
                                           # the denominator, and the mode, are unknown
    assert c.modes["shift"] is True        # via cost_in_num even with D unknown


def test_prep1_aggregation_translation():
    """P1 (ruled 2026-12-14): old aggregation values map onto the five."""
    tr = cc.translate_aggregation
    for old in ("mean", "sum", "cumulative"):
        assert tr(old, "look-ahead oracle cost") == "mean or sum"
    assert tr("population expectations", "none") == "mean or sum"
    assert tr("population expectations", "look-ahead oracle cost") == "ratio of sums"
    assert tr("population expectations", "not stated") == "ratio of sums"
    assert tr("population expectations", "unknown") == "unknown"
    for new in cc.AGGREGATIONS:
        assert tr(new, "none") == new
    # A population-expectation ratio classifies like a ratio of sums.
    a = cc.classify("d1", oracle="look-ahead", denominator="look-ahead oracle cost",
                    aggregation="population expectations")
    b = cc.classify("d1", oracle="look-ahead", denominator="look-ahead oracle cost",
                    aggregation="ratio of sums")
    assert a.modes == b.modes
    assert a.aggregation_translated_from == "population expectations"
    # Without translation an old value is refused, never silently used.
    try:
        cc.classify("b", oracle="look-ahead", denominator="none",
                    aggregation="mean", translate=False)
    except ValueError:
        pass
    else:
        raise AssertionError("pre-P1 value accepted with translate=False")


# -------------------------------------------- 3. vocabulary completeness

def test_vocabulary_completeness():
    denoms = list(cc.DENOMINATORS) + [d for d in cc.PREPORT_DENOMINATORS
                                      if d not in cc.DENOMINATORS]
    n = 0
    aggs = list(cc.AGGREGATIONS) + list(cc.PREP1_AGGREGATIONS)
    for ct, o, d, a in itertools.product(cc.CLAIM_TYPES, cc.ORACLES,
                                         denoms, aggs):
        for dv in (True, False, None):
            c = cc.classify(ct, oracle=o, denominator=d, aggregation=a,
                            dgp_varies=dv,
                            interpreted="yes" if ct == "c" else None)
            assert set(c.modes) == set(cc.MODES)
            assert all(v in (True, False, None) for v in c.modes.values())
            assert c.status in ("classified", "review")
            n += 1
    assert n == len(cc.CLAIM_TYPES) * len(cc.ORACLES) * len(denoms) \
               * len(aggs) * 3


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
        print(f"ok  {fn.__name__}")
    print(f"\nall {len(fns)} test groups passed")
