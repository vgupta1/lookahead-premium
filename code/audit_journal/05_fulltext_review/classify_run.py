#!/usr/bin/env python3
"""Turn a run's voted records into the audit's numbers (protocol §1.3, §1.4, §3, §8).

Usage:
    python3 classify_run.py --tag pilot --model claude-opus-5-5
    python3 classify_run.py --hand            # the three hand records in pilot/, as one-run records

Writes to data/audit_journal/05_fulltext_review/runs/<tag>/classification/<model or hand>/:
    experiments.csv  inclusion per experiment, first gate failed, metric fields
    claims.csv       links, pointed or unpointed, contamination modes, review reasons
    papers.csv       each paper's possible outcomes per headline row
    unknowns.csv     every unknown value, its source, and the papers it can move
    summary.json     the numbers, read by compare_classifications.py
    report.md        the numbers for one run

Settled with VG on 2026-12-14 (session A):

* Inclusion (§1.4): Gate A (prediction_role is not none) -> offline -> scope (the prediction
  is only in the objective, and affine) -> Gate B (Y not deterministic given X). A paper is
  included when one experiment is. Unknown gates make inclusion unknown.
* Links (§1.3): proximal claims use their voted links. A distal claim's pointer is resolved per
  run (sections, figure and table labels, problem and dataset names, a few whole-paper phrases);
  a pointer that resolves to nothing falls back, for that run, to the unpointed rule; the links
  are then voted entry by entry. A claim is unpointed when most of its runs fell back.
  Unpointed rule: a type (a) claim links to the experiments that own its cited sweeps; any
  other claim links to every experiment. Links count only to included experiments.
* premium_can_change from the cited sweeps (§1.2): yes if any cited sweep of a linked
  experiment varies a DGP parameter or the problem instance; no if all are training-set size or
  method; unknown (review) for axis `other`, or when the experiment has no cited sweep.
* A claim is potentially contaminated if any included regret-style linked experiment makes it so
  (classify_claims.classify); clean if all are clean; otherwise unknown. Claims linked only to
  solution-distance experiments are their own category.
* Unknowns carry one of three sources: (i) vote, a slot the vote left unsettled; (ii) silent,
  the runs agreed on unknown / not stated / unclear; (iii) review, values the rules route to
  review (axis `other`, indicators J4, an (e) denominator mismatch, a type (a) claim with no
  cited sweep). For each paper every allocation of its (i) and (ii) unknowns is tried; (iii)
  unknowns are left open. The headline share is contaminated / included papers. Brackets are
  nested: B(i), B(i+ii), B(i+ii+iii). Unknowns outside a bracket take the least contaminating
  outcome reachable ("established only", VG choice 1): within a paper, clean < excluded <
  contaminated. The point is that reading for every unknown, so it is the low end of every
  bracket.
"""
import argparse, csv, itertools, json, re, sys, unicodedata
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import classify_claims as cc
from align_runs import vote_entries, label_key, section_key, BASE_RUNS
from validate_pass2 import canonical_value, INSUF

ROOT = HERE.parents[2]
DATA = ROOT / "data" / "audit_journal" / "05_fulltext_review"

ALLOC_LIMIT = 20000          # allocations tried per paper before warning and widening

# ------------------------------------------------------------------ vocabulary and sources
SILENT = {"unknown", "unclear", "not stated", INSUF}
RULE_FIELDS = {          # field -> block, for the fields inclusion and the rules read
    "prediction_role": "scope_and_data", "objective_in_prediction": "scope_and_data",
    "setting": "scope_and_data", "y_given_x": "scope_and_data",
    "oracle": "metric", "denominator": "metric", "aggregation": "metric",
}
INFO_FIELDS = {          # read for display and the experiment-level shares, never enumerated
    "data_provenance": "scope_and_data", "optimal_value_can_change_sign": "metric",
    "ref_policy": "metric", "library": "extras", "problem_type": "extras",
}
_DEN_REAL = [d for d in cc.DENOMINATORS if d not in ("not stated", "unknown")]


def _den_class(d):
    p = cc.properties("look-ahead", d, "ratio of sums")
    return (p["prem_in_den"], p["cost_in_den"], p["unnormalized"], p["method_dependent_den"],
            d in ("reference policy's look-ahead regret", "reference policy's true-model regret"))


# one representative per class of denominators the rules treat alike, so a silent denominator
# is tried once per distinct behaviour (look-ahead oracle cost stands for per-instance realized
# cost, and so on)
_DEN_REPS = list({_den_class(d): d for d in reversed(_DEN_REAL)}.values())[::-1]
SILENT_DOMAIN = {        # what a silent value can stand for; enough values to cover every outcome
    "prediction_role": ["objective coefficients", "constraint parameters"],
    "objective_in_prediction": ["affine", "not affine"],
    "setting": ["offline", "online or bandit"],
    "y_given_x": ["stochastic", "deterministic"],
    "oracle": ["look-ahead", "true-model", "none"],
    "aggregation": ["ratio of sums", "mean of ratios", "mean or sum", "indicators"],
}
ALLOWED = {
    "oracle": set(cc.ORACLES) - {"unknown"},
    "denominator": (set(cc.DENOMINATORS) | set(cc.PREPORT_DENOMINATORS)) - SILENT,
    "aggregation": (set(cc.AGGREGATIONS) | set(cc.PREP1_AGGREGATIONS)) - SILENT,
}
AXIS_PCC = {"training-set size": False, "method or hyperparameter": False,
            "DGP parameter": True, "problem instance or size": True}
MODES = cc.MODES
ROWS = [  # (key, label)
    ("R1", "without unpointed distal claims"),
    ("R2", "with unpointed distal claims"),
    ("R3", "with unpointed distal claims and single-run claims"),
    ("R2b", "with unpointed distal claims and bare levels"),
]
SOURCES = ["vote", "silent", "review"]
BRACKETS = [("B(i)", {"vote"}), ("B(i+ii)", {"vote", "silent"}),
            ("B(i+ii+iii)", {"vote", "silent", "review"})]
# clean < outside the denominator < contaminated, for the share. "S": included, but every included
# experiment is solution-distance, so the paper sits outside the headline denominator (VG, 2026-12-14)
RANK = {"K": 0, "X": 1, "S": 1, "C": 2}
OUTCOME_NAME = {"K": "included, clean", "X": "excluded", "C": "included, contaminated",
                "S": "included, solution-distance only"}


def canon(field, v):
    if isinstance(v, dict):
        v = v.get("value")
    return canonical_value(field, v) if isinstance(v, str) else v


