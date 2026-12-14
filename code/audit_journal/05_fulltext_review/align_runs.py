#!/usr/bin/env python3
"""Match and vote the runs of one paper (protocol §9, "Run alignment and voting").

Usage:
    python3 align_runs.py pass1 --runs r1.json r2.json r3.json [r4.json r5.json] \
        --pdf NAME=PATH [...] --out frozen_pass1.json
    python3 align_runs.py pass2 --frozen frozen_pass1.json \
        --runs r1.json r2.json r3.json [r4.json r5.json] --pdf NAME=PATH [...] --out voted.json

The rule, as ruled by VG on 2026-12-12 (rulings 12-17 in PILOT_FINDINGS.md):

  * Records from different runs are MATCHED on what the paper prints or the verifier
    locates -- figure and table labels (experiments), printed parameter names (sweeps),
    positions on the page (claims) -- never on text the model phrased.
  * Each closed-vocabulary field of a matched record is then VOTED. A value is settled by
    two of the three base runs. A value whose quote or equation fragment fails
    verification does not vote.
  * A slot unsettled after three runs is settled by three of five when two further runs
    are supplied, and is otherwise the value "unknown" with agreement "unsettled". The
    further runs vote only on slots unsettled after three runs, so a settled value never
    depends on whether further runs were made.
  * Values are compared after `validate_pass2.canonical_value`: a label copied with its
    gloss, or with a remark in parentheses, is the same answer as the bare label.
  * An experiment, sweep or claim passage exists when two of the three base runs have it.
    One found by a single run is dropped and logged; single-run claim passages are kept
    in `single_run_claims` for the sensitivity line of protocol §8.

pass1 writes the frozen pass-1 record. pass2 writes the voted record, plus
<out>.agreement.csv (one row per voted slot) beside it. Both print whether further runs are
needed. Links of distal claims are not voted here: each run's pointer is kept in
`run_pointers`, and the classification step computes the links per run and votes them with
`vote_entries` (protocol §9).
"""
import argparse, csv, json, re, sys, unicodedata
from collections import Counter, defaultdict
from pathlib import Path

from quotecheck import QuoteChecker, parse_pdf_args
from validate_pass2 import BLOCKS, MIXED_PRECISION, NA, VOCAB, canonical_value

BASE_RUNS = 3
UNKNOWN = "unknown"            # the value of a slot no vote settled (agreement "unsettled")
GEN_FIELDS = ["generator", "generator_change", "inspired_by"]
# free text: presence is voted, the text is carried from the primary evidence
FREE_TEXT = {"predicted_quantity", "definition_cited_source", "reference_solution",
             "inspired_by", "parameter_quote"}
# conditional fields are voted among the runs that gave the settled parent value
PARENT = {"ref_policy": ("metric", "denominator"),
          **{f: ("scope_and_data", "data_provenance") for f in GEN_FIELDS}}
ID_FIELDS = ("problem_name", "dataset_name", "metric_name", "metric_type")


# ------------------------------------------------------------------ locating evidence
class Locator:
    """Where a quote or equation fragment sits on its page (quotecheck.py engine)."""

    def __init__(self, pdf_map):
        self.qc = QuoteChecker(pdf_map)

    def locate(self, ev):
        """Return (ok, place). ok is False only for a quote/equation fragment that is not on
        its cited page. place = (pdf_file, page, start, end) in the normalized page text, or
        None for evidence types that carry no fragment to check."""
        et = (ev or {}).get("evidence_type")
        if et not in ("quote", "equation"):
            return True, None
        frag = ev.get("evidence", "")
        if et == "equation":
            frag = frag.split(" :: ")[0]
        name, page = ev.get("pdf_file"), ev.get("page")
        if name not in self.qc.pdf_map:
            return False, None
        pages = self.qc.pages(name)
        if not isinstance(page, int) or not 1 <= page <= len(pages):
            return False, None
        ok, start, end, variant = self.qc.find(name, page, frag)
        if not ok:
            return False, None
        if variant.startswith("layout:"):
            return True, None       # verified in the layout text, whose offsets are not comparable
        return True, (name, page, start, end)


