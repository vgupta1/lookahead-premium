#!/usr/bin/env python3
"""Compare the models of the model pilot (protocol §9, "Model pilot"). No API calls.

    python3 compare_pilot.py --tag pilot --models claude-opus-5-5 claude-fable-5-2

Reads the saved runs and voted records of each model and writes, under
data/audit_journal/05_fulltext_review/runs/<tag>/comparison/:

    report.md                 every measure agreed for the pilot, one section each
    per_paper.csv             the per-paper numbers behind the long-paper check
    hand_disagreements.csv    voted value against the hand record, field by field (3 papers)
    cross_model.csv           every matched slot where the two models' voted values differ
    adjudication_sheet.csv    the cross-model differences on the fields the headline reads,
                              with the two readings in random order as A and B (VG rules blind)
    adjudication_key.csv      which model is A and which is B for each item; do not open
                              before ruling

Measures: cost and tokens, with the cost had further runs been made only where the
three-run vote left a slot unsettled; quote verification by variant; stability across runs;
each of these against paper length; agreement with the hand records; agreement between the
models; and disagreement between runs of one model against disagreement between models.
"""
import argparse, csv, json, random, re
from collections import Counter, defaultdict
from pathlib import Path

import align_runs as A
import run_extraction as R
import validate_pass1, validate_pass2
from quotecheck import STRICT_VARIANTS, QuoteChecker

HEADLINE_FIELDS = ["prediction_role", "objective_in_prediction", "setting", "data_provenance", "y_given_x",
                   "oracle", "denominator", "ref_policy", "aggregation"]
BLOCK_OF = {f: b for b, fs in list(validate_pass2.BLOCKS.items()) + [("generator_block", A.GEN_FIELDS)] for f in fs}
HAND = {"SF0089": ("pass1_SF0089_claude_2026-12-09.json", "pass2_SF0089_claude_2026-12-10.json"),
        "SF0270": ("pass1_SF0270_claude_2026-12-09.json", "pass2_SF0270_claude_2026-12-10.json"),
        "SEED-JAIR": ("pass1_SEED-JAIR_claude_2026-12-09.json", "pass2_SEED-JAIR_claude_2026-12-10.json")}
SEED = 20261214


def pct(a, b):
    return f"{100 * a / b:.1f}%" if b else "n/a"


def cat(field, value):
    return A.category(field, value)


def spearman(xs, ys):
    def rank(v):
        order = sorted(range(len(v)), key=lambda i: v[i])
        r = [0.0] * len(v)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and v[order[j + 1]] == v[order[i]]:
                j += 1
            for k in range(i, j + 1):
                r[order[k]] = (i + j) / 2 + 1
            i = j + 1
        return r
    rx, ry = rank(xs), rank(ys)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = (sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry)) ** 0.5
    return num / den if den else float("nan")


# ------------------------------------------------------------------ records in one shape
def as_reading(frozen, voted=None, hand2=None):
    """A reading of one paper: experiments (identity + field values), sweeps, claims."""
    exps = []
    for e in frozen["experiments"]:
        vals, ev = {}, {}
        if voted is not None:
            ve = next(x for x in voted["experiments"] if x["experiment_id"] == e["experiment_id"])
            for f, b in BLOCK_OF.items():
                s = (ve.get(b) or {}).get(f)
                if s is not None:
                    vals[f] = s["value"] if s["agreement"] != "unsettled" else A.UNKNOWN
                    prim = next((x for x in s.get("evidence", []) if x.get("primary")), None)
                    ev[f] = (prim or {}).get("evidence", ""), (prim or {}).get("page", "")
        else:
            he = next(x for x in hand2["experiments"] if x["experiment_id"] == e["experiment_id"])
            for f, b in BLOCK_OF.items():
                o = (he.get(b) or {}).get(f) if isinstance(he.get(b), dict) else None
                if isinstance(he.get(b), dict):
                    vals[f] = o.get("value") if isinstance(o, dict) else None
                    ev[f] = ((o or {}).get("evidence", ""), (o or {}).get("page", "")) if isinstance(o, dict) else ("", "")
        exps.append({"id": e["experiment_id"], "identity": e, "values": vals, "evidence": ev})
    src = voted if voted is not None else hand2
    sweeps = []
    for s in src.get("sweeps", []):
        if voted is not None:
            sweeps.append({"id": s["sweep_id"], "exp": s["experiment_id"], "name": s["parameter_quote"]["value"],
                           "axis": s["axis"]["value"]})
        else:
            sweeps.append({"id": s["sweep_id"], "exp": s["experiment_id"], "name": s["parameter_quote"]["value"],
                           "axis": cat("axis", s["axis"])})
    claims = []
    for c in src.get("claims", []):
        loc_v = c["location"]["value"] if isinstance(c.get("location"), dict) else c.get("location")
        claims.append({"quote": c["quote"], "pdf_file": c.get("pdf_file"), "page": c.get("page"),
                       "type": c["claim_type"], "location": loc_v, "links": c.get("links"),
                       "sweep_links": c.get("sweep_links")})
    single = [{"quote": c["quote"], "pdf_file": c.get("pdf_file"), "page": c.get("page"), "type": c.get("claim_type")}
              for c in (voted or {}).get("single_run_claims", [])]
    return {"experiments": exps, "sweeps": sweeps, "claims": claims, "single": single}