# ------------------------------------------------------------------ slots and atoms
class Slot:
    """A field value as the rules see it: fixed, or an atom with a domain and a source."""
    def __init__(self, value, source=None, domain=None, atom=None, label="", dissent=()):
        self.value, self.source, self.domain, self.atom, self.label = value, source, domain, atom, label
        self.dissent = list(dissent)   # for a value settled by a majority: what the outvoted calls said


class Paper:
    def __init__(self, row_id):
        self.row_id = row_id
        self.exps, self.sweeps, self.claims, self.single = [], [], [], []
        self.atoms = []          # (atom_id, source, label, domain)
        self.warnings = []

    def add_atom(self, source, label, domain):
        aid = f"{self.row_id}:{len(self.atoms)}"
        self.atoms.append((aid, source, label, list(domain)))
        return aid


def silent_domain(field, value):
    if field == "denominator":
        return [d for d in _DEN_REPS if not (value == "not stated" and d == "none")]
    return SILENT_DOMAIN.get(field, [])


def make_slot(paper, field, value, agreement, run_vals, label, no_denominator=False):
    """value: canonical voted value. run_vals: canonical values the voting runs gave."""
    if agreement == "unsettled":
        dom = []
        for v in run_vals:
            if v is None:
                continue
            vs = silent_domain(field, v) if (v in SILENT or (field in ALLOWED and v not in ALLOWED[field])) else [v]
            for x in vs:
                if x not in dom:
                    dom.append(x)
        if len(dom) == 1:
            return Slot(dom[0])
        if not dom:
            dom = silent_domain(field, "unknown")
        return Slot(None, "vote", dom, paper.add_atom("vote", label, dom), label)
    if value in SILENT or (field in ALLOWED and value is not None and value not in ALLOWED[field]):
        if value not in SILENT:
            paper.warnings.append(f"{label}: unrecognized value {value!r}, treated as unknown")
        dom = silent_domain(field, value)
        if field == "aggregation" and no_denominator:
            dom = ["mean or sum", "indicators"]     # no denominator, no ratio (P1)
        if field in ("oracle", "denominator", "aggregation") and not dom:
            dom = silent_domain(field, "unknown")
        return Slot(None, "silent", dom, paper.add_atom("silent", label, dom), label)
    dis = []
    if agreement == "majority":
        dis = [v for v in dict.fromkeys(run_vals) if v is not None and v != value and v not in SILENT
               and not (field in ALLOWED and v not in ALLOWED[field])]
    return Slot(value, label=label, dissent=dis)


# ------------------------------------------------------------------ loading
def _ev_value(x):
    return x.get("value") if isinstance(x, dict) else x


def load_voted(row_dir):
    voted = json.loads((row_dir / "voted.json").read_text())
    frozen = json.loads((row_dir / "frozen_pass1.json").read_text())
    p = Paper(voted["row_id"])
    p.n_runs = voted.get("n_runs", BASE_RUNS)
    ident = {e["experiment_id"]: e for e in frozen["experiments"]}
    for e in voted["experiments"]:
        eid = e["experiment_id"]
        fe = ident.get(eid, {})
        x = {"id": eid, "sections": fe.get("sections") or [], "figures_tables": fe.get("figures_tables") or [],
             "problem_name": _ev_value(fe.get("problem_name")) or "",
             "dataset_name": _ev_value(fe.get("dataset_name")) or "",
             "metric_name": _ev_value(fe.get("metric_name")) or "",
             "metric_type": canon("metric_type", fe.get("metric_type")) or "regret-style",
             "slots": {}, "info": {}}
        for f, blk in RULE_FIELDS.items():
            s = e[blk][f]
            if blk == "metric" and x["metric_type"] == "solution-distance":
                x["slots"][f] = Slot(canon(f, s["value"]))      # not read: no contamination modes
                continue
            rv = [canon(f, v.get("value")) for v in s.get("run_values", {}).values()
                  if isinstance(v, dict) and v.get("voted")]
            x["slots"][f] = make_slot(p, f, canon(f, s["value"]), s["agreement"], rv, f"{eid}.{f}", no_denominator=(f == "aggregation" and x["slots"]["denominator"].atom is None
                                        and x["slots"]["denominator"].value in ("none", "raw")))
        for f, blk in INFO_FIELDS.items():
            x["info"][f] = canon(f, e[blk][f]["value"])
        yev = [ev for ev in e["scope_and_data"]["y_given_x"].get("evidence", []) if ev.get("primary")]
        x["y_presumed"] = bool(yev and yev[0].get("evidence_type") == "adjudication")
        p.exps.append(x)
    local = defaultdict(dict)       # run -> local sweep id -> voted sweep id
    for s in voted["sweeps"]:
        sid = s["sweep_id"]
        ax = s["axis"]
        rv = [canon("axis", v) for v in ax.get("run_values", {}).values()]
        p.sweeps.append({"id": sid, "exp": s["experiment_id"],
                         "name": _ev_value(s["parameter_quote"]) or "",
                         "axis": make_slot(p, "axis", canon("axis", ax["value"]), ax["agreement"], rv, f"{sid}.axis"),
                         "presented": s["presented"]["value"]})
        for r, lid in s.get("alignment", {}).get("run_sweep_ids", {}).items():
            local[int(r)][lid] = sid
    for c in voted["claims"]:
        p.claims.append(load_claim(p, c, voted=True))
    for c in voted.get("single_run_claims", []):
        r = c.get("run")
        c2 = dict(c)
        c2["sweep_links"] = [local[r][s] for s in (c.get("sweep_links") or []) if s in local[r]]
        p.single.append(load_claim(p, c2, voted=False))
    return p


