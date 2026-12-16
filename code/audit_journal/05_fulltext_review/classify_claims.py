#!/usr/bin/env python3
"""Classify extracted claims into contamination modes.

Implements ``notes/claim_exposure_rules.md`` (rules settled with VG, 2026-12-11):
the metric-level properties (its section 1), the per-claim-type rules (section 3),
unknown propagation (section 4), and the judgment rulings J1-J10 (section 6).
Pure functions over extracted fields; nothing here reads a paper.

Vocabulary: this module uses the post-port denominator vocabulary (J10). Records
produced under the protocol's pre-port vocabulary (the pilot's pass-2 records)
are accepted through ``translate_denominator``; the translation is recorded on
the result so provenance is visible.

Three-valued logic throughout: True / False / None, where None means "unknown"
(a needed field was `unknown` or `not stated`). Unknowns are reported, never
folded into either side (rules section 4).

Tests: ``test_classify_claims.py`` beside this file (simulation of each
transformation on a small exact world, the tab:Claims cross-check, and
vocabulary completeness).

Ruled 2026-12-12 (PILOT_FINDINGS.md, question 11): type (f) is no longer an
extracted claim type — ranking sentences are not recorded. The aggregation mode
rides on every claim uniformly (F7), and the paper-level mean-of-ratios count is
derived from the metric fields by the reporting code. "f" stays in CLAIM_TYPES
so the rules-file row and its tests remain executable, but extraction never
produces it: pipeline code should accept only EXTRACTED_CLAIM_TYPES, and the
e-companion lookup table prints those.
"""

from dataclasses import dataclass, field as dc_field
from typing import Optional

# ---------------------------------------------------------------- vocabularies

ORACLES = ("look-ahead", "true-model", "none", "unknown")

# Post-port denominator vocabulary (claim_exposure_rules.md section 7 item 0;
# J5, J9, J10 all ruled 2026-12-11).
DENOMINATORS = (
    "look-ahead oracle cost",
    "true-model oracle cost",
    "per-instance realized cost",
    "per-instance true-model cost",
    "reference policy's look-ahead regret",
    "reference policy's true-model regret",
    "reference policy's cost",
    "evaluated policy's cost",
    "none",
    "not stated",
    "unknown",
)

# Pre-port vocabulary (protocol section 4 before the section-7 port).
PREPORT_DENOMINATORS = (
    "raw", "oracle's cost", "per-instance oracle cost",
    "reference policy's regret", "achieved objective",
    "not stated", "none", "unknown",
)

# P1 (PROMPT_CHANGES.md, ruled by VG 2026-12-14): five values recording the
# order of operations -- whether a ratio is taken, and whether instances are
# aggregated before or after it.
AGGREGATIONS = (
    "ratio of sums", "mean of ratios", "mean or sum", "indicators", "unknown",
)

# Pre-P1 values, which the pilot records (and any record made before the
# revised prompt) carry; mapped by ``translate_aggregation``. Kept permanently,
# because the pilot's classification is compared with the rerun's.
PREP1_AGGREGATIONS = ("mean", "sum", "cumulative", "population expectations")

CLAIM_TYPES = ("a", "b", "c", "d1", "d2", "e", "f")

# What extraction can produce (ruled 2026-12-12): no "f".
EXTRACTED_CLAIM_TYPES = ("a", "b", "c", "d1", "d2", "e")

MODES = ("premium", "shift", "scale", "aggregation")

_UNKNOWN_FIELD = ("unknown", "not stated")


def translate_denominator(denominator: str, oracle: str) -> str:
    """Map a pre-port denominator value onto the ruled vocabulary.

    J5: raw -> none. "Achieved objective" -> evaluated policy's cost.
    The three oracle-coupled values split by the record's own oracle field
    (the pre-port vocabulary defined them as "the cost/regret of whichever
    oracle `oracle` names"); with oracle none/unknown the old value was
    undefined, so the translation is "unknown".
    A post-port value passes through unchanged.
    """
    d = denominator
    if d in DENOMINATORS:
        return d
    if d == "raw":
        return "none"
    if d == "achieved objective":
        return "evaluated policy's cost"
    coupled = {
        "oracle's cost": ("look-ahead oracle cost", "true-model oracle cost"),
        "per-instance oracle cost": ("per-instance realized cost",
                                     "per-instance true-model cost"),
        "reference policy's regret": ("reference policy's look-ahead regret",
                                      "reference policy's true-model regret"),
    }
    if d in coupled:
        la, tm = coupled[d]
        return {"look-ahead": la, "true-model": tm}.get(oracle, "unknown")
    raise ValueError(f"unrecognized denominator value: {denominator!r}")