def match_experiments(ra, rb, loc):
    recs = {1: {"experiments": [e["identity"] for e in ra["experiments"]]},
            2: {"experiments": [e["identity"] for e in rb["experiments"]]}}
    clusters = A._cluster_experiments(recs, [1, 2], loc, [])
    pairs, only_a, only_b = [], [], []
    for c in clusters:
        by = {it["run"]: it["idx"] for it in c}
        if 1 in by and 2 in by:
            pairs.append((ra["experiments"][by[1]], rb["experiments"][by[2]]))
        elif 1 in by:
            only_a.append(ra["experiments"][by[1]])
        else:
            only_b.append(rb["experiments"][by[2]])
    return pairs, only_a, only_b


def match_sweeps(ra, rb, pairs):
    out, used = [], set()
    emap = {a["id"]: b["id"] for a, b in pairs}
    for s in ra["sweeps"]:
        if s["exp"] not in emap:
            continue
        t = A.name_tokens(s["name"])
        cands = [x for x in rb["sweeps"] if x["exp"] == emap[s["exp"]] and id(x) not in used]
        hit = next((x for x in cands if A.name_tokens(x["name"]) == t), None) or next(
            (x for x in cands if t and A.name_tokens(x["name"]) and (t <= A.name_tokens(x["name"]) or A.name_tokens(x["name"]) <= t)), None)
        if hit is not None:
            used.add(id(hit))
            out.append((s, hit))
    na = sum(1 for s in ra["sweeps"] if s["exp"] in emap)
    nb = sum(1 for s in rb["sweeps"] if s["exp"] in set(emap.values()))
    return out, na, nb


def place_claims(claims, loc):
    for c in claims:
        ok, place = loc.locate(A.claim_evidence(c))
        c["place"] = place if ok else None
    return claims


def match_claims(ca, cb):
    """Passages of a matched to passages of b. Returns (pairs of type-sets, only-a, only-b)."""
    def passages(cs):
        groups = []
        for c in cs:
            if c["place"] is None:
                continue
            g = next((g for g in groups if any(A.same_place(c["place"], x["place"]) for x in g)), None)
            (g.append(c) if g is not None else groups.append([c]))
        return groups
    ga, gb = passages(ca), passages(cb)
    pairs, used = [], set()
    for g in ga:
        hit = next((k for k, h in enumerate(gb) if k not in used and any(
            A.same_place(x["place"], y["place"]) for x in g for y in h)), None)
        if hit is not None:
            used.add(hit)
            pairs.append((g, gb[hit]))
    only_a = [g for g in ga if not any(g is p[0] for p in pairs)]
    only_b = [h for k, h in enumerate(gb) if k not in used]
    return pairs, only_a, only_b


def describe(e):
    i = e["identity"]
    g = lambda k: (i.get(k) or {}).get("value", "")
    return f"{g('problem_name')} | data: {g('dataset_name')} | metric: {g('metric_name')} | {', '.join(i.get('figures_tables', []))}"