def same_place(p, q):
    """Same file and page, ranges overlapping by at least half the shorter fragment."""
    if p is None or q is None or p[:2] != q[:2]:
        return False
    overlap = min(p[3], q[3]) - max(p[2], q[2])
    return overlap > 0 and overlap >= 0.5 * min(p[3] - p[2], q[3] - q[2])


def claim_evidence(c):
    return {"evidence_type": "quote", "evidence": c.get("quote", ""),
            "pdf_file": c.get("pdf_file"), "page": c.get("page")}


# ------------------------------------------------------------------ voting
def _key(v):
    return json.dumps(v, sort_keys=True, ensure_ascii=False)


def vote(votes, n_runs):
    """votes: {run: value} for the runs that vote. Settled by a strict majority of n_runs.
    Returns (value, level), level in unanimous / majority / unsettled."""
    counts = Counter(_key(v) for v in votes.values())
    if counts:
        key, k = counts.most_common(1)[0]
        if k >= n_runs // 2 + 1:
            return json.loads(key), ("unanimous" if k == n_runs else "majority")
    return None, "unsettled"


def vote_staged(votes, runs):
    """Vote among the three base runs; only if that settles nothing, among all runs.
    Returns (value, level, further_runs_used)."""
    base = runs[:BASE_RUNS]
    value, level = vote({r: v for r, v in votes.items() if r in base}, len(base))
    if level != "unsettled" or len(runs) <= BASE_RUNS:
        return value, level, False
    value, level = vote(votes, len(runs))
    return value, level, True


def vote_entries(lists, n_runs):
    """lists: {run: list of entries}. An entry is kept when a strict majority of n_runs
    lists it. Order: first appearance, in run order."""
    need, seen, kept = n_runs // 2 + 1, Counter(), []
    for r in sorted(lists):
        for e in dict.fromkeys(lists[r] or []):
            seen[e] += 1
    for r in sorted(lists):
        for e in lists[r] or []:
            if seen[e] >= need and e not in kept:
                kept.append(e)
    return kept


def category(field, value):
    """The thing that is voted: the vocabulary value, the category of an `other (...)`
    value, or presence for free text."""
    if field in FREE_TEXT:
        return None if value is None else "<text>"
    c = canonical_value(field, value)
    if c == NA and field not in ("oracle", "denominator"):
        return None                     # an empty field and an explicit "not applicable" are one answer
    return c


def carries_text(field, cat):
    """True when the voted category stands for free text that must be carried from the evidence."""
    return (field in FREE_TEXT or cat in VOCAB.get(field, ((), ()))[1]
            or (field == "reported_precision" and cat == MIXED_PRECISION))


def vote_plain(values, runs):
    """A slot whose values are plain strings (axis, presented, location, interpreted)."""
    value, level, extra = vote_staged(values, runs)
    slot = {"value": value if level != "unsettled" else UNKNOWN, "agreement": level,
            "run_values": {str(r): values[r] for r in runs if r in values}}
    if extra:
        slot["further_runs_used"] = True
    return slot


def vote_slot(field, evs, runs, loc, eligible=None):
    """evs: {run: evidence object or None} for the runs that have the record.
    eligible: the runs allowed to vote (conditional fields), or None for all."""
    votes, run_values, places = {}, {}, {}
    for r in runs:
        if r not in evs:
            continue
        ev = evs[r]
        shown = ev.get("value") if isinstance(ev, dict) else None
        if eligible is not None and r not in eligible:
            run_values[str(r)] = {"value": shown, "voted": False, "why": "parent value differs"}
            continue
        if not isinstance(ev, dict):
            votes[r] = None
            run_values[str(r)] = {"value": None, "voted": True}
            continue
        ok, place = loc.locate(ev)
        if not ok:
            run_values[str(r)] = {"value": shown, "voted": False, "why": "quote not verified"}
            continue
        votes[r], places[r] = category(field, shown), place
        run_values[str(r)] = {"value": shown, "voted": True}
    value, level, extra = vote_staged(votes, runs)
    counted = runs if extra else runs[:BASE_RUNS]
    evidence = []
    for r in counted:
        if r not in votes or not isinstance(evs[r], dict):
            continue
        role = "majority" if level != "unsettled" and _key(votes[r]) == _key(value) else "dissent"
        for e in evidence:
            if e["role"] == role and (same_place(e["_place"], places[r]) or (
                    e["_place"] is None and places[r] is None
                    and e.get("evidence") == evs[r].get("evidence"))):
                e["runs"].append(r)
                break
        else:
            evidence.append({**evs[r], "runs": [r], "role": role, "_place": places[r]})
    primary = next((e for e in evidence if e["role"] == "majority"), None)
    if primary:
        primary["primary"] = True
    for e in evidence:
        del e["_place"]
    if level == "unsettled":
        shown = UNKNOWN
    elif primary and carries_text(field, value):
        shown = primary.get("value")      # free text, `other (...)` text, a precision in words
    else:
        shown = value                       # the canonical vocabulary value
    slot = {"value": shown, "agreement": level, "run_values": run_values, "evidence": evidence}
    if extra:
        slot["further_runs_used"] = True
    return slot