def load_claim(p, c, voted):
    cid = c.get("claim_id") or f"single-p{c.get('page')}-r{c.get('run')}"
    x = {"id": cid, "quote": c.get("quote", ""), "page": c.get("page"), "section": c.get("section"),
         "sweep_links": c.get("sweep_links") or [], "single": not voted}
    if voted:
        if c["claim_type"] == "unknown":
            dom = [t for t in c.get("type_votes", {}) if t in cc.EXTRACTED_CLAIM_TYPES] or list(cc.EXTRACTED_CLAIM_TYPES)
            x["type"] = Slot(None, "vote", dom, p.add_atom("vote", f"{cid}.claim_type", dom), f"{cid}.claim_type")
        else:
            dis = [t for t, rs in c.get("type_votes", {}).items()
                   if t != c["claim_type"] and t in cc.EXTRACTED_CLAIM_TYPES and len(rs) < 2]
            x["type"] = Slot(c["claim_type"], label=f"{cid}.claim_type",
                             dissent=dis if c.get("agreement") == "majority" else [])
        loc = c["location"]
        x["location"] = make_slot(p, "location", loc["value"], loc["agreement"],
                                  list(loc.get("run_values", {}).values()), f"{cid}.location")
        it = c.get("interpreted")
        if it:
            x["interpreted"] = make_slot(p, "interpreted", it["value"], it["agreement"],
                                         list(it.get("run_values", {}).values()), f"{cid}.interpreted")
        else:
            x["interpreted"] = Slot(None)
        x["links"] = c.get("links")
        x["run_pointers"] = {int(r): v for r, v in (c.get("run_pointers") or {}).items()}
        x["run_links"] = {int(r): v for r, v in (c.get("run_links") or {}).items()}
        x["further"] = bool(c.get("further_runs_used"))
    else:
        x["type"] = Slot(c.get("claim_type"))
        x["location"] = Slot(c.get("location"))
        x["interpreted"] = Slot(c.get("interpreted"))
        x["links"] = c.get("links") if c.get("location") == "proximal" else None
        r = c.get("run", 1)
        x["run_pointers"] = {r: c.get("pointer")}
        x["run_links"] = {r: c.get("links")}
        x["further"] = False
    if x["type"].value == "c" and x["interpreted"].value is None and x["interpreted"].atom is None:
        dom = ["yes", "no"]
        x["interpreted"] = Slot(None, "silent", dom, p.add_atom("silent", f"{cid}.interpreted", dom), f"{cid}.interpreted")
    return x


def load_hand():
    """The hand records (pilot/, 2026-12-09/10) as one-run records: every value unanimous."""
    pdir = DATA / "pilot"
    papers = []
    for f2 in sorted(pdir.glob("pass2_*.json")):
        rec = json.loads(f2.read_text())
        fr = json.loads((pdir / rec["pass1_record"]).read_text())
        p = Paper(rec["row_id"].split(" ")[0])     # "SEED-JAIR (Mandi et al. ...)" -> "SEED-JAIR"
        p.n_runs = 1
        ident = {e["experiment_id"]: e for e in fr["experiments"]}
        for e in rec["experiments"]:
            eid = e["experiment_id"]
            fe = ident.get(eid, {})
            x = {"id": eid, "sections": fe.get("sections") or [], "figures_tables": fe.get("figures_tables") or [],
                 "problem_name": _ev_value(fe.get("problem_name")) or "",
                 "dataset_name": _ev_value(fe.get("dataset_name")) or "",
                 "metric_name": _ev_value(fe.get("metric_name") or e.get("metric", {}).get("metric_name")) or "",
                 "metric_type": canon("metric_type", fe.get("metric_type") or e.get("metric", {}).get("metric_type")) or "regret-style",
                 "slots": {}, "info": {}}
            for f, blk in RULE_FIELDS.items():
                v = canon(f, e[blk][f])
                if blk == "metric" and x["metric_type"] == "solution-distance":
                    x["slots"][f] = Slot(v)
                    continue
                x["slots"][f] = make_slot(p, f, v, "unanimous", [v], f"{eid}.{f}", no_denominator=(f == "aggregation" and x["slots"]["denominator"].atom is None
                                        and x["slots"]["denominator"].value in ("none", "raw")))
            for f, blk in INFO_FIELDS.items():
                x["info"][f] = canon(f, e.get(blk, {}).get(f))
            y = e["scope_and_data"]["y_given_x"]
            x["y_presumed"] = isinstance(y, dict) and y.get("evidence_type") == "adjudication"
            p.exps.append(x)
        for s in rec.get("sweeps", []):
            ax = canon("axis", s.get("axis"))
            p.sweeps.append({"id": s["sweep_id"], "exp": s["experiment_id"],
                             "name": _ev_value(s.get("parameter_quote")) or "",
                             "axis": make_slot(p, "axis", ax, "unanimous", [ax], f"{s['sweep_id']}.axis"),
                             "presented": s.get("presented")})
        for i, c in enumerate(rec.get("claims", [])):
            c2 = dict(c, claim_id=f"C{i + 1}", run=1)
            x = load_claim(p, c2, voted=False)
            x["single"] = False
            p.claims.append(x)
        papers.append(p)
    return papers


# ------------------------------------------------------------------ pointer resolution
STOP = set("""a an and as at by for from in into of on or the to with our their its this that these those
both well several various different all each other some many more most large small new
problem problems optimization optimisation experiment experiments numerical computational empirical
result results data dataset datasets synthetic real benchmark benchmarks task tasks setting settings
instance instances method methods approach approaches model models study studies case cases section
sections figure figures table tables paper article work evaluation evaluations show shows test""".split())

GENERIC = re.compile(r"\b(this|our|the present|the) (article|paper|work|study)\b|"
                     r"\b(numerical|computational|empirical|our) (experiments?|results?|stud(y|ies)|evaluations?)\b|"
                     r"\bexperiments? (presented|reported|conducted)\b|\b(empirical|experimental) results\b|"
                     r"\b(several|multiple|various|many|these|all|both|two|three|four|five|a range of|a variety of)\b"
                     r"[\w\s,-]{0,60}\b(problems?|datasets?|benchmarks?|experiments?|tasks?|settings?|applications?)\b", re.I)
SEC_RE = re.compile(r"(?:§+|\bsec(?:tion)?s?\.?)\s*((?:[A-Z]?\d+(?:\.\d+)*)(?:\s*(?:,|and|&|–|-)\s*[A-Z]?\d+(?:\.\d+)*)*)", re.I)
APP_RE = re.compile(r"\bappendi(?:x|ces)\s+([A-Z](?:\.\d+)*)", re.I)
FIG_RE = re.compile(r"\b(figures?|figs?\.?|tables?|tabs?\.?)\s*((?:[A-Z]?\d+[a-z]?(?:\s*(?:,|and|&|–|-)\s*)?)+)", re.I)


def _tokens(s):
    s = unicodedata.normalize("NFC", s or "").lower().replace("-", " ")
    out = set()
    for t in re.findall(r"[a-z0-9]+", s):
        if len(t) > 3 and t.endswith("s"):
            t = t[:-1]
        if t not in STOP and not t.isdigit() and len(t) > 1:
            out.add(t)
    return out


NEGATION = re.compile(r"\b(other than|except|excluding|apart from|aside from|but not)\b", re.I)