# ------------------------------------------------------------------ per-model measures
def model_measures(run, rows_meta):
    m = {"variants": Counter(), "slots": Counter(), "per_paper": {}, "field_slots": defaultdict(Counter),
         "claims": 0, "single_claims": 0, "sweeps": 0, "single_sweeps": 0, "need5_actual": 0, "need5_three_run": 0,
         "structure_errors": 0, "records": 0, "experiments": 0, "unsettled_fields": Counter()}
    usage = list(csv.DictReader(open(run.dir / "usage.csv")))
    m["usage"] = usage
    for row in run.man["papers"]:
        qc = QuoteChecker({p.name: p for p in R.pdfs_for(row)})
        frozen = R.read_json(run.pdir(row) / "frozen_pass1.json")
        ids = [e["experiment_id"] for e in frozen["experiments"]]
        types = {e["experiment_id"]: e["metric_type"]["value"] for e in frozen["experiments"]}
        pv = Counter()
        for p in (1, 2):
            for k in run.have(row, p):
                rec = R.read_json(run.run_file(row, p, k))
                m["records"] += 1
                if p == 1:
                    errs, evs = validate_pass1.validate_structure(rec), list(validate_pass1.iter_evidence(rec))
                else:
                    v = validate_pass2.validate(rec, ids, types)
                    errs, evs = v.errors, v.evidence
                m["structure_errors"] += len(errs)
                for _, ev in evs:
                    if ev.get("evidence_type") not in ("quote", "equation"):
                        continue
                    frag = ev.get("evidence", "")
                    frag = frag.split(" :: ")[0] if ev["evidence_type"] == "equation" else frag
                    try:
                        variant = qc.find(ev.get("pdf_file"), ev.get("page"), frag)[3]
                    except Exception:
                        variant = "bad file or page"
                    kind = ("strict" if variant in STRICT_VARIANTS else
                            "not found" if variant in ("not_found", "bad file or page", "empty") else "loose")
                    m["variants"][variant] += 1
                    pv[kind] += 1
        voted = R.read_json(run.pdir(row) / "voted.json")
        three = A.align_pass2(frozen, [R.read_json(run.run_file(row, 2, k)) for k in (1, 2, 3)], run.locator(row))
        need3 = bool(three["alignment"]["unsettled"])
        m["need5_three_run"] += need3
        m["need5_actual"] += len(run.have(row, 2)) == 5
        ps = Counter()
        for r_ in A.agreement_rows(three):          # stability is measured on the three base runs
            ps[r_["agreement"]] += 1
            m["field_slots"][f"{r_['record']}:{r_['field']}"][r_["agreement"]] += 1
        for s in voted["alignment"]["unsettled"]:
            k = re.sub(r"^(E\d+|S\d+|C\d+)\.", "", s)
            m["unsettled_fields"]["claim_type" if k.startswith("claim passage") else k] += 1
        m["slots"].update(ps)
        nsingle_sw = sum(1 for l in voted["alignment"]["log"] if l["kind"] == "single_run_sweep")
        m["claims"] += len(voted["claims"]); m["single_claims"] += len(voted["single_run_claims"])
        m["sweeps"] += len(voted["sweeps"]); m["single_sweeps"] += nsingle_sw
        m["experiments"] += len(frozen["experiments"])
        cost = sum(float(u["est_cost_usd"] or 0) for u in usage if u["row_id"] == row)
        cost_further = sum(float(u["est_cost_usd"] or 0) for u in usage if u["row_id"] == row and u["run"] in ("4", "5"))
        out_tok = sum(int(u["output_tokens"] or 0) for u in usage if u["row_id"] == row and u["run"] in ("1", "2", "3"))
        m["per_paper"][row] = {
            "pages": rows_meta[row]["pages"], "experiments": len(frozen["experiments"]),
            "sweeps": len(voted["sweeps"]), "claims": len(voted["claims"]),
            "single_run_claims": len(voted["single_run_claims"]),
            "fragments": sum(pv.values()), "loose": pv["loose"], "not_found": pv["not found"],
            "slots": sum(ps.values()), "not_unanimous": ps["majority"] + ps["unsettled"], "unsettled3": ps["unsettled"],
            "needs_runs_4_5": need3, "cost": cost, "cost_runs_4_5": cost_further,
            "cost_if_triggered_by_vote": cost - (0 if need3 else cost_further), "output_tokens_runs_1_3": out_tok}
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="pilot")
    ap.add_argument("--models", nargs=2, default=["claude-opus-5-5", "claude-fable-5-2"])
    args = ap.parse_args()
    runs = {mo: R.Run(args.tag, mo) for mo in args.models}
    papers = runs[args.models[0]].man["papers"]
    out = R.DATA / "runs" / args.tag / "comparison"
    out.mkdir(parents=True, exist_ok=True)
    split = {r["row_id"]: r for r in csv.DictReader(open(R.SPLIT))}
    meta = {}
    for row in papers:
        loc = A.Locator({p.name: p for p in R.pdfs_for(row)})
        npages = lambda t: len(t) - (1 if t and not t[-1].strip() else 0)     # no page after the last form feed
        meta[row] = {"pages": sum(npages(loc.qc.pages(p.name)) for p in R.pdfs_for(row)), "hand": row in HAND}
    random_rows = [r for r in papers if split[r]["set"] == "dev"]
    M = {mo: model_measures(runs[mo], meta) for mo in args.models}
    short = {mo: mo.replace("claude-", "") for mo in args.models}
    L = []
    w = L.append
    w(f"# Model pilot: {short[args.models[0]]} against {short[args.models[1]]}\n")
    w(f"*Generated by `compare_pilot.py` from the saved runs under `runs/{args.tag}/`. {len(papers)} papers: "
      f"{sum(meta[r]['hand'] for r in papers)} hand-labelled, {len(random_rows)} drawn at random from the dev set. "
      "Both models at high effort, batch and caching. Voted records were recomputed from the saved runs after the "
      "comparison and verification rules were corrected on 2026-12-14; no model was called again.*\n")

    # ---- 1 cost
    w("## 1. Cost and tokens\n")
    w("| | " + " | ".join(short[mo] for mo in args.models) + " |\n|---|" + "---|" * len(args.models))
    def line(label, fn):
        w(f"| {label} | " + " | ".join(fn(mo) for mo in args.models) + " |")
    tot = lambda mo, f: sum(int(u[f] or 0) for u in M[mo]["usage"])
    cost = lambda mo: sum(float(u["est_cost_usd"] or 0) for u in M[mo]["usage"])
    line("Responses (all parsed)", lambda mo: str(len(M[mo]["usage"])))
    line("Estimated cost of the pilot as run", lambda mo: f"${cost(mo):.2f}")
    line("Input tokens read from cache", lambda mo: pct(tot(mo, "cache_read_input_tokens"), tot(mo, "cache_read_input_tokens") + tot(mo, "cache_creation_input_tokens") + tot(mo, "input_tokens")))
    line("Output tokens per response, mean", lambda mo: f"{tot(mo, 'output_tokens') / len(M[mo]['usage']):,.0f}")
    line("Papers given runs 4 and 5, as run", lambda mo: f"{M[mo]['need5_actual']} of {len(papers)}")
    line("Papers that need runs 4 and 5 under the corrected rules", lambda mo: f"{M[mo]['need5_three_run']} of {len(papers)}")
    line("Cost had runs 4 and 5 been made only for those", lambda mo: f"${sum(p['cost_if_triggered_by_vote'] for p in M[mo]['per_paper'].values()):.2f}")
    def proj(mo, key):
        per = [M[mo]["per_paper"][r][key] for r in random_rows]
        return 316 * sum(per) / len(per)
    line("Projected full run (316 papers), as run", lambda mo: f"${proj(mo, 'cost'):,.0f}")
    line("Projected full run, corrected rules", lambda mo: f"${proj(mo, 'cost_if_triggered_by_vote'):,.0f}")
    w("\nThe projection is the mean cost of the 12 random papers times 316; the hand-labelled papers are longer "
      "than typical and are left out of it. Twelve papers give a rough figure: the per-paper cost varies "
      f"from ${min(M[args.models[0]]['per_paper'][r]['cost'] for r in random_rows):.2f} to "
      f"${max(M[args.models[0]]['per_paper'][r]['cost'] for r in random_rows):.2f} on {short[args.models[0]]}.\n")

    # ---- 2 verification
    w("## 2. Quote verification\n")
    w("Every quote and equation fragment of every run, checked against the cited page. *Strict*: found as "
      "written, allowing line-break hyphens and dropped ligatures. *Loose*: the same letters and digits in order "
      "ignoring spacing and symbols, or every word in order with other tokens between (math glyphs that the text "
      "extraction drops into a sentence), or found in the layout-preserving extraction (table rows). *Not found*: "
      "none of these.\n")
    w("| | " + " | ".join(short[mo] for mo in args.models) + " |\n|---|" + "---|" * len(args.models))
    n = lambda mo: sum(M[mo]["variants"].values())
    strict = lambda mo: sum(c for v, c in M[mo]["variants"].items() if v in STRICT_VARIANTS)
    nf = lambda mo: sum(c for v, c in M[mo]["variants"].items() if v in ("not_found", "bad file or page", "empty"))
    line("Fragments checked", lambda mo: f"{n(mo):,}")
    line("Strict", lambda mo: f"{strict(mo):,} ({pct(strict(mo), n(mo))})")
    line("Loose", lambda mo: f"{n(mo) - strict(mo) - nf(mo):,} ({pct(n(mo) - strict(mo) - nf(mo), n(mo))})")
    line("Not found", lambda mo: f"{nf(mo):,} ({pct(nf(mo), n(mo))})")
    line("Validator structure errors, all run records", lambda mo: f"{M[mo]['structure_errors']} in {M[mo]['records']} records")
    w("")

    # ---- 3 stability
    w("## 3. Stability across the three base runs of one model\n")
    w("| | " + " | ".join(short[mo] for mo in args.models) + " |\n|---|" + "---|" * len(args.models))
    s = lambda mo, k: M[mo]["slots"][k]
    ns = lambda mo: sum(M[mo]["slots"].values())
    line("Experiments frozen", lambda mo: str(M[mo]["experiments"]))
    line("Voted slots", lambda mo: f"{ns(mo):,}")
    line("Unanimous", lambda mo: f"{s(mo, 'unanimous'):,} ({pct(s(mo, 'unanimous'), ns(mo))})")
    line("Majority (2 of 3)", lambda mo: f"{s(mo, 'majority'):,} ({pct(s(mo, 'majority'), ns(mo))})")
    line("Unsettled after three runs", lambda mo: f"{s(mo, 'unsettled'):,} ({pct(s(mo, 'unsettled'), ns(mo))})")
    line("Unsettled after all runs made", lambda mo: f"{sum(M[mo]['unsettled_fields'].values())}")
    line("Claims kept / recorded by one run only", lambda mo: f"{M[mo]['claims']} / {M[mo]['single_claims']}")
    line("Sweeps kept / recorded by one run only", lambda mo: f"{M[mo]['sweeps']} / {M[mo]['single_sweeps']}")
    w("\nLeast stable fields (share of slots not unanimous across the three base runs):\n")
    w("| Field | " + " | ".join(short[mo] for mo in args.models) + " |\n|---|" + "---|" * len(args.models))
    fields = sorted(set().union(*[M[mo]["field_slots"].keys() for mo in args.models]),
                    key=lambda f: -max((M[mo]["field_slots"][f]["majority"] + M[mo]["field_slots"][f]["unsettled"]) /
                                       max(sum(M[mo]["field_slots"][f].values()), 1) for mo in args.models))
    for f in fields[:12]:
        w(f"| `{f.split(':', 1)[1]}` ({f.split(':')[0]}) | " + " | ".join(
            f"{M[mo]['field_slots'][f]['majority'] + M[mo]['field_slots'][f]['unsettled']} of {sum(M[mo]['field_slots'][f].values())}"
            for mo in args.models) + " |")
    w("")

    # ---- 4 long papers
    w("## 4. Quality against paper length\n")
    w("One row per paper, shortest first. *Not unanimous*: share of voted slots on which the three base runs did "
      "not all agree. *Single-run claims*: claim records only one run made, as a share of all claim records.\n")
    hdr = ["Paper", "Pages"]
    for mo in args.models:
        hdr += [f"{short[mo]}: not found", "loose", "not unanimous", "single-run claims", "claims per page"]
    w("| " + " | ".join(hdr) + " |\n|" + "---|" * len(hdr))
    per_rows = []
    for row in sorted(papers, key=lambda r: meta[r]["pages"]):
        cells = [row + (" (hand)" if meta[row]["hand"] else ""), str(meta[row]["pages"])]
        rec = {"row_id": row, "pages": meta[row]["pages"], "hand": meta[row]["hand"]}
        for mo in args.models:
            p = M[mo]["per_paper"][row]
            allc = p["claims"] + p["single_run_claims"]
            cells += [pct(p["not_found"], p["fragments"]), pct(p["loose"], p["fragments"]),
                      pct(p["not_unanimous"], p["slots"]), pct(p["single_run_claims"], allc),
                      f"{p['claims'] / p['pages']:.2f}"]
            rec.update({f"{short[mo]}_{k}": v for k, v in p.items()})
        per_rows.append(rec)
        w("| " + " | ".join(cells) + " |")
    with open(out / "per_paper.csv", "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=list(per_rows[0].keys()))
        wr.writeheader(); wr.writerows(per_rows)
    w("\nRank correlation with page count (Spearman, 15 papers; with so few papers only a large value means much):\n")
    w("| Measure | " + " | ".join(short[mo] for mo in args.models) + " |\n|---|" + "---|" * len(args.models))
    pg = [meta[r]["pages"] for r in papers]
    def corr(mo, fn):
        return f"{spearman(pg, [fn(M[mo]['per_paper'][r]) for r in papers]):+.2f}"
    line("Quotes not found, share", lambda mo: corr(mo, lambda p: p["not_found"] / max(p["fragments"], 1)))
    line("Quotes verified only loosely, share", lambda mo: corr(mo, lambda p: p["loose"] / max(p["fragments"], 1)))
    line("Slots not unanimous, share", lambda mo: corr(mo, lambda p: p["not_unanimous"] / max(p["slots"], 1)))
    line("Single-run claims, share", lambda mo: corr(mo, lambda p: p["single_run_claims"] / max(p["claims"] + p["single_run_claims"], 1)))
    line("Claims per page", lambda mo: corr(mo, lambda p: p["claims"] / p["pages"]))
    w("")

    # ---- readings
    readings, locs = {}, {}
    for row in papers:
        locs[row] = A.Locator({p.name: p for p in R.pdfs_for(row)})
        for mo in args.models:
            fz = R.read_json(runs[mo].pdir(row) / "frozen_pass1.json")
            rd = as_reading(fz, voted=R.read_json(runs[mo].pdir(row) / "voted.json"))
            place_claims(rd["claims"], locs[row]); place_claims(rd["single"], locs[row])
            readings[(mo, row)] = rd
        if row in HAND:
            h1, h2 = (R.read_json(R.DATA / "pilot" / f) for f in HAND[row])
            rd = as_reading(h1, hand2=h2)
            place_claims(rd["claims"], locs[row])
            readings[("hand", row)] = rd

    def compare(ra, rb, row, sink, tags):
        """Field-by-field comparison of two readings. Returns counters."""
        c = Counter()
        pairs, only_a, only_b = match_experiments(ra, rb, locs[row])
        c["exp_matched"], c["exp_only_a"], c["exp_only_b"] = len(pairs), len(only_a), len(only_b)
        for kind, lst in (("only in " + tags[0], only_a), ("only in " + tags[1], only_b)):
            for e in lst:
                sink.append({"row_id": row, "kind": "experiment " + kind, "experiment": describe(e), "field": "",
                             tags[0]: "", tags[1]: "", "evidence_" + tags[0]: "", "evidence_" + tags[1]: ""})
        for a, b in pairs:
            ta, tb = (a["identity"]["metric_type"] or {}).get("value"), (b["identity"]["metric_type"] or {}).get("value")
            for f in BLOCK_OF:
                if f in A.FREE_TEXT or f not in a["values"] or f not in b["values"]:
                    continue
                va, vb = cat(f, a["values"][f]), cat(f, b["values"][f])
                c[("n", f)] += 1
                if va != vb:
                    c[("diff", f)] += 1
                    sink.append({"row_id": row, "kind": "field", "experiment": describe(a), "field": f,
                                 tags[0]: a["values"][f], tags[1]: b["values"][f],
                                 "evidence_" + tags[0]: f"p.{a['evidence'][f][1]}: {a['evidence'][f][0]}"[:600],
                                 "evidence_" + tags[1]: f"p.{b['evidence'][f][1]}: {b['evidence'][f][0]}"[:600]})
        sw, na, nb = match_sweeps(ra, rb, pairs)
        c["sw_matched"], c["sw_a"], c["sw_b"] = len(sw), na, nb
        for x, y in sw:
            c[("n", "axis")] += 1
            if cat("axis", x["axis"]) != cat("axis", y["axis"]):
                c[("diff", "axis")] += 1
                sink.append({"row_id": row, "kind": "sweep axis", "experiment": f"{x['exp']}: sweep over {x['name']}",
                             "field": "axis", tags[0]: x["axis"], tags[1]: y["axis"],
                             "evidence_" + tags[0]: "", "evidence_" + tags[1]: ""})
        cp, ca, cb = match_claims(ra["claims"], rb["claims"])
        c["cl_matched"], c["cl_only_a"], c["cl_only_b"] = len(cp), len(ca), len(cb)
        c["cl_unplaced_a"] = sum(1 for x in ra["claims"] if x["place"] is None)
        c["cl_unplaced_b"] = sum(1 for x in rb["claims"] if x["place"] is None)
        for g, h in cp:
            if {x["type"] for x in g} == {x["type"] for x in h}:
                c["cl_same_types"] += 1
            else:
                sink.append({"row_id": row, "kind": "claim type", "experiment": "", "field": "claim_type",
                             tags[0]: "+".join(sorted({x["type"] for x in g})), tags[1]: "+".join(sorted({x["type"] for x in h})),
                             "evidence_" + tags[0]: f"p.{g[0]['page']}: {g[0]['quote']}"[:600],
                             "evidence_" + tags[1]: f"p.{h[0]['page']}: {h[0]['quote']}"[:600]})
        for kind, lst, other_single in (("only in " + tags[0], ca, rb["single"]), ("only in " + tags[1], cb, ra["single"])):
            for g in lst:
                seen_once = any(A.same_place(g[0]["place"], s_["place"]) for s_ in other_single if s_.get("place"))
                c["cl_only_but_single_in_other"] += seen_once
                sink.append({"row_id": row, "kind": "claim " + kind + (" (one run of the other recorded it)" if seen_once else ""),
                             "experiment": "", "field": "", tags[0]: "+".join(sorted({x["type"] for x in g})) if kind.endswith(tags[0]) else "",
                             tags[1]: "+".join(sorted({x["type"] for x in g})) if kind.endswith(tags[1]) else "",
                             "evidence_" + tags[0]: f"p.{g[0]['page']}: {g[0]['quote']}"[:600] if kind.endswith(tags[0]) else "",
                             "evidence_" + tags[1]: f"p.{g[0]['page']}: {g[0]['quote']}"[:600] if kind.endswith(tags[1]) else ""})
        return c

    def write_rows(path, rows, tags):
        fields = ["row_id", "kind", "experiment", "field", tags[0], tags[1], "evidence_" + tags[0], "evidence_" + tags[1]]
        with open(path, "w", newline="") as f:
            wr = csv.DictWriter(f, fieldnames=fields)
            wr.writeheader(); wr.writerows(rows)

    # ---- 5 hand records
    w("## 5. Agreement with the hand records (3 papers)\n")
    w("The hand records are Claude's hand reading of 2026-12-09/10, checked by machine for quotes and revised with "
      "VG's rulings; VG has not verified them field by field. A difference is a disagreement with that reading, "
      "not a proven error, and a reading made by a Claude model may share a model's habits.\n")
    hand_rows, HC = [], {}
    for mo in args.models:
        tot_c = Counter()
        for row in HAND:
            sink = []
            tot_c.update(compare(readings[("hand", row)], readings[(mo, row)], row, sink, ("hand", short[mo])))
            for r_ in sink:
                hand_rows.append({"model": short[mo], "row_id": r_["row_id"], "kind": r_["kind"], "experiment": r_["experiment"],
                                  "field": r_["field"], "hand": r_["hand"], "model_value": r_[short[mo]],
                                  "evidence_hand": r_["evidence_hand"], "evidence_model": r_["evidence_" + short[mo]]})
        HC[mo] = tot_c
    with open(out / "hand_disagreements.csv", "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=list(hand_rows[0].keys()) if hand_rows else ["model"])
        wr.writeheader(); wr.writerows(hand_rows)
    w("| | " + " | ".join(short[mo] for mo in args.models) + " |\n|---|" + "---|" * len(args.models))
    nfield = lambda c, fs: sum(c[("n", f)] for f in fs)
    dfield = lambda c, fs: sum(c[("diff", f)] for f in fs)
    allf = [f for f in BLOCK_OF if f not in A.FREE_TEXT]
    line("Hand experiments matched (of 14)", lambda mo: f"{HC[mo]['exp_matched']}; hand only {HC[mo]['exp_only_a']}, model only {HC[mo]['exp_only_b']}")
    line("Field values differing, all fields", lambda mo: f"{dfield(HC[mo], allf)} of {nfield(HC[mo], allf)}")
    line("Field values differing, headline fields", lambda mo: f"{dfield(HC[mo], HEADLINE_FIELDS)} of {nfield(HC[mo], HEADLINE_FIELDS)}")
    line("Hand sweeps matched", lambda mo: f"{HC[mo]['sw_matched']} of {HC[mo]['sw_a']} (model has {HC[mo]['sw_b']})")
    line("Sweep axis differing", lambda mo: f"{HC[mo][('diff', 'axis')]} of {HC[mo][('n', 'axis')]}")
    line("Hand claim passages found", lambda mo: f"{HC[mo]['cl_matched']} of {HC[mo]['cl_matched'] + HC[mo]['cl_only_a']}")
    line("  of the missed ones, recorded by one run", lambda mo: f"{HC[mo]['cl_only_but_single_in_other']}")
    line("Same claim types on found passages", lambda mo: f"{HC[mo]['cl_same_types']} of {HC[mo]['cl_matched']}")
    line("Model claim passages not in the hand record", lambda mo: f"{HC[mo]['cl_only_b']}")
    w("\nHeadline-field differences from the hand record:\n")
    w("| Paper | Field | Hand | " + " | ".join(short[mo] for mo in args.models) + " |\n|---|---|---|" + "---|" * len(args.models))
    keyed = defaultdict(dict)
    for r_ in hand_rows:
        if r_["kind"] == "field" and r_["field"] in HEADLINE_FIELDS:
            k = (r_["row_id"], r_["experiment"].split(" | ")[0][:50], r_["field"], str(r_["hand"]))
            keyed[k][r_["model"]] = str(r_["model_value"])
    for (row, exp, f, hv), d in sorted(keyed.items()):
        w(f"| {row}: {exp} | `{f}` | {hv} | " + " | ".join(d.get(short[mo], "(agrees)") for mo in args.models) + " |")
    w("")

    # ---- 6 cross-model
    ta, tb = short[args.models[0]], short[args.models[1]]
    w(f"## 6. Agreement between the models (all {len(papers)} papers)\n")
    cross_rows, XC = [], Counter()
    per_paper_x = {}
    for row in papers:
        sink = []
        c = compare(readings[(args.models[0], row)], readings[(args.models[1], row)], row, sink, (ta, tb))
        XC.update(c); per_paper_x[row] = c
        cross_rows += sink
    write_rows(out / "cross_model.csv", cross_rows, (ta, tb))
    w("| | |\n|---|---|")
    w(f"| Experiments matched | {XC['exp_matched']}; only {ta} {XC['exp_only_a']}, only {tb} {XC['exp_only_b']} |")
    w(f"| Field values differing, all fields | {dfield(XC, allf)} of {nfield(XC, allf)} ({pct(dfield(XC, allf), nfield(XC, allf))}) |")
    w(f"| Field values differing, headline fields | {dfield(XC, HEADLINE_FIELDS)} of {nfield(XC, HEADLINE_FIELDS)} ({pct(dfield(XC, HEADLINE_FIELDS), nfield(XC, HEADLINE_FIELDS))}) |")
    w(f"| Sweeps matched | {XC['sw_matched']} ({ta} has {XC['sw_a']}, {tb} has {XC['sw_b']} under matched experiments) |")
    w(f"| Sweep axis differing | {XC[('diff', 'axis')]} of {XC[('n', 'axis')]} |")
    w(f"| Claim passages in both | {XC['cl_matched']}; only {ta} {XC['cl_only_a']}, only {tb} {XC['cl_only_b']} |")
    w(f"|   of the one-model passages, recorded by one run of the other | {XC['cl_only_but_single_in_other']} |")
    w(f"| Same claim types on shared passages | {XC['cl_same_types']} of {XC['cl_matched']} |")
    w("\nBy field (matched experiments):\n\n| Field | Differ | Of |\n|---|---|---|")
    for f in sorted(allf, key=lambda f: -XC[("diff", f)]):
        if XC[("n", f)]:
            w(f"| `{f}`{' (headline)' if f in HEADLINE_FIELDS else ''} | {XC[('diff', f)]} | {XC[('n', f)]} |")
    w("\nBy paper:\n\n| Paper | Pages | Experiments matched / only one model | Headline fields differing | Claim passages both / one model |\n|---|---|---|---|---|")
    for row in sorted(papers, key=lambda r: meta[r]["pages"]):
        c = per_paper_x[row]
        w(f"| {row} | {meta[row]['pages']} | {c['exp_matched']} / {c['exp_only_a'] + c['exp_only_b']} | "
          f"{dfield(c, HEADLINE_FIELDS)} of {nfield(c, HEADLINE_FIELDS)} | {c['cl_matched']} / {c['cl_only_a'] + c['cl_only_b']} |")
    w("")

    # ---- 7 within vs between
    w("## 7. Disagreement between runs of one model, and between models\n")
    w("Experiment fields only, same closed vocabularies. *Between runs*: slots on which the three base runs of one "
      "model were not unanimous. *Between models*: matched slots on which the two voted values differ.\n")
    w("| | Share |\n|---|---|")
    for mo in args.models:
        a = sum(M[mo]["field_slots"][k]["majority"] + M[mo]["field_slots"][k]["unsettled"] for k in M[mo]["field_slots"] if k.startswith("experiment:"))
        b = sum(sum(M[mo]["field_slots"][k].values()) for k in M[mo]["field_slots"] if k.startswith("experiment:"))
        w(f"| Between runs, {short[mo]} | {a} of {b} ({pct(a, b)}) |")
    w(f"| Between models, voted values | {dfield(XC, allf)} of {nfield(XC, allf)} ({pct(dfield(XC, allf), nfield(XC, allf))}) |")
    w("")

    # ---- adjudication sheet
    rng = random.Random(SEED)
    items = [r_ for r_ in cross_rows if (r_["kind"] == "field" and r_["field"] in HEADLINE_FIELDS)
             or r_["kind"].startswith("experiment only") or r_["kind"] == "sweep axis"]
    sheet, key = [], []
    for k, r_ in enumerate(items):
        flip = rng.random() < 0.5
        A_, B_ = (tb, ta) if flip else (ta, tb)
        iid = f"X{k + 1:03d}"
        if r_["kind"].startswith("experiment only"):
            owner = ta if r_["kind"].endswith(ta) else tb
            sheet.append({"item": iid, "row_id": r_["row_id"], "question": "Is this an experiment under protocol §1.1 (a decision-quality metric is reported)?",
                          "experiment": r_["experiment"], "field": "experiment exists",
                          "reading_A": "listed" if owner == A_ else "not listed", "reading_B": "listed" if owner == B_ else "not listed",
                          "evidence_A": "", "evidence_B": "", "ruling (A / B / neither / unclear)": "", "note": ""})
        else:
            sheet.append({"item": iid, "row_id": r_["row_id"], "question": "Which reading is right?",
                          "experiment": r_["experiment"], "field": r_["field"],
                          "reading_A": r_[A_], "reading_B": r_[B_],
                          "evidence_A": r_.get("evidence_" + A_, ""), "evidence_B": r_.get("evidence_" + B_, ""),
                          "ruling (A / B / neither / unclear)": "", "note": ""})
        key.append({"item": iid, "A": A_, "B": B_})
    with open(out / "adjudication_sheet.csv", "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=list(sheet[0].keys()) if sheet else ["item"])
        wr.writeheader(); wr.writerows(sheet)
    with open(out / "adjudication_key.csv", "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=["item", "A", "B"])
        wr.writeheader(); wr.writerows(key)
    w("## 8. For adjudication\n")
    kinds = Counter("experiment listed by one model" if r_["kind"].startswith("experiment") else
                    "sweep axis" if r_["kind"] == "sweep axis" else "headline field" for r_ in items)
    w(f"`adjudication_sheet.csv` holds {len(items)} items: " + "; ".join(f"{v} {k}" for k, v in kinds.most_common()) +
      ". The two readings are in random order as A and B; `adjudication_key.csv` says which model is which and "
      "should stay closed until the rulings are in. Claim differences are in `cross_model.csv` and are not on the "
      "sheet.\n")
    (out / "report.md").write_text("\n".join(L) + "\n")
    print(f"wrote {out}/report.md, per_paper.csv, hand_disagreements.csv, cross_model.csv, "
          f"adjudication_sheet.csv ({len(items)} items), adjudication_key.csv")


if __name__ == "__main__":
    main()