# ------------------------------------------------------------------ pass 1: experiments
_KINDS = {"fig": "figure", "figs": "figure", "figure": "figure", "figures": "figure",
          "tab": "table", "table": "table", "tables": "table"}


def label_key(s):
    s0 = re.sub(r"\s+", " ", unicodedata.normalize("NFC", str(s)).lower().strip())
    # "Figure 3b" and "Figure A1(a)" are panels of Figure 3 and Figure A1: runs differ in whether
    # they name the panel (model pilot, 2026-12-14), so the panel is not part of the key
    m = re.match(r"(figures?|figs?|tables?|tab)\.?\s*([a-z]{0,2}\.?\d+(?:\.\d+)?)\s*(?:\(?[a-z]\)?)?$", s0)
    return (_KINDS[m.group(1)], m.group(2).replace(".", "")) if m else ("raw", s0)


def section_key(s):
    s0 = re.sub(r"\s+", " ", unicodedata.normalize("NFC", str(s)).lower().strip())
    return re.sub(r"^(section|sec\.?|§)\s*", "", s0)


def name_tokens(s):
    return frozenset(re.findall(r"\w+", unicodedata.normalize("NFC", s or "").lower()))


def _pair_score(a, b):
    """None when two experiments cannot be the same; otherwise a sortable score."""
    if a["mtype"] != b["mtype"]:
        return None
    shared = len(a["labels"] & b["labels"])
    if shared == 0:
        # experiments with no figure or table: the same sections, or the data source introduced
        # by the same passage
        if a["labels"] or b["labels"]:
            return None
        shared = len(a["sections"] & b["sections"]) or int(same_place(a["dplace"], b["dplace"]))
        if shared == 0:
            return None
    return (shared, int(same_place(a["mplace"], b["mplace"])), len(a["mtokens"] & b["mtokens"]))


def _cluster_experiments(recs, run_list, loc, log):
    clusters = []                                  # each a list of items
    for r in run_list:
        items = []
        for i, e in enumerate(recs[r].get("experiments", [])):
            mn = e.get("metric_name") if isinstance(e.get("metric_name"), dict) else {}
            ok, place = loc.locate(mn)
            dn = e.get("dataset_name") if isinstance(e.get("dataset_name"), dict) else {}
            dok, dplace = loc.locate(dn)
            items.append({"run": r, "idx": i, "exp": e, "dplace": dplace if dok else None,
                          "labels": {label_key(x) for x in e.get("figures_tables", [])},
                          "sections": {section_key(x) for x in e.get("sections", [])},
                          "mtype": (e.get("metric_type") or {}).get("value"),
                          "mplace": place if ok else None,
                          "mtokens": name_tokens(mn.get("value"))})
        cands = []
        for it in items:
            for ci, cl in enumerate(clusters):
                scores = [s for s in (_pair_score(it, m) for m in cl) if s is not None]
                if scores:
                    cands.append((max(scores), it["idx"], ci))
        cands.sort(key=lambda t: (tuple(-x for x in t[0]), t[1], t[2]))
        best = defaultdict(list)
        for s, i, ci in cands:
            best[i].append(s)
        used_i, used_c = set(), set()
        for s, i, ci in cands:
            if i in used_i or ci in used_c:
                continue
            if len(best[i]) > 1 and best[i][0] == best[i][1]:
                log.append({"kind": "ambiguous_experiment_match", "run": r,
                            "experiment": items[i]["exp"].get("experiment_id")})
            clusters[ci].append(items[i])
            used_i.add(i)
            used_c.add(ci)
        for it in items:
            if it["idx"] not in used_i:
                clusters.append([it])
    return clusters