def resolve_pointer(ptr, exps):
    """Experiment ids a pointer names, or None when it names nothing (the unpointed fallback).
    A pointer that excludes something ("other than the shortest path problem") is not read: it
    falls back to the unpointed rule (VG, 2026-12-14; its count is reported so the guard can be
    checked on the full run)."""
    if not ptr or NEGATION.search(ptr):
        return None
    hit = set()
    nums = []
    for m in SEC_RE.finditer(ptr):
        nums += re.findall(r"[A-Z]?\d+(?:\.\d+)*", m.group(1))
    nums += APP_RE.findall(ptr)
    for n in nums:
        n = n.lower()
        for e in exps:
            for s in e["sections"]:
                k = section_key(s)
                k = re.sub(r"^appendix\s*", "", k)
                if k == n or k.startswith(n + "."):
                    hit.add(e["id"])
    for m in FIG_RE.finditer(ptr):
        word = m.group(1)
        for n in re.findall(r"[A-Z]?\d+", m.group(2)):
            key = label_key(f"{word} {n}")
            for e in exps:
                if any(label_key(l) == key for l in e["figures_tables"]):
                    hit.add(e["id"])
    pt = _tokens(ptr)
    if pt:
        for e in exps:
            et = _tokens(e["problem_name"]) | _tokens(e["dataset_name"]) | _tokens(e["info"].get("problem_type") or "")
            # also when one word contains the other (5+ letters): pdftotext runs words together
            # ("portfoliooptimization")
            if pt & et or any(len(b) >= 5 and len(a) >= 5 and (b in a or a in b) for a in pt for b in et):
                hit.add(e["id"])
    if hit:
        return [e["id"] for e in exps if e["id"] in hit]
    if GENERIC.search(ptr):
        return [e["id"] for e in exps]
    return None


def distal_links(paper, c):
    """(links, unpointed, per-run detail) for a distal claim, from each run's own pointer."""
    runs = sorted(c["run_pointers"])
    if not c["further"] and not c["single"] and paper.n_runs > 1:
        base = [r for r in runs if r <= BASE_RUNS]
        runs, n = (base or runs), BASE_RUNS
    else:
        n = max(len(runs), 1) if c["single"] or paper.n_runs == 1 else paper.n_runs
    owners = [s["exp"] for s in paper.sweeps if s["id"] in c["sweep_links"]]
    per, fell = {}, 0
    c["negated"] = any(NEGATION.search(c["run_pointers"][r] or "") for r in runs)
    for r in runs:
        got = resolve_pointer(c["run_pointers"][r], paper.exps)
        if got is None:
            fell += 1
            got = sorted(set(owners), key=lambda e: [x["id"] for x in paper.exps].index(e)) if owners else None
            per[r] = ("fallback", got)
        else:
            per[r] = ("pointer", got)
    unpointed = fell > len(runs) - fell
    lists = {r: v[1] for r, v in per.items()}
    all_ids = [e["id"] for e in paper.exps]
    # a fallback with no cited sweep links to every experiment (types other than (a));
    # for type (a) without cited sweeps the claim is a review item downstream
    lists = {r: (v if v is not None else all_ids) for r, v in lists.items()}
    links = vote_entries(lists, n) if len(runs) > 1 or n > 1 else lists[runs[0]]
    return links, unpointed, per


def proximal_links_from_runs(c):
    runs = sorted(c["run_links"])
    base = [r for r in runs if r <= BASE_RUNS] or runs
    return vote_entries({r: c["run_links"][r] or [] for r in base}, max(len(base), BASE_RUNS) if len(base) > 1 else 1)


# ------------------------------------------------------------------ evaluation
def val(slot, A):
    return A[slot.atom] if slot.atom is not None else slot.value


def gate(e, A):
    """None when included, else the first gate failed (protocol order)."""
    s = e["slots"]
    role = val(s["prediction_role"], A)
    if role == "none":
        return "Gate A"
    if val(s["setting"], A) != "offline":
        return "offline"
    if role != "objective coefficients" or val(s["objective_in_prediction"], A) == "not affine":
        return "scope"
    if val(s["y_given_x"], A) == "deterministic":
        return "Gate B"
    return None


@lru_cache(maxsize=None)
def _classify(ct, oracle, den, agg, dv, interp, sign):
    return cc.classify(ct, oracle=oracle, denominator=den, aggregation=agg, dgp_varies=dv,
                       interpreted=interp, optimal_value_can_change_sign=sign or "unknown")


def eval_claim(paper, c, A, included, exp_by_id):
    """One claim under one allocation. Returns a dict, or None when the claim is out of scope."""
    ct = val(c["type"], A)
    loc = val(c["location"], A)
    if loc == "proximal":
        links = c["links"] if c["links"] is not None else proximal_links_from_runs(c)
        pointed = True
    else:
        links, unpointed = c["_distal"]
        pointed = not unpointed
    links = [l for l in (links or []) if l in included]
    if not links:
        return None
    reg = [l for l in links if exp_by_id[l]["metric_type"] != "solution-distance"]
    if not reg:
        return {"kind": "sd", "pointed": pointed, "type": ct}
    interp = val(c["interpreted"], A) if ct == "c" else None
    headline = (interp != "no") if ct == "c" else True
    res = {m: False for m in MODES}
    anyc, premium, sign, reviews = False, False, False, set()
    unknown_any, unknown_prem = False, False
    for l in reg:
        e = exp_by_id[l]
        dv = None
        if ct == "a":
            cited = [s for s in paper.sweeps if s["exp"] == l and s["id"] in c["sweep_links"]]
            if not cited:
                reviews.add("a-no-cited-sweep")
            else:
                pccs = []
                for s in cited:
                    ax = val(s["axis"], A)
                    pcc = AXIS_PCC.get(ax)
                    if pcc is None:
                        reviews.add("axis-other")
                    pccs.append(pcc)
                dv = True if any(x is True for x in pccs) else (False if all(x is False for x in pccs) else None)
        s = e["slots"]
        k = _classify(ct, val(s["oracle"], A), val(s["denominator"], A), val(s["aggregation"], A),
                      dv, interp, e["info"].get("optimal_value_can_change_sign"))
        if k.status == "review":
            reviews.add(k.review_reason)
        for m in MODES:
            if k.modes[m] is True:
                res[m] = True
            elif k.modes[m] is None and res[m] is not True:
                res[m] = None
        if k.sign_flag:
            sign = True
    pc = True if any(v is True for v in res.values()) else (False if all(v is False for v in res.values()) else None)
    return {"kind": "regret", "pointed": pointed, "type": ct, "headline": headline, "modes": res,
            "any": pc, "premium": res["premium"], "sign": sign, "reviews": reviews}