def translate_aggregation(aggregation: str, denominator: str) -> str:
    """Map a pre-P1 aggregation value onto the P1 vocabulary.

    `mean`, `sum` and `cumulative` -> `mean or sum` (P1: they differ by the
    constant n; the online setting is recorded in `setting`).
    `population expectations` -> `ratio of sums` when the metric divides by
    something, `mean or sum` when it does not (P1's own rule); unknown when
    the denominator is unknown, since then whether a ratio is taken is unknown.
    ``denominator`` is the post-port value. A P1 value passes through unchanged.
    """
    a = aggregation
    if a in AGGREGATIONS:
        return a
    if a in ("mean", "sum", "cumulative"):
        return "mean or sum"
    if a == "population expectations":
        if denominator == "none":
            return "mean or sum"
        if denominator == "unknown":
            return "unknown"
        return "ratio of sums"   # includes `not stated`: normalized by something
    raise ValueError(f"unrecognized aggregation value: {aggregation!r}")


# ------------------------------------------------- three-valued helpers

def _or3(*vals):
    if any(v is True for v in vals):
        return True
    if any(v is None for v in vals):
        return None
    return False


def _and3(*vals):
    if any(v is False for v in vals):
        return False
    if any(v is None for v in vals):
        return None
    return True


def _member3(value: str, members: frozenset) -> Optional[bool]:
    if value in _UNKNOWN_FIELD:
        return None
    return value in members


# ------------------------------------------------- metric-level properties
# claim_exposure_rules.md section 1. Single-field tests (J10).

_PREM_DEN = frozenset({
    "look-ahead oracle cost", "per-instance realized cost",
    "reference policy's look-ahead regret",
})
_COST_DEN = frozenset({
    "look-ahead oracle cost", "true-model oracle cost",
    "per-instance realized cost", "per-instance true-model cost",
    "evaluated policy's cost", "reference policy's cost",
})
_METHOD_DEP_DEN = frozenset({"evaluated policy's cost"})
_UNNORMALIZED = frozenset({"none"})
_REF_REGRETS = frozenset({
    "reference policy's look-ahead regret", "reference policy's true-model regret",
})


def properties(oracle: str, denominator: str, aggregation: str,
               optimal_value_can_change_sign: str = "unknown") -> dict:
    """The section-1 properties as a dict of three-valued facts."""
    o_unknown = oracle == "unknown"
    p = {
        "prem_in_num": None if o_unknown else oracle == "look-ahead",
        "cost_in_num": None if o_unknown else oracle == "none",
        "prem_in_den": _member3(denominator, _PREM_DEN),
        "cost_in_den": _member3(denominator, _COST_DEN),
        "unnormalized": _member3(denominator, _UNNORMALIZED),
        "method_dependent_den": _member3(denominator, _METHOD_DEP_DEN),
        "exp_of_ratios": (None if aggregation == "unknown"
                          else aggregation == "mean of ratios"),
    }
    sign = {"yes": True, "no": False}.get(optimal_value_can_change_sign, None)
    p["sign_risk"] = _and3(p["cost_in_den"], sign)
    return p


# ------------------------------------------------- result container

@dataclass
class Classification:
    """One claim's contamination-mode sets and side flag.

    modes: mode name -> True / False / None (unknown).
    status: 'classified' | 'review' with a reason in `review_reason`
            ('e-denominator-mismatch', 'f-aggregation-mismatch', 'indicators-J4').
    sign_flag: side flag (J3), never a contamination mode, never in the headline.
    counts_in_headline: False for bare levels (type c, interpreted = no; J2);
            None when type c lacks the interpreted flag.
    denominator_translated_from: set when the pre-port vocabulary was mapped.
    aggregation_translated_from: set when a pre-P1 aggregation was mapped.
    """
    modes: dict
    sign_flag: Optional[bool]
    status: str = "classified"
    review_reason: Optional[str] = None
    counts_in_headline: Optional[bool] = True
    denominator_translated_from: Optional[str] = None
    aggregation_translated_from: Optional[str] = None

    @property
    def potentially_contaminated(self) -> Optional[bool]:
        vals = list(self.modes.values())
        if any(v is True for v in vals):
            return True
        if all(v is False for v in vals):
            return False
        return None


def _review(reason, sign_flag=None, headline=True):
    return Classification(
        modes={m: None for m in MODES}, sign_flag=sign_flag,
        status="review", review_reason=reason, counts_in_headline=headline)


# ------------------------------------------------- the rules (section 3)