def align_pass1(run_records, loc):
    """run_records: the pass-1 records in run order (three, or five). Returns the frozen record."""
    runs = list(range(1, len(run_records) + 1))
    recs = dict(zip(runs, run_records))
    log = []
    voters = runs[:BASE_RUNS]
    clusters = _cluster_experiments(recs, voters, loc, log)
    need = len(voters) // 2 + 1
    frozen = [c for c in clusters if len(c) >= need]
    found_any = any(recs[r].get("experiments") for r in runs)
    status = "frozen"
    if not frozen and found_any:
        if len(runs) > BASE_RUNS:
            log = [{"kind": "further_runs_used", "why": "no experiment found twice in three runs"}]
            voters = runs
            clusters = _cluster_experiments(recs, voters, loc, log)
            need = len(voters) // 2 + 1
            frozen = [c for c in clusters if len(c) >= need]
            status = "frozen" if frozen else "to_vg"
        else:
            status = "needs_further_runs"
    for c in clusters:
        if len(c) < need:
            for it in c:
                log.append({"kind": "experiment_not_frozen", "run": it["run"],
                            "experiment": it["exp"].get("experiment_id"),
                            "figures_tables": it["exp"].get("figures_tables", [])})
    frozen.sort(key=lambda c: (sum(it["idx"] for it in c) / len(c), c[0]["run"], c[0]["idx"]))
    new_id = {}
    for k, c in enumerate(frozen):
        for it in c:
            new_id[(it["run"], it["exp"].get("experiment_id"))] = f"E{k + 1}"
    out_exps = []
    for k, c in enumerate(frozen):
        c.sort(key=lambda it: it["run"])
        first = c[0]["exp"]
        e = {"experiment_id": f"E{k + 1}"}
        for fld in ("sections", "figures_tables"):
            keyf = section_key if fld == "sections" else label_key
            spelled = {}
            for it in c:
                for x in it["exp"].get(fld, []):
                    spelled.setdefault(keyf(x), x)
            kept = vote_entries({it["run"]: [keyf(x) for x in it["exp"].get(fld, [])] for it in c},
                                len(voters))
            e[fld] = [spelled[x] for x in kept]
        for fld in ID_FIELDS:
            chosen = None
            for it in c:                      # lowest-numbered run whose quote verifies
                ev = it["exp"].get(fld)
                if isinstance(ev, dict) and loc.locate(ev)[0]:
                    chosen = ev
                    if it is not c[0]:
                        log.append({"kind": "identity_quote_fallback", "experiment": e["experiment_id"],
                                    "field": fld, "taken_from_run": it["run"]})
                    break
            e[fld] = chosen if chosen is not None else first.get(fld)
        sib = vote_entries({it["run"]: [new_id.get((it["run"], s)) for s in it["exp"].get("shares_runs_with") or []
                                        if new_id.get((it["run"], s))] for it in c}, len(voters))
        if sib:
            e["shares_runs_with"] = sib
        notes = [f"[run {it['run']}] {it['exp']['note']}" for it in c if it["exp"].get("note")]
        if notes:
            e["note"] = " ".join(notes)
        e["alignment"] = {"agreement": "unanimous" if len(c) == len(voters) else "majority",
                          "run_ids": {str(it["run"]): it["exp"].get("experiment_id") for it in c}}
        out_exps.append(e)

    # header
    hdr = {r: recs[r].get("header", {}) for r in voters}
    asp = vote_plain({r: hdr[r].get("appendix_start_page") for r in voters}, voters)
    sup = vote_plain({r: hdr[r].get("separate_supplement") for r in voters}, voters)
    urls, kinds = {}, defaultdict(dict)
    for r in voters:
        for ev in hdr[r].get("artifact_urls") or []:
            if ev.get("evidence_type") in ("quote", "equation") and loc.locate(ev)[0]:
                key = str(ev.get("value", "")).strip().lower().rstrip("/")
                urls.setdefault(key, ev)
                kinds[key][r] = ev.get("artifact_kind")
    art = []
    for key, ev in urls.items():
        kind = Counter(kinds[key].values()).most_common(1)[0][0]
        art.append({**ev, "artifact_kind": kind, "runs": sorted(kinds[key])})
    if not art:
        art = [ev for ev in (hdr[voters[0]].get("artifact_urls") or [])
               if ev.get("evidence_type") not in ("quote", "equation")]
    exhibits, ex_runs = {}, Counter()
    for r in voters:
        for x in recs[r].get("non_experiment_exhibits") or []:
            key = label_key(x.get("label", ""))
            exhibits.setdefault(key, x)
            ex_runs[key] += 1
    first = recs[runs[0]]
    return {
        "row_id": first.get("row_id"), "pdf_files": first.get("pdf_files"),
        "header": {"appendix_start_page": None if asp["value"] == UNKNOWN else asp["value"],
                   "separate_supplement": None if sup["value"] == UNKNOWN else sup["value"],
                   "artifact_urls": art,
                   "alignment": {"appendix_start_page": asp, "separate_supplement": sup}},
        "experiments": out_exps,
        "non_experiment_exhibits": [x for k, x in exhibits.items() if ex_runs[k] >= need],
        "judgment_calls": [{**j, "run": r} for r in runs for j in recs[r].get("judgment_calls") or []],
        "notes": " ".join(f"[run {r}] {recs[r]['notes']}" for r in runs if recs[r].get("notes")),
        "alignment": {"n_runs": len(runs), "runs_voting": voters, "status": status, "log": log},
    }