def row_claims(paper, row):
    cl = list(paper.claims)
    if row == "R3":
        cl += paper.single
    return cl


def claim_in_row(r, row):
    if r is None or r["kind"] != "regret":
        return False
    if row == "R1" and not r["pointed"]:
        return False
    if row != "R2b" and not r["headline"]:
        return False
    return True


def outcome(paper, A, row, pred):
    """'X' excluded, 'S' included on solution-distance experiments only (outside the headline
    denominator), 'C' contaminated, 'K' clean, 'U' depends on a review item."""
    included = {e["id"] for e in paper.exps if gate(e, A) is None}
    if not included:
        return "X"
    if all(e["metric_type"] == "solution-distance" for e in paper.exps if e["id"] in included):
        return "S"
    exp_by_id = {e["id"]: e for e in paper.exps}
    vals = []
    for c in row_claims(paper, row):
        r = eval_claim(paper, c, A, included, exp_by_id)
        if claim_in_row(r, row):
            vals.append(r["any"] if pred == "any" else r["modes"][pred])
    if any(v is True for v in vals):
        return "C"
    if all(v is False for v in vals):
        return "K"
    return "U"


def fixed_excluded(e):
    """True when the experiment's fixed (non-unknown) fields already fail a gate."""
    s = e["slots"]
    f = {k: (v.value if v.atom is None else None) for k, v in s.items()}
    return (f["prediction_role"] is not None and f["prediction_role"] != "objective coefficients") \
        or (f["setting"] is not None and f["setting"] != "offline") \
        or f["objective_in_prediction"] == "not affine" or f["y_given_x"] == "deterministic"


def prune(paper):
    """Unknowns on an experiment its fixed fields already exclude cannot move anything: they are
    fixed at their first value and listed as such."""
    dead = {e["id"] for e in paper.exps if fixed_excluded(e)}
    paper.dead_atoms = set()
    for e in paper.exps:
        if e["id"] in dead:
            for sl in e["slots"].values():
                if sl.atom is not None:
                    paper.dead_atoms.add(sl.atom)
    for sw in paper.sweeps:
        if sw["exp"] in dead and sw["axis"].atom is not None:
            paper.dead_atoms.add(sw["axis"].atom)


def allocations(paper, sources=("vote", "silent")):
    dead = getattr(paper, "dead_atoms", set())
    fixed = {a[0]: a[3][0] for a in paper.atoms if a[0] in dead}
    atoms = [a for a in paper.atoms if a[1] in sources and a[0] not in dead]
    n = 1
    for a in atoms:
        n *= len(a[3])
    if n > ALLOC_LIMIT:
        return atoms, None
    return atoms, [dict(fixed, **dict(zip([a[0] for a in atoms], combo)))
                   for combo in itertools.product(*[a[3] for a in atoms])]


def lo(o):          # least contaminating reading of a review-dependent outcome
    return "K" if o == "U" else o


def hi(o):
    return "C" if o == "U" else o


def paper_brackets(paper, row, pred, atoms, allocs, pivots=True):
    """Per bracket, the paper's (min, max) outcome; the min is shared (the point)."""
    if allocs is None:
        return {b: ("K", "C") for b, _ in BRACKETS}, {}
    outs = [outcome(paper, A, row, pred) for A in allocs]
    pmin = min((lo(o) for o in outs), key=RANK.get)
    res = {}
    for name, S in BRACKETS:
        free = [a[0] for a in atoms if a[1] in S]
        groups = defaultdict(list)
        for A, o in zip(allocs, outs):
            groups[tuple(A[x] for x in free)].append(o)
        conv = hi if "review" in S else lo
        res[name] = (pmin, max((min((conv(o) for o in g), key=RANK.get) for g in groups.values()), key=RANK.get))
    # pivotal atoms: changing this atom alone changes the outcome somewhere
    piv = {}
    if not pivots:
        return res, piv
    idx = {tuple(sorted(A.items())): o for A, o in zip(allocs, outs)}
    for aid, src, label, dom in atoms:
        for A, o in zip(allocs, outs):
            hit = False
            for v in dom:
                if v != A[aid]:
                    B = dict(A)
                    B[aid] = v
                    if idx[tuple(sorted(B.items()))] != o:
                        hit = True
                        break
            if hit:
                piv[aid] = label
                break
    return res, piv


def share(outs):
    c = sum(o == "C" for o in outs)
    n = sum(o in ("C", "K") for o in outs)
    return c, n


# ------------------------------------------------------------------ the dissent check
def paper_state(p):
    """(any-mode count outcome, any-mode B3 outcome, premium count outcome, premium B3 outcome)."""
    prune(p)
    atoms, allocs = allocations(p)
    if allocs is None:
        return None
    out = []
    for pred in ("any", "premium"):
        br, _ = paper_brackets(p, "R2", pred, atoms, allocs, pivots=False)
        out += [br["B(i)"][0], br["B(i+ii+iii)"][1]]
    return tuple(out)


def dissent_check(p):
    """Each value settled 2 to 1, flipped to what the outvoted call said, one at a time."""
    slots = []
    for e in p.exps:
        slots += [(f"{e['id']}.{f}", sl) for f, sl in e["slots"].items()]
    slots += [(f"{s['id']}.axis", s["axis"]) for s in p.sweeps]
    for c in p.claims:
        slots += [(f"{c['id']}.{f}", c[f]) for f in ("type", "location", "interpreted")]
    if not any(sl.atom is None and sl.dissent for _, sl in slots):
        return []
    base = paper_state(p)
    rows = []
    for label, sl in slots:
        if sl.atom is not None or not sl.dissent:
            continue
        keep = sl.value
        for v in sl.dissent:
            sl.value = v
            for c in p.claims + p.single:      # a flipped location needs the distal links
                if c["location"] is sl and v != "proximal" and c.get("_distal", (None, False))[0] is None:
                    links, unp, per = distal_links(p, c)
                    c["_distal"], c["_per"] = (links, unp), per
            st = paper_state(p)
            rows.append({"row_id": p.row_id, "value": label, "voted": keep, "outvoted_call_said": v,
                         "count_any": OUTCOME_NAME[base[0]] if base else "", "flipped_any": OUTCOME_NAME[st[0]] if st else "",
                         "count_premium": OUTCOME_NAME[base[2]] if base else "",
                         "flipped_premium": OUTCOME_NAME[st[2]] if st else "",
                         "changes_paper": "yes" if (base and st and (st[0] != base[0] or st[2] != base[2])) else ""})
        sl.value = keep
    prune(p)
    return rows