def classify(claim_type: str, *, oracle: str, denominator: str,
             aggregation: str, dgp_varies: Optional[bool] = None,
             interpreted: Optional[str] = None,
             optimal_value_can_change_sign: str = "unknown",
             translate: bool = True) -> Classification:
    """Apply the section-3 rules to one claim.

    dgp_varies: the linked sweep's derived ``premium_can_change`` for type (a)
        (True / False / None where the axis is `other`, pending review).
        Ignored for every other type; type (b) is identically True.
    interpreted: 'yes' / 'no' for type (c) (the protocol's sub-flag), else None.
    Solution-distance metrics (``metric_type = solution_distance``) must not be
    passed here: they are the protocol's separate category (section 8).
    """
    if claim_type not in CLAIM_TYPES:
        raise ValueError(f"unknown claim type {claim_type!r}")
    if oracle not in ORACLES:
        raise ValueError(f"unknown oracle {oracle!r}")
    if aggregation not in AGGREGATIONS + PREP1_AGGREGATIONS:
        raise ValueError(f"unknown aggregation {aggregation!r}")

    translated_from = None
    if translate and denominator not in DENOMINATORS:
        translated_from = denominator
        denominator = translate_denominator(denominator, oracle)
    if denominator not in DENOMINATORS:
        raise ValueError(f"unknown denominator {denominator!r}")
    agg_translated_from = None
    if translate and aggregation not in AGGREGATIONS:
        agg_translated_from = aggregation
        aggregation = translate_aggregation(aggregation, denominator)
    if aggregation not in AGGREGATIONS:
        raise ValueError(f"pre-P1 aggregation {aggregation!r} needs translate=True")

    p = properties(oracle, denominator, aggregation,
                   optimal_value_can_change_sign)
    headline = True
    if claim_type == "c":
        headline = {"yes": True, "no": False}.get(interpreted, None)  # J2

    # J4: indicator aggregations of regret-style quantities -> review.
    if aggregation == "indicators":
        r = _review("indicators-J4", sign_flag=p["sign_risk"], headline=headline)
        r.denominator_translated_from = translated_from
        r.aggregation_translated_from = agg_translated_from
        return r

    # (e) is defined by its denominator; (f) by its aggregation. A mismatch is
    # an inconsistent record, routed to review (rules section 3).
    if claim_type == "e" and p["prem_in_den"] is not None \
            and denominator not in _REF_REGRETS \
            and denominator not in _UNKNOWN_FIELD:
        r = _review("e-denominator-mismatch", sign_flag=p["sign_risk"])
        r.denominator_translated_from = translated_from
        r.aggregation_translated_from = agg_translated_from
        return r
    if claim_type == "f" and p["exp_of_ratios"] is False:
        r = _review("f-aggregation-mismatch", sign_flag=p["sign_risk"])
        r.denominator_translated_from = translated_from
        r.aggregation_translated_from = agg_translated_from
        return r

    dv = True if claim_type == "b" else dgp_varies

    if claim_type in ("a", "b"):
        premium = _and3(dv, _or3(p["prem_in_num"], p["prem_in_den"]))
        shift = _and3(dv, _or3(p["cost_in_den"], p["cost_in_num"]))
        scale = _and3(dv, p["unnormalized"])
    elif claim_type == "c":
        premium = _or3(p["prem_in_num"], p["prem_in_den"])
        shift = _or3(p["cost_in_den"], p["cost_in_num"])
        scale = p["unnormalized"]                           # J1
    elif claim_type == "d1":
        premium = p["prem_in_den"]                           # F2 cancels the numerator
        shift = p["cost_in_den"]
        scale = False                                        # J1
    elif claim_type == "d2":
        premium = p["prem_in_num"]                           # J10: denominator never adds premium
        shift = _or3(p["cost_in_num"], p["method_dependent_den"])
        scale = False                                        # F6
    elif claim_type == "e":
        premium = _or3(p["prem_in_num"], p["prem_in_den"])
        shift = False                                        # regret over regret
        scale = False                                        # F6
    else:  # "f"
        premium = False                                      # F2 holds per instance
        shift = False
        scale = False

    # Aggregation contaminates every type (F7); for (f) it is definitional.
    aggregation_mode = True if claim_type == "f" else p["exp_of_ratios"]

    return Classification(
        modes={"premium": premium, "shift": shift, "scale": scale,
               "aggregation": aggregation_mode},
        sign_flag=p["sign_risk"],
        counts_in_headline=headline,
        denominator_translated_from=translated_from,
        aggregation_translated_from=agg_translated_from,
    )


# ------------------------------------------------- the generated lookup table

def lookup_rows(claim_types=EXTRACTED_CLAIM_TYPES):
    """Every coherent (type, oracle, denominator, aggregation) cell, for the
    e-companion. Extracted claim types only by default (ruled 2026-12-12: no
    type f). dgp_varies is shown at both values for type (a); type (c) at
    interpreted = yes (the bare-level variant differs only in headline
    treatment, J2)."""
    fmt = {True: "yes", False: "no", None: "unknown"}
    for ct in claim_types:
        dv_options = (True, False) if ct == "a" else (None,)
        for o in ORACLES:
            for d in DENOMINATORS:
                for a in AGGREGATIONS:
                    for dv in dv_options:
                        c = classify(ct, oracle=o, denominator=d,
                                     aggregation=a, dgp_varies=dv,
                                     interpreted="yes" if ct == "c" else None,
                                     translate=False)
                        row = {"claim_type": ct, "oracle": o, "denominator": d,
                               "aggregation": a,
                               "dgp_varies": fmt[dv] if ct == "a" else "",
                               "status": c.status if c.status != "classified"
                                         else "",
                               }
                        for m in MODES:
                            row["mode_" + m] = fmt[c.modes[m]]
                        row["potentially_contaminated"] = \
                            fmt[c.potentially_contaminated]
                        yield row


def write_lookup_csv(path):
    import csv
    rows = list(lookup_rows())
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    return len(rows)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--table", metavar="OUT.csv",
                    help="write the full generated lookup table")
    args = ap.parse_args()
    if args.table:
        n = write_lookup_csv(args.table)
        print(f"wrote {n} rows to {args.table}")
    else:
        ap.print_help()