# ------------------------------------------------------------------ pass 2
def _vote_experiments(frozen, recs, runs, loc, unsettled):
    out = []
    for fe in frozen["experiments"]:
        eid = fe["experiment_id"]
        ex = {r: next((e for e in recs[r].get("experiments", []) if e.get("experiment_id") == eid), None)
              for r in runs}
        o = {"experiment_id": eid}
        for block, fields in list(BLOCKS.items()) + [("generator_block", GEN_FIELDS)]:
            have = [r for r in runs if ex[r] and isinstance(ex[r].get(block), dict)]
            if not have:
                o[block] = None
                continue
            o[block] = {}
            for f in fields:
                evs = {r: ex[r][block].get(f) for r in have}
                eligible = None
                if f in PARENT:
                    pb, pf = PARENT[f]
                    parent = (o.get(pb) or {}).get(pf)
                    eligible = set()
                    if parent and parent["agreement"] != "unsettled":
                        eligible = {r for r in have if isinstance((ex[r].get(pb) or {}).get(pf), dict)
                                    and category(pf, ex[r][pb][pf].get("value")) == category(pf, parent["value"])}
                slot = vote_slot(f, evs, runs, loc, eligible)
                if eligible is not None and not eligible and all(v is None for v in evs.values()):
                    slot = {"value": None, "agreement": "unanimous", "run_values": slot["run_values"], "evidence": []}
                o[block][f] = slot
                if slot["agreement"] == "unsettled":
                    unsettled.append(f"{eid}.{block}.{f}")
        notes = [f"[run {r}] {ex[r]['note']}" for r in runs if ex[r] and ex[r].get("note")]
        if notes:
            o["note"] = " ".join(notes)
        out.append(o)
    return out