# ------------------------------------------------------------------ the run
def classify_papers(papers):
    exp_rows, claim_rows, paper_rows, unk_rows = [], [], [], []
    summary = {"papers": len(papers), "rows": {}, "warnings": []}
    per_paper = {}
    for p in papers:
        for c in p.claims + p.single:
            if not (c["location"].atom is None and c["location"].value == "proximal"):
                links, unp, per = distal_links(p, c)
                c["_distal"] = (links, unp)
                c["_per"] = per
            else:
                c["_distal"] = (None, False)
                c["_per"] = {}
        prune(p)
        atoms, allocs = allocations(p)
        too_many = allocs is None
        if too_many:
            p.warnings.append(f"{len(atoms)} unknowns: too many allocations to try; the paper is treated "
                              "as able to take any outcome, and its tables use the first value of each unknown")
            allocs = [{a[0]: a[3][0] for a in p.atoms}]
        per_paper[p.row_id] = (atoms, allocs, too_many)
        summary["warnings"] += [f"{p.row_id}: {w}" for w in p.warnings]

    # ---- per-paper outcomes, per headline row and predicate
    results = {}
    for row, _ in ROWS:
        for pred in ("any",) + MODES:
            for p in papers:
                atoms, allocs, too_many = per_paper[p.row_id]
                results[(row, pred, p.row_id)] = paper_brackets(p, row, pred, atoms, None if too_many else allocs)
    for row, label in ROWS:
        out = {"label": label}
        for pred in ("any",) + MODES:
            mins = [results[(row, pred, p.row_id)][0]["B(i)"][0] for p in papers]
            c, n = share(mins)
            b = {"point": [c, n]}
            for name, _ in BRACKETS:
                maxs = [results[(row, pred, p.row_id)][0][name][1] for p in papers]
                b[name] = {"low": [c, n], "high": list(share(maxs))}
            out[pred] = b
        summary["rows"][row] = out

    # ---- papers.csv and attribution
    for p in papers:
        atoms, allocs, _ = per_paper[p.row_id]
        r = {"row_id": p.row_id, "unknowns_vote": sum(a[1] == "vote" for a in p.atoms),
             "unknowns_silent": sum(a[1] == "silent" for a in p.atoms)}
        for row, pred, pre in [(row, "any", row) for row, _ in ROWS] + [("R2", "premium", "R2prem")]:
            br, piv = results[(row, pred, p.row_id)]
            r[f"{pre}_point"] = OUTCOME_NAME[br["B(i)"][0]]
            for name, _ in BRACKETS:
                r[f"{pre}_{name}_max"] = OUTCOME_NAME[br[name][1]]
            if row == "R2":
                r[f"{pre}_moved_by"] = "; ".join(f"{piv[a]} ({src})" for a, src, *_ in atoms if a in piv)
        paper_rows.append(r)
        for aid, src, label, dom in p.atoms:
            moves = [row for row, _ in ROWS if aid in results[(row, "any", p.row_id)][1]]
            unk_rows.append({"row_id": p.row_id, "unknown": label, "source": src, "can_be": " | ".join(map(str, dom)),
                             "moves_headline_rows": ",".join(moves),
                             "note": "cannot matter: the experiment's other fields exclude it" if aid in p.dead_atoms else ""})

    # ---- experiments.csv, claims.csv: summarized over every allocation
    for p in papers:
        atoms, allocs, _ = per_paper[p.row_id]
        exp_by_id = {e["id"]: e for e in p.exps}
        inc_sets = []
        for A in allocs:
            inc_sets.append({e["id"]: gate(e, A) for e in p.exps})
        for e in p.exps:
            g = Counter(s[e["id"]] for s in inc_sets)
            inc = "yes" if set(g) == {None} else ("no" if None not in g else "unknown")
            reasons = sorted(k for k in g if k)
            row = {"row_id": p.row_id, "experiment": e["id"], "metric_type": e["metric_type"],
                   "problem": e["problem_name"], "dataset": e["dataset_name"], "included": inc,
                   "exclusion_reason": " | ".join(reasons) if inc != "yes" else "",
                   "y_given_x_presumed_on_real_data": "yes" if e["y_presumed"] and e["info"].get("data_provenance") in ("real", "semi-synthetic") else ""}
            # the presumption matters only where the experiment would otherwise be included
            if row["y_given_x_presumed_on_real_data"] and not any(
                    gate(e, dict(A, **({e["slots"]["y_given_x"].atom: "stochastic"} if e["slots"]["y_given_x"].atom else {}))) is None
                    for A in allocs):
                row["y_given_x_presumed_on_real_data"] = ""
            for f in RULE_FIELDS:
                s = e["slots"][f]
                v = s.value
                if s.atom is None and e["metric_type"] != "solution-distance":
                    if f == "denominator":
                        v = cc.translate_denominator(v, e["slots"]["oracle"].value or "unknown") \
                            if e["slots"]["oracle"].atom is None else v
                    elif f == "aggregation" and e["slots"]["denominator"].atom is None:
                        d = e["slots"]["denominator"].value
                        if e["slots"]["oracle"].atom is None:
                            d = cc.translate_denominator(d, e["slots"]["oracle"].value or "unknown")
                        v = cc.translate_aggregation(v, d)
                row[f] = v if s.atom is None else f"unknown[{s.source}: {' | '.join(map(str, s.domain))}]"
            for f in INFO_FIELDS:
                row[f] = e["info"].get(f)
            exp_rows.append(row)
        for c in p.claims + p.single:
            evs = []
            for A, inc in zip(allocs, inc_sets):
                included = {k for k, v in inc.items() if v is None}
                evs.append(eval_claim(p, c, A, included, exp_by_id))
            def summ(get):
                vs = {get(x) for x in evs}
                if len(vs) == 1:
                    v = next(iter(vs))
                    return {True: "yes", False: "no", None: "unknown"}.get(v, v)
                return "varies"
            reg = [x for x in evs if x and x["kind"] == "regret"]
            row = {"row_id": p.row_id, "claim": c["id"], "single_run": "yes" if c["single"] else "",
                   "page": c["page"], "type": c["type"].value if c["type"].atom is None else "unknown[vote]",
                   "location": c["location"].value if c["location"].atom is None else "unknown[vote]",
                   "pointed": "" if (c["location"].atom is None and c["location"].value == "proximal") else ("no" if c["_distal"][1] else "yes"),
                   "run_pointers": " || ".join(f"{r}: {v}" for r, v in sorted(c["run_pointers"].items()) if v) if c["_per"] else "",
                   "negated_pointer": "yes" if c.get("negated") else "",
                   "links": ",".join(c["links"] or []) if c["links"] is not None else ",".join(c["_distal"][0] or []),
                   "sweep_links": ",".join(c["sweep_links"]),
                   "in_scope": summ(lambda x: x is not None and x["kind"] == "regret"),
                   "solution_distance_only": summ(lambda x: x is not None and x["kind"] == "sd"),
                   "bare_level": summ(lambda x: (not x["headline"]) if x and x["kind"] == "regret" else None),
                   "potentially_contaminated": summ(lambda x: x["any"]) if reg and len(reg) == len(evs) else
                       ("varies" if reg else ""),
                   }
            for m in MODES:
                row[m] = (lambda vs: ({True: "yes", False: "no", None: "unknown"}[next(iter(vs))] if len(vs) == 1 else "varies"))(
                    {x["modes"][m] for x in reg}) if reg else ""
            row["sign_flag"] = "yes" if any(x["sign"] for x in reg) else ""
            row["review"] = ",".join(sorted(set().union(*[x["reviews"] for x in reg]))) if reg else ""
            row["quote"] = (c["quote"] or "")[:200]
            claim_rows.append(row)

    # ---- side counts
    side = {}
    def paper_flag(fn):
        est, most = 0, 0
        for p in papers:
            atoms, allocs, _ = per_paper[p.row_id]
            vs = [fn(p, A) for A in allocs]
            est += all(vs)
            most += any(vs)
        return [est, most]
    def mor(p, A):
        return any(gate(e, A) is None and e["metric_type"] != "solution-distance"
                   and cc.translate_aggregation(val(e["slots"]["aggregation"], A) or "unknown",
                                                cc.translate_denominator(val(e["slots"]["denominator"], A) or "unknown",
                                                                         val(e["slots"]["oracle"], A) or "unknown")) == "mean of ratios"
                   for e in p.exps)
    side["included_papers"] = paper_flag(lambda p, A: any(gate(e, A) is None for e in p.exps))
    side["denominator_papers"] = paper_flag(lambda p, A: any(gate(e, A) is None and e["metric_type"] != "solution-distance"
                                                             for e in p.exps))
    side["sd_only_papers"] = paper_flag(lambda p, A: any(gate(e, A) is None for e in p.exps) and
                                        all(e["metric_type"] == "solution-distance" for e in p.exps if gate(e, A) is None))
    side["mean_of_ratios_papers"] = paper_flag(mor)
    side["sd_claim_papers"] = sum(any(r["solution_distance_only"] in ("yes", "varies") for r in claim_rows if r["row_id"] == p.row_id) for p in papers)
    side["sign_flag_claims"] = sum(r["sign_flag"] == "yes" for r in claim_rows if not r["single_run"])
    side["sign_flag_papers"] = len({r["row_id"] for r in claim_rows if r["sign_flag"] == "yes" and not r["single_run"]})
    excl = Counter()
    for p in papers:
        rows = [r for r in exp_rows if r["row_id"] == p.row_id]
        if any(r["included"] == "yes" for r in rows):
            continue
        if all(r["included"] == "no" for r in rows):
            order = ["Gate A", "offline", "scope", "Gate B"]
            first = min((min((order.index(x) for x in r["exclusion_reason"].split(" | ")), default=9) for r in rows), default=9)
            excl[order[first] if first < 9 else "no experiment"] += 1
        else:
            excl["inclusion unknown"] += 1
    side["paper_exclusions"] = dict(excl)
    side["experiments"] = dict(Counter(r["included"] for r in exp_rows))
    # experiment level: established-included regret-style experiments
    inc_reg = [r for r in exp_rows if r["included"] == "yes" and r["metric_type"] != "solution-distance"]
    side["experiment_shares"] = {f: dict(Counter(str(r[f]) for r in inc_reg)) for f in ("oracle", "denominator", "aggregation")}
    side["experiment_shares"]["n"] = len(inc_reg)
    side["solution_distance_experiments_included"] = sum(r["included"] == "yes" and r["metric_type"] == "solution-distance" for r in exp_rows)
    # sweep level
    inc_ids = {(r["row_id"], r["experiment"]) for r in exp_rows if r["included"] == "yes"}
    cited = {(r["row_id"], s) for r in claim_rows if r["type"] == "a" and not r["single_run"] for s in r["sweep_links"].split(",") if s}
    sw = []
    other_all = 0
    for p in papers:
        for s in p.sweeps:
            ax = s["axis"].value if s["axis"].atom is None else "unknown (vote)"
            other_all += ax == "other"
            if (p.row_id, s["exp"]) in inc_ids and s["presented"] == "yes":
                pcc = AXIS_PCC.get(ax)
                sw.append({"axis": ax, "pcc": {True: "yes", False: "no", None: "unknown"}[pcc],
                           "claimed": (p.row_id, s["id"]) in cited})
    side["sweeps"] = {"presented_under_included": len(sw),
                      "premium_can_change": dict(Counter(x["pcc"] for x in sw)),
                      "premium_can_change_with_a_claim": sum(x["pcc"] == "yes" and x["claimed"] for x in sw),
                      "by_axis": {a: {"n": sum(x["axis"] == a for x in sw),
                                      "with_a_claim": sum(x["axis"] == a and x["claimed"] for x in sw)}
                                  for a in sorted({x["axis"] for x in sw})}}
    other_claims = [r for r in claim_rows if "axis-other" in r["review"] and not r["single_run"]]
    side["axis_other"] = {"sweeps": other_all, "claims_depending": len(other_claims),
                          "papers": len({r["row_id"] for r in other_claims})}
    side["distal"] = {"claims": sum(r["location"] == "distal" and not r["single_run"] for r in claim_rows),
                      "pointed": sum(r["pointed"] == "yes" and not r["single_run"] for r in claim_rows),
                      "unpointed": sum(r["pointed"] == "no" and not r["single_run"] for r in claim_rows),
                      "negated": sum(r.get("negated_pointer") == "yes" and not r["single_run"] for r in claim_rows)}
    side["unknowns"] = dict(Counter(a[1] for p in papers for a in p.atoms))
    side["unknowns_moving_R2"] = dict(Counter(r["source"] for r in unk_rows if "R2" in r["moves_headline_rows"].split(",")))
    side["presumed_stochastic_included"] = [f"{r['row_id']} {r['experiment']}" for r in exp_rows if r["y_given_x_presumed_on_real_data"]]
    dis_rows = []
    for p in papers:
        dis_rows += dissent_check(p)
    side["dissent"] = {"flips": len(dis_rows), "values": len({(r["row_id"], r["value"]) for r in dis_rows}),
                       "changing_a_paper": [f"{r['row_id']} {r['value']}: {r['voted']} → {r['outvoted_call_said']} "
                                            f"(any mode: {r['count_any']} → {r['flipped_any']}; premium: "
                                            f"{r['count_premium']} → {r['flipped_premium']})"
                                            for r in dis_rows if r["changes_paper"]],
                       "by_field": dict(Counter(r["value"].split(".", 1)[1] for r in dis_rows))}
    summary["side"] = side
    summary["_dissent_rows"] = dis_rows
    return summary, exp_rows, claim_rows, paper_rows, unk_rows


# ------------------------------------------------------------------ output
def pct(c, n):
    return f"{c}/{n} ({100 * c / n:.0f}%)" if n else f"{c}/0"


def fmt_bracket(b):
    lo_ = b["low"][0] / b["low"][1] if b["low"][1] else 0
    hi_ = b["high"][0] / b["high"][1] if b["high"][1] else 0
    return f"{100 * lo_:.0f}–{100 * hi_:.0f}% (to {b['high'][0]}/{b['high'][1]})"


def report(summary, name):
    L = [f"# Classification: {name}", "",
         f"*Generated by `classify_run.py`. {summary['papers']} papers. The headline is the share of papers "
         "with at least one potentially contaminated claim, among papers with an included regret-style "
         "experiment. Point = every unknown at its least contaminating reading (\"established only\"); "
         "brackets let (i) vote, (ii) silent and (iii) review unknowns vary in turn. For how to read the "
         "tables, see `compare_classifications.py`'s output, which also covers a single run.*", ""]
    s = summary["side"]
    ao = s["axis_other"]
    if ao["sweeps"]:
        L += [f"> **Warning: {ao['sweeps']} sweeps have axis `other`;** {ao['claims_depending']} claims in "
              f"{ao['papers']} papers depend on one. They are review unknowns (source iii).", ""]
    L += ["## Headline", "", "| Row | Measure | Point | B(i) | B(i+ii) | B(i+ii+iii) |", "|---|---|---|---|---|---|"]
    for row, label in ROWS:
        for pred, pl in (("any", "any mode"), ("premium", "premium")):
            b = summary["rows"][row][pred]
            L.append(f"| {label} | {pl} | {pct(*b['point'])} | " + " | ".join(fmt_bracket(b[n]) for n, _ in BRACKETS) + " |")
    L += ["", "Counts per contamination mode (row: with unpointed distal claims), papers: point / at most.", "",
          "| Mode | Point | At most |", "|---|---|---|"]
    for m in MODES:
        b = summary["rows"]["R2"][m]
        L.append(f"| {m} | {b['point'][0]} | {b['B(i+ii+iii)']['high'][0]} |")
    L += ["", "## Beside the headline", "",
          f"- Included papers: {s['included_papers'][0]} established, at most {s['included_papers'][1]}, of {summary['papers']}; "
          f"in the headline denominator (an included regret-style experiment): {s['denominator_papers'][0]} established, "
          f"at most {s['denominator_papers'][1]}; included on solution-distance experiments only, outside the "
          f"denominator: {s['sd_only_papers'][0]} established, at most {s['sd_only_papers'][1]}.",
          f"- Papers excluded, by first rule failed: {s['paper_exclusions'] or 'none'}.",
          f"- Papers with an included mean-of-ratios experiment: {s['mean_of_ratios_papers'][0]} established, at most {s['mean_of_ratios_papers'][1]}.",
          f"- Sign side flag: {s['sign_flag_claims']} claims in {s['sign_flag_papers']} papers.",
          f"- Papers with a claim resting only on solution-distance metrics: {s['sd_claim_papers']}.",
          f"- Distal claims: {s['distal']['claims']} ({s['distal']['pointed']} pointed, {s['distal']['unpointed']} unpointed).",
          f"- Unknowns by source: {s['unknowns'] or 'none'}; of these, moving the headline (row with unpointed): {s['unknowns_moving_R2'] or 'none'}.",
          f"- Included experiments on real or semi-synthetic data whose `y_given_x` rests on the presumption 'stochastic unless stated' (the known-benchmarks override is off; a fixed-target benchmark such as Warcraft would leave by Gate B): {', '.join(s['presumed_stochastic_included']) or 'none'}.",
          ""]
    es = s["experiment_shares"]
    L += [f"## Experiment level ({es['n']} included regret-style experiments; {s['solution_distance_experiments_included']} solution-distance)", ""]
    for f in ("oracle", "denominator", "aggregation"):
        L.append(f"- `{f}`: " + "; ".join(f"{k} {v}" for k, v in sorted(es[f].items(), key=lambda kv: -kv[1])))
    sw = s["sweeps"]
    L += ["", f"## Sweep level ({sw['presented_under_included']} presented sweeps under included experiments)", "",
          f"- Premium can change: {sw['premium_can_change']}; of the yes, carrying a type (a) claim: {sw['premium_can_change_with_a_claim']}.",
          "", "| Axis | Sweeps | With a type (a) claim |", "|---|---|---|"]
    for a, d in sw["by_axis"].items():
        L.append(f"| {a} | {d['n']} | {d['with_a_claim']} |")
    if summary["warnings"]:
        L += ["", "## Warnings", ""] + [f"- {w}" for w in summary["warnings"]]
    return "\n".join(L) + "\n"


def write_csv(path, rows):
    if not rows:
        path.write_text("")
        return
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tag", default="pilot")
    ap.add_argument("--model")
    ap.add_argument("--hand", action="store_true", help="classify the three hand records in pilot/")
    args = ap.parse_args()
    if args.hand:
        papers, name = load_hand(), "hand"
    else:
        rdir = DATA / "runs" / args.tag / args.model
        papers = [load_voted(d) for d in sorted(rdir.iterdir()) if (d / "voted.json").exists()]
        name = args.model
    out = DATA / "runs" / args.tag / "classification" / name
    out.mkdir(parents=True, exist_ok=True)
    summary, er, cr, pr, ur = classify_papers(papers)
    summary["name"], summary["tag"] = name, args.tag
    write_csv(out / "experiments.csv", er)
    write_csv(out / "claims.csv", cr)
    write_csv(out / "papers.csv", pr)
    write_csv(out / "unknowns.csv", ur)
    write_csv(out / "dissent.csv", summary.pop("_dissent_rows"))
    (out / "summary.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False))
    (out / "report.md").write_text(report(summary, name))
    print(f"{name}: {len(papers)} papers -> {out}")
    print(report(summary, name))


if __name__ == "__main__":
    main()