def _vote_sweeps(frozen_ids, recs, runs, loc, log, unsettled):
    base = runs[:BASE_RUNS]
    clusters = []
    for r in runs:
        for i, s in enumerate(recs[r].get("sweeps", [])):
            pq = s.get("parameter_quote") if isinstance(s.get("parameter_quote"), dict) else {}
            if s.get("experiment_id") not in frozen_ids:
                continue
            if not loc.locate(pq)[0]:
                log.append({"kind": "sweep_quote_not_verified", "run": r, "sweep": s.get("sweep_id")})
                continue
            t = name_tokens(pq.get("value"))
            cands = [c for c in clusters if c["eid"] == s["experiment_id"] and r not in c["members"]]
            exact = [c for c in cands if c["tokens"] == t]
            part = [c for c in cands if t and c["tokens"] and (t <= c["tokens"] or c["tokens"] <= t)]
            pick = exact[0] if len(exact) == 1 else (part[0] if not exact and len(part) == 1 else None)
            if pick is None and (len(exact) > 1 or (not exact and len(part) > 1)):
                log.append({"kind": "ambiguous_sweep_name", "run": r, "sweep": s.get("sweep_id"),
                            "name": pq.get("value")})
            if pick is not None:
                pick["members"][r] = s
                pick["pos"].append(i)
            elif r in base:
                clusters.append({"eid": s["experiment_id"], "tokens": t, "members": {r: s}, "pos": [i]})
            else:
                log.append({"kind": "further_run_sweep_unmatched", "run": r, "sweep": s.get("sweep_id")})
    need = len(base) // 2 + 1
    order = {e: k for k, e in enumerate(frozen_ids)}
    kept = [c for c in clusters if sum(r in base for r in c["members"]) >= need]
    for c in clusters:
        if c not in kept:
            for r, s in c["members"].items():
                log.append({"kind": "single_run_sweep", "run": r, "sweep": s.get("sweep_id"),
                            "experiment": c["eid"], "name": (s.get("parameter_quote") or {}).get("value")})
    kept.sort(key=lambda c: (order[c["eid"]], sum(c["pos"]) / len(c["pos"])))
    out, sweep_map = [], {r: {} for r in runs}
    for k, c in enumerate(kept):
        sid, m = f"S{k + 1}", c["members"]
        for r, s in m.items():
            sweep_map[r][s.get("sweep_id")] = sid
        axis = vote_plain({r: category("axis", s.get("axis")) for r, s in m.items()}, runs)
        dgp = {r for r, s in m.items() if category("axis", s.get("axis")) == axis["value"] == "DGP parameter"}
        ada = vote_slot("authors_describe_as", {r: s.get("authors_describe_as") for r, s in m.items()},
                        runs, loc, dgp)
        if axis["agreement"] != "unsettled" and axis["value"] != "DGP parameter":
            ada = {"value": None, "agreement": axis["agreement"], "run_values": ada["run_values"], "evidence": []}
        o = {"sweep_id": sid, "experiment_id": c["eid"], "axis": axis,
             "parameter_quote": vote_slot("parameter_quote", {r: s.get("parameter_quote") for r, s in m.items()},
                                          runs, loc),
             "authors_describe_as": ada,
             "presented": vote_plain({r: s.get("presented") for r, s in m.items()}, runs),
             "alignment": {"agreement": "unanimous" if all(r in m for r in base) else "majority",
                           "run_sweep_ids": {str(r): s.get("sweep_id") for r, s in m.items()}}}
        for f in ("axis", "authors_describe_as", "presented"):
            if o[f]["agreement"] == "unsettled":
                unsettled.append(f"{sid}.{f}")
        out.append(o)
    return out, sweep_map


def _vote_claims(frozen_ids, recs, runs, loc, sweep_map, log, unsettled):
    base = runs[:BASE_RUNS]
    need = len(base) // 2 + 1
    items = []
    for r in runs:
        for i, c in enumerate(recs[r].get("claims", [])):
            ok, place = loc.locate(claim_evidence(c))
            if not ok or place is None:
                log.append({"kind": "claim_quote_not_verified", "run": r, "claim_index": i})
                continue
            items.append({"run": r, "idx": i, "claim": c, "place": place})
    base_items = [it for it in items if it["run"] in base]
    parent = list(range(len(base_items)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for a in range(len(base_items)):
        for b in range(a):
            if same_place(base_items[a]["place"], base_items[b]["place"]):
                parent[find(a)] = find(b)
    groups = defaultdict(list)
    for a, it in enumerate(base_items):
        groups[find(a)].append(it)
    passages = sorted(groups.values(), key=lambda g: min(it["place"] for it in g))
    extras = [it for it in items if it["run"] not in base]
    claims, single = [], []
    for g in passages:
        if len({it["run"] for it in g}) < need:
            for it in g:
                single.append({**it["claim"], "run": it["run"]})
            continue
        members = list(g)
        for (r, t), k in Counter((it["run"], it["claim"].get("claim_type")) for it in g).items():
            if k > 1:
                log.append({"kind": "two_records_same_type_on_passage", "run": r, "claim_type": t,
                            "page": g[0]["place"][1]})
        type_runs = defaultdict(set)
        for it in g:
            type_runs[it["claim"].get("claim_type")].add(it["run"])
        kept, n_voting, further = [t for t, rs in type_runs.items() if len(rs) >= need], len(base), False
        if not kept and extras:
            further, n_voting = True, len(runs)
            members += [it for it in extras if any(same_place(it["place"], m["place"]) for m in g)]
            type_runs = defaultdict(set)
            for it in members:
                type_runs[it["claim"].get("claim_type")].add(it["run"])
            kept = [t for t, rs in type_runs.items() if len(rs) >= n_voting // 2 + 1]
        typed = bool(kept)
        if not typed:
            kept = [UNKNOWN]
            unsettled.append(f"claim passage p.{g[0]['place'][1]} @{min(it['place'][2] for it in g)}: claim_type")
        for t in sorted(kept, key=str):
            ms = {}
            for it in sorted(members, key=lambda it: (it["run"], it["idx"])):
                if (not typed or it["claim"].get("claim_type") == t) and it["run"] not in ms:
                    ms[it["run"]] = it
            if not further:       # extra runs may still vote on this claim's unsettled fields
                for it in sorted(extras, key=lambda it: (it["run"], it["idx"])):
                    if it["claim"].get("claim_type") == t and it["run"] not in ms and any(
                            same_place(it["place"], m["place"]) for m in g):
                        ms[it["run"]] = it
            prim = ms[min(ms)]["claim"]
            cid = f"C{len(claims) + 1}"
            location = vote_plain({r: it["claim"].get("location") for r, it in ms.items()}, runs)
            o = {"claim_id": cid, "quote": prim.get("quote"), "pdf_file": prim.get("pdf_file"),
                 "page": prim.get("page"), "section": prim.get("section"), "claim_type": t,
                 "agreement": ("unsettled" if not typed else
                               "unanimous" if len(type_runs[t]) == n_voting else "majority"),
                 "type_votes": {str(k): sorted(v) for k, v in type_runs.items()},
                 "location": location,
                 "interpreted": (vote_plain({r: it["claim"].get("interpreted") for r, it in ms.items()}, runs)
                                 if t == "c" else None),
                 "axis": prim.get("axis"), "pointer": prim.get("pointer")}
            if further:
                o["further_runs_used"] = True
            # entries are voted by the runs that settled the type: the base runs, or all five
            mb, n_entries = (ms, len(runs)) if further else ({r: it for r, it in ms.items() if r in base}, len(base))
            if location["value"] == "proximal":
                o["links"] = [e for e in vote_entries({r: it["claim"].get("links") for r, it in mb.items()},
                                                      n_entries) if e in frozen_ids]
            else:
                o["links"] = None          # distal or unsettled: computed and voted in classification
                o["run_pointers"] = {str(r): it["claim"].get("pointer") for r, it in ms.items()}
                o["run_links"] = {str(r): it["claim"].get("links") for r, it in ms.items()}
            if t == "a" or not typed:
                mapped = {}
                for r, it in mb.items():
                    mapped[r] = []
                    for sid in it["claim"].get("sweep_links") or []:
                        if sweep_map[r].get(sid):
                            mapped[r].append(sweep_map[r][sid])
                        else:
                            log.append({"kind": "sweep_link_to_dropped_sweep", "run": r, "claim": cid, "sweep": sid})
                o["sweep_links"] = vote_entries(mapped, n_entries)
            else:
                o["sweep_links"] = None
            o["run_quotes"] = {str(r): {"quote": it["claim"].get("quote"), "start": it["place"][2],
                                         "end": it["place"][3]} for r, it in ms.items()}
            notes = [f"[run {r}] {it['claim']['note']}" for r, it in ms.items() if it["claim"].get("note")]
            if notes:
                o["note"] = " ".join(notes)
            for f in ("location", "interpreted"):
                if o[f] and o[f]["agreement"] == "unsettled":
                    unsettled.append(f"{cid}.{f}")
            claims.append(o)
    return claims, single


def align_pass2(frozen, run_records, loc):
    """frozen: the frozen pass-1 record. run_records: pass-2 records in run order (3 or 5)."""
    runs = list(range(1, len(run_records) + 1))
    recs = dict(zip(runs, run_records))
    frozen_ids = [e["experiment_id"] for e in frozen["experiments"]]
    log, unsettled = [], []
    exps = _vote_experiments(frozen, recs, runs, loc, unsettled)
    sweeps, sweep_map = _vote_sweeps(frozen_ids, recs, runs, loc, log, unsettled)
    claims, single = _vote_claims(frozen_ids, recs, runs, loc, sweep_map, log, unsettled)
    if not unsettled:
        further = "used" if len(runs) > BASE_RUNS else "not needed"
    else:
        further = "needed" if len(runs) <= BASE_RUNS else "used; unsettled slots are unknown"
    return {"row_id": frozen.get("row_id"), "n_runs": len(runs), "experiments": exps, "sweeps": sweeps,
            "claims": claims, "single_run_claims": single,
            "judgment_calls": [{**j, "run": r} for r in runs for j in recs[r].get("judgment_calls") or []],
            "alignment": {"further_runs": further, "unsettled": unsettled, "log": log}}


def agreement_rows(voted):
    """One row per voted slot: the reliability table of the e-companion is built from these."""
    rows = []

    def add(kind, rid, field, slot):
        if isinstance(slot, dict) and "agreement" in slot:
            rv = slot.get("run_values", {})
            rows.append({"row_id": voted.get("row_id"), "record": kind, "id": rid, "field": field,
                         "agreement": slot["agreement"], "value": slot.get("value"),
                         "runs_voting": sum(1 for v in rv.values() if not isinstance(v, dict) or v.get("voted", True)),
                         "further_runs_used": bool(slot.get("further_runs_used"))})
    for e in voted["experiments"]:
        for block, b in e.items():
            if isinstance(b, dict):
                for f, slot in b.items():
                    add("experiment", e["experiment_id"], f"{block}.{f}", slot)
    for s in voted["sweeps"]:
        add("sweep", s["sweep_id"], "exists", s["alignment"])
        for f in ("axis", "authors_describe_as", "presented"):
            add("sweep", s["sweep_id"], f, s[f])
    for c in voted["claims"]:
        add("claim", c["claim_id"], "claim_type", {"agreement": c["agreement"], "value": c["claim_type"]})
        for f in ("location", "interpreted"):
            add("claim", c["claim_id"], f, c[f])
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("mode", choices=["pass1", "pass2"])
    ap.add_argument("--runs", nargs="+", required=True, help="run records in run order (3 or 5)")
    ap.add_argument("--frozen", help="pass2: the frozen pass-1 record")
    ap.add_argument("--pdf", action="append", default=[], metavar="NAME=PATH")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    if len(args.runs) not in (BASE_RUNS, BASE_RUNS + 2):
        sys.exit(f"need {BASE_RUNS} or {BASE_RUNS + 2} run records, got {len(args.runs)}")
    records = [json.loads(Path(p).read_text()) for p in args.runs]
    loc = Locator(parse_pdf_args(args.pdf))
    out = Path(args.out)
    if args.mode == "pass1":
        res = align_pass1(records, loc)
        al = res["alignment"]
        print(f"{out.name}: {len(res['experiments'])} experiments frozen; status {al['status']}; "
              f"{len(al['log'])} log entries")
    else:
        if not args.frozen:
            sys.exit("pass2 needs --frozen")
        res = align_pass2(json.loads(Path(args.frozen).read_text()), records, loc)
        rows = agreement_rows(res)
        with open(out.with_suffix(".agreement.csv"), "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()) if rows else ["row_id"])
            w.writeheader()
            w.writerows(rows)
        al = res["alignment"]
        print(f"{out.name}: {len(res['experiments'])} experiments, {len(res['sweeps'])} sweeps, "
              f"{len(res['claims'])} claims, {len(res['single_run_claims'])} single-run claim records; "
              f"{len(al['unsettled'])} unsettled slots; further runs: {al['further_runs']}")
    res["alignment"]["run_files"] = [Path(p).name for p in args.runs]
    out.write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
