#!/usr/bin/env python3
"""Run the full-text extraction through the Message Batches API (protocol §9).

    export ANTHROPIC_API_KEY=...
    python3 run_extraction.py step --tag pilot --model claude-opus-5-5 --papers pilot --dry-run
    python3 run_extraction.py check --tag pilot --model claude-opus-5-5 --paper SW0072
    python3 run_extraction.py step --tag pilot --model claude-opus-5-5 --papers pilot --wait
    python3 run_extraction.py status --tag pilot --model claude-opus-5-5

WHAT ONE `step` DOES. It is safe to run again at any time; everything is resumed from disk.
  1. Collects every batch that has ended: saves the raw results, parses each response into a
     run record, checks it with the pass validator, logs its token usage.
  2. Runs align_runs.py wherever a paper has the runs it needs (three, or five).
  3. Submits the next batch of requests, and stops. With --wait it then polls once a minute
     and repeats until nothing is pending and nothing is left to submit.

ORDER OF REQUESTS, per paper and per model:
    pass 1 run 1 -> pass 1 runs 2,3 -> align -> [runs 4,5 if no experiment was found twice]
    pass 2 run 1 -> pass 2 runs 2,3 -> align -> [runs 4,5 if a slot is unsettled] -> done
Run 1 goes alone because it writes the prompt cache that the later runs read.

THE REQUEST (the same shape for both passes, so one cached copy of the paper serves all runs):
    system   one fixed line
    user     the main PDF, the supplement PDF if any (cache breakpoint after the last PDF),
             then the pass prompt, the row_id and file names, and for pass 2 the frozen record
Documents come before the instructions, as Anthropic's long-document guidance recommends.
Sampling parameters are omitted (current models reject them); thinking is adaptive; the
effort level is set explicitly and recorded, because the models' defaults differ.

WHAT IS RECORDED with every run record, under the key `_run`: the model the API reports
having used, the requested model, effort, prompt hash, pipeline version (git commit), batch
id, custom id, date, stop reason, token usage, and the validator's result.

FILES, under data/audit_journal/05_fulltext_review/runs/<tag>/<model>/:
    manifest.json   papers, model, effort, prompt hashes; a later step refuses to mix settings
    state.json      pending batches and attempt counts
    usage.csv       one row per response: tokens by kind and an estimated cost
    _batches/       raw batch results as returned (not committed; see .gitignore)
    <row_id>/       pass1_run<k>.json, frozen_pass1.json, pass2_run<k>.json, voted.json,
                    voted.agreement.csv; <name>.raw.txt for a response that did not parse

The API key is read from ANTHROPIC_API_KEY and never written anywhere. Costs printed here
are estimates from the list prices below; the Console's billing page is the authority.
"""
import argparse, base64, csv, datetime, hashlib, json, os, re, subprocess, sys, time
import urllib.error, urllib.request
from pathlib import Path

import align_runs, validate_pass1, validate_pass2
from quotecheck import QuoteChecker

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
ROOT = REPO.parent
DATA = REPO / "data" / "audit_journal" / "05_fulltext_review"
INCOMING = ROOT / "papers" / "journal" / "_incoming"
SPLIT = DATA / "dev_test_split_2026-12-13.csv"
ARRIVALS = REPO / "data" / "audit_journal" / "04_retrieve" / "arrival_checks_2026-10-27.csv"
OUTSIDE_CORPUS = {"SEED-JAIR": [ROOT / "papers" / "Mandi2024_JAIRSurveyBenchmark.pdf"]}

API = "https://api.anthropic.com/v1"
API_VERSION = "2023-06-01"
SYSTEM = ("You are extracting structured facts from one research paper for a literature audit. "
          "You will receive the paper as a PDF (and its supplement, if one exists), followed by "
          "the extraction instructions. Follow the instructions exactly and output a single "
          "JSON object.")
MAX_TOKENS = {1: 48000, 2: 120000}     # a hard cap on thinking + answer; not a target
MAX_ATTEMPTS = 2                        # per run: one retry after a failed or unparseable response
BATCH_BYTES = 180 * 1024 * 1024         # the API limit is 256 MB per batch
# USD per million tokens, list price (platform.claude.com/docs/en/about-claude/pricing, read
# 2026-12-12). The Batch API halves every line; the discounts stack with caching.
PRICES = {"claude-opus-5-5": {"input": 4.0, "output": 20.0, "write_5m": 5.0, "write_1h": 8.0, "read": 0.20},
          "claude-fable-5-2": {"input": 8.0, "output": 40.0, "write_5m": 10.0, "write_1h": 16.0, "read": 0.20}}
BATCH_DISCOUNT = 0.5


# ------------------------------------------------------------------ small helpers
def sha12(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:12]


def git_commit():
    try:
        return subprocess.run(["git", "-C", str(REPO), "rev-parse", "--short", "HEAD"],
                              capture_output=True, text=True, timeout=10).stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def read_json(path, default=None):
    path = Path(path)
    return json.loads(path.read_text()) if path.exists() else default


def write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")
    tmp.replace(path)


def pdfs_for(row_id):
    """The paper's PDFs, main first. The names are the names the model must cite."""
    if row_id in OUTSIDE_CORPUS:
        return OUTSIDE_CORPUS[row_id]
    main, supp = INCOMING / f"{row_id}_main.pdf", INCOMING / f"{row_id}_supp.pdf"
    return [main] + ([supp] if supp.exists() else [])


def select_papers(spec):
    if spec == "pilot":
        return [r["row_id"] for r in csv.DictReader(open(SPLIT)) if r["pilot"] == "yes"]
    if spec == "dev":
        return [r["row_id"] for r in csv.DictReader(open(SPLIT)) if r["set"].startswith("dev")]
    if spec == "all":
        return [r["row_id"] for r in csv.DictReader(open(ARRIVALS)) if r["main_sha256"]]
    return [x for x in spec.split(",") if x]


def parse_response_text(text):
    """The JSON object in a response: code fences and stray words around it are tolerated."""
    s = text.strip()
    s = re.sub(r"^```(?:json)?\s*", "", s)
    s = re.sub(r"\s*```$", "", s)
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        a, b = s.find("{"), s.rfind("}")
        if a < 0 or b <= a:
            raise
        return json.loads(s[a:b + 1])


def slim_frozen(frozen):
    """The frozen record as the model sees it: identity fields only, no alignment bookkeeping."""
    exps = [{k: v for k, v in e.items() if k != "alignment"} for e in frozen["experiments"]]
    hdr = {k: v for k, v in frozen.get("header", {}).items() if k != "alignment"}
    return {"row_id": frozen.get("row_id"), "pdf_files": frozen.get("pdf_files"), "header": hdr,
            "experiments": exps, "non_experiment_exhibits": frozen.get("non_experiment_exhibits", [])}


# ------------------------------------------------------------------ the API
class ApiClient:
    def __init__(self, key):
        self.key = key

    def _call(self, method, url, body=None, timeout=600):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "x-api-key": self.key, "anthropic-version": API_VERSION, "content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"HTTP {e.code} from {method} {url}: {e.read().decode(errors='replace')[:2000]}")

    def _get(self, url, tries=4):
        for k in range(tries):          # reads are safe to repeat; a batch create is not
            try:
                return self._call("GET", url)
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                if k == tries - 1:
                    raise
                time.sleep(5 * (k + 1))

    def create_batch(self, requests):
        return json.loads(self._call("POST", f"{API}/messages/batches", {"requests": requests}, timeout=1800))["id"]

    def get_batch(self, batch_id):
        return json.loads(self._get(f"{API}/messages/batches/{batch_id}"))

    def get_results(self, batch):
        return self._get(batch["results_url"]).decode()

    def message(self, params):
        return json.loads(self._call("POST", f"{API}/messages", params, timeout=1200))


# ------------------------------------------------------------------ one model's run
class Run:
    def __init__(self, tag, model, papers=None, effort="high", cache_ttl="1h", client=None, out=print):
        self.dir = DATA / "runs" / tag / model
        self.tag, self.model, self.client, self.out = tag, model, client, out
        self.prompts = {1: HERE / "pass1_prompt.md", 2: HERE / "pass2_prompt.md"}
        hashes = {"pass1": sha12(self.prompts[1]), "pass2": sha12(self.prompts[2])}
        man = read_json(self.dir / "manifest.json")
        if man is None:
            if not papers:
                sys.exit("no manifest yet for this tag and model: pass --papers")
            man = {"tag": tag, "model": model, "effort": effort, "cache_ttl": cache_ttl, "papers": papers,
                   "prompt_hashes": hashes, "system_sha": hashlib.sha256(SYSTEM.encode()).hexdigest()[:12],
                   "created": datetime.datetime.now().isoformat(timespec="seconds"),
                   "pipeline_version_at_creation": git_commit()}
            self.new_manifest = man
        else:
            self.new_manifest = None
            if man["prompt_hashes"] != hashes:
                sys.exit(f"the prompts changed since this run began (manifest {man['prompt_hashes']}, now "
                         f"{hashes}). A changed prompt is a new run: use a new --tag.")
            if papers and papers != man["papers"]:
                sys.exit("--papers differs from this run's manifest; omit --papers or use a new --tag")
            for k, v in (("effort", effort), ("cache_ttl", cache_ttl)):
                if v is not None and man[k] != v:
                    sys.exit(f"--{k.replace('_', '-')} {v} differs from this run's manifest ({man[k]}); use a new --tag")
        self.man = man
        self.state = read_json(self.dir / "state.json", {"pending": {}, "attempts": {}, "batches": []})

    # ---- files
    def pdir(self, row):
        return self.dir / row

    def run_file(self, row, p, k):
        return self.pdir(row) / f"pass{p}_run{k}.json"

    def have(self, row, p):
        return [k for k in range(1, 6) if self.run_file(row, p, k).exists()]

    def save_state(self):
        if self.new_manifest is not None:
            write_json(self.dir / "manifest.json", self.new_manifest)
            self.new_manifest = None
        write_json(self.dir / "state.json", self.state)

    def locator(self, row):
        return align_runs.Locator({p.name: p for p in pdfs_for(row)})

    # ---- requests
    def build_params(self, row, p, max_tokens=None):
        pdfs = pdfs_for(row)
        content = []
        for path in pdfs:
            content.append({"type": "document", "source": {
                "type": "base64", "media_type": "application/pdf",
                "data": base64.standard_b64encode(path.read_bytes()).decode()}})
        if self.man["cache_ttl"] != "off":
            cc = {"type": "ephemeral"}
            if self.man["cache_ttl"] == "1h":
                cc["ttl"] = "1h"
            content[-1]["cache_control"] = cc
        names = ", ".join(f"`{x.name}`" for x in pdfs)
        text = self.prompts[p].read_text() + (
            f"\n\n---\n\nrow_id: {row}\nPDF files, in the order given above: {names}. "
            "Use exactly these names in every `pdf_file` field.\n")
        if p == 2:
            frozen = read_json(self.pdir(row) / "frozen_pass1.json")
            text += ("\nThe frozen pass-1 record (file name `frozen_pass1.json`):\n\n"
                     + json.dumps(slim_frozen(frozen), ensure_ascii=False, indent=1) + "\n")
        content.append({"type": "text", "text": text})
        return {"model": self.model, "max_tokens": max_tokens or MAX_TOKENS[p], "system": SYSTEM,
                "thinking": {"type": "adaptive"}, "output_config": {"effort": self.man["effort"]},
                "messages": [{"role": "user", "content": content}]}

    def custom_id(self, row, p, k):
        n = self.state["attempts"].get(f"{row}|{p}|{k}", 0) + 1
        return f"{row}_p{p}_r{k}_a{n}"

    # ---- what each paper needs next
    def wanted(self, row):
        """Return (list of (pass, run) to request, status word)."""
        pending = {tuple(v["key"]) for v in self.state["pending"].values() if v["key"][0] == row}
        if pending:
            return [], "waiting"

        def need(p, runs):
            todo = [k for k in runs if not self.run_file(row, p, k).exists()]
            dead = [k for k in todo if self.state["attempts"].get(f"{row}|{p}|{k}", 0) >= MAX_ATTEMPTS]
            return todo, dead
        frozen = read_json(self.pdir(row) / "frozen_pass1.json")
        voted = read_json(self.pdir(row) / "voted.json")
        if voted is not None and voted["alignment"]["further_runs"] != "needed":
            return [], "done"
        if frozen is not None and frozen["alignment"]["status"] == "frozen":
            p = 2
            stages = [[1], [2, 3]] + ([[4, 5]] if voted is not None else [])
        elif frozen is not None and frozen["alignment"]["status"] == "to_vg":
            return [], "to_vg"
        elif frozen is not None and frozen["alignment"]["status"] == "no_experiments":
            return [], "no experiments"
        else:
            p = 1
            stages = [[1], [2, 3]] + ([[4, 5]] if frozen is not None else [])
        for runs in stages:
            todo, dead = need(p, runs)
            if dead:
                return [], f"failed (pass {p} run {dead[0]}, {MAX_ATTEMPTS} attempts)"
            if todo:
                return [(p, k) for k in todo], f"pass {p}"
        return [], f"align pass {p}"

    # ---- alignment
    def align(self, row, force=False):
        """Align whatever is ready for this paper. Returns True if a file was written.
        force: recompute the voted record from the saved pass-2 runs even if one exists."""
        frozen_path, voted_path = self.pdir(row) / "frozen_pass1.json", self.pdir(row) / "voted.json"
        frozen = read_json(frozen_path)
        loc = None
        if frozen is None or frozen["alignment"]["status"] == "needs_further_runs":
            have = self.have(row, 1)
            n = 5 if len(have) == 5 else (3 if have[:3] == [1, 2, 3] and frozen is None else 0)
            if not n:
                return False
            loc = self.locator(row)
            recs = [read_json(self.run_file(row, 1, k)) for k in range(1, n + 1)]
            res = align_runs.align_pass1(recs, loc)
            if not any(r.get("experiments") for r in recs):
                res["alignment"]["status"] = "no_experiments"
            res["alignment"]["run_files"] = [f"pass1_run{k}.json" for k in range(1, n + 1)]
            write_json(frozen_path, res)
            return True
        if frozen["alignment"]["status"] != "frozen":
            return False
        voted = read_json(voted_path)
        have = self.have(row, 2)
        n = 5 if len(have) == 5 else (3 if have[:3] == [1, 2, 3] and (voted is None or force) else 0)
        if not n or (voted is not None and voted["n_runs"] == n and not force):
            return False
        loc = self.locator(row)
        recs = [read_json(self.run_file(row, 2, k)) for k in range(1, n + 1)]
        res = align_runs.align_pass2(frozen, recs, loc)
        res["alignment"]["run_files"] = [f"pass2_run{k}.json" for k in range(1, n + 1)]
        write_json(voted_path, res)
        rows = align_runs.agreement_rows(res)
        with open(voted_path.with_suffix(".agreement.csv"), "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()) if rows else ["row_id"])
            w.writeheader()
            w.writerows(rows)
        return True

    # ---- results
    def cost(self, usage):
        pr = PRICES.get(self.model)
        if not pr:
            return ""
        cc = usage.get("cache_creation") or {}
        w1h = cc.get("ephemeral_1h_input_tokens")
        w5m = cc.get("ephemeral_5m_input_tokens")
        if w1h is None and w5m is None:
            created = usage.get("cache_creation_input_tokens") or 0
            w1h, w5m = (created, 0) if self.man["cache_ttl"] == "1h" else (0, created)
        usd = ((usage.get("input_tokens") or 0) * pr["input"] + (w1h or 0) * pr["write_1h"]
               + (w5m or 0) * pr["write_5m"] + (usage.get("cache_read_input_tokens") or 0) * pr["read"]
               + (usage.get("output_tokens") or 0) * pr["output"]) / 1e6
        return round(usd * BATCH_DISCOUNT, 4)

    def log_usage(self, custom_id, key, batch_id, outcome, msg):
        usage = (msg or {}).get("usage") or {}
        path = self.dir / "usage.csv"
        new = not path.exists()
        fields = ["date", "custom_id", "row_id", "pass", "run", "batch_id", "outcome", "model_reported",
                  "stop_reason", "input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens",
                  "output_tokens", "est_cost_usd"]
        with open(path, "a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            if new:
                w.writeheader()
            w.writerow({"date": datetime.date.today().isoformat(), "custom_id": custom_id, "row_id": key[0],
                        "pass": key[1], "run": key[2], "batch_id": batch_id, "outcome": outcome,
                        "model_reported": (msg or {}).get("model", ""), "stop_reason": (msg or {}).get("stop_reason", ""),
                        **{k: usage.get(k, 0) or 0 for k in fields[9:13]},
                        "est_cost_usd": self.cost(usage) if usage else ""})

    def accept(self, custom_id, key, batch_id, result):
        """Turn one batch result into a run record on disk. Returns the outcome word."""
        row, p, k = key
        msg = result.get("message") if result.get("type") == "succeeded" else None
        if msg is None:
            self.log_usage(custom_id, key, batch_id, result.get("type", "error"), None)
            return result.get("type", "error")
        text = "".join(b.get("text", "") for b in msg.get("content", []) if b.get("type") == "text")
        outcome, rec = "ok", None
        if msg.get("stop_reason") == "max_tokens":
            outcome = "cut off at max_tokens"
        else:
            try:
                rec = parse_response_text(text)
                if not isinstance(rec, dict):
                    outcome, rec = "not a JSON object", None
            except json.JSONDecodeError:
                outcome = "unparseable"
        if rec is not None and p == 2:
            frozen = read_json(self.pdir(row) / "frozen_pass1.json")
            want = [e["experiment_id"] for e in frozen["experiments"]]
            if [e.get("experiment_id") for e in rec.get("experiments", []) if isinstance(e, dict)] != want:
                outcome, rec = "experiment IDs differ from the frozen record", None
        if rec is None:
            self.pdir(row).mkdir(parents=True, exist_ok=True)
            (self.pdir(row) / f"pass{p}_run{k}.{custom_id}.raw.txt").write_text(text)
            self.log_usage(custom_id, key, batch_id, outcome, msg)
            return outcome
        qc = QuoteChecker({x.name: x for x in pdfs_for(row)})
        if p == 1:
            errors = validate_pass1.validate_structure(rec)
            evidence = list(validate_pass1.iter_evidence(rec))
        else:
            types = {e["experiment_id"]: (e.get("metric_type") or {}).get("value") for e in frozen["experiments"]}
            v = validate_pass2.validate(rec, want, types)
            errors, evidence = v.errors, v.evidence
        import contextlib, io
        with contextlib.redirect_stdout(io.StringIO()):       # the checker prints each miss; we count them
            for loc, ev in evidence:
                qc.check(loc, ev)
        checked = [r for r in qc.rows if r["variant"] != "unchecked"]
        rec["_run"] = {"model_requested": self.model, "model_reported": msg.get("model"),
                       "effort": self.man["effort"], "prompt_hash": self.man["prompt_hashes"][f"pass{p}"],
                       "pipeline_version": git_commit(), "batch_id": batch_id, "custom_id": custom_id,
                       "run_date": datetime.date.today().isoformat(), "stop_reason": msg.get("stop_reason"),
                       "usage": msg.get("usage"), "structure_errors": errors,
                       "fragments_checked": len(checked), "fragments_failed": qc.failures}
        write_json(self.run_file(row, p, k), rec)
        self.log_usage(custom_id, key, batch_id, outcome, msg)
        return outcome

    def collect(self):
        """Fetch every ended batch. Returns the number of batches still in progress."""
        by_batch = {}
        for cid, v in self.state["pending"].items():
            by_batch.setdefault(v["batch_id"], []).append(cid)
        open_batches = 0
        for batch_id, cids in by_batch.items():
            batch = self.client.get_batch(batch_id)
            if batch.get("processing_status") != "ended":
                open_batches += 1
                continue
            raw = self.client.get_results(batch)
            (self.dir / "_batches").mkdir(parents=True, exist_ok=True)
            (self.dir / "_batches" / f"{batch_id}.jsonl").write_text(raw)
            seen, tally = set(), {}
            for line in raw.splitlines():
                if not line.strip():
                    continue
                item = json.loads(line)
                cid = item.get("custom_id")
                if cid not in self.state["pending"]:
                    continue
                key = self.state["pending"][cid]["key"]
                outcome = self.accept(cid, key, batch_id, item.get("result", {}))
                tally[outcome] = tally.get(outcome, 0) + 1
                seen.add(cid)
                akey = f"{key[0]}|{key[1]}|{key[2]}"
                self.state["attempts"][akey] = self.state["attempts"].get(akey, 0) + 1
                del self.state["pending"][cid]
            for cid in cids:                       # a request the results file does not mention
                if cid not in seen and cid in self.state["pending"]:
                    key = self.state["pending"][cid]["key"]
                    akey = f"{key[0]}|{key[1]}|{key[2]}"
                    self.state["attempts"][akey] = self.state["attempts"].get(akey, 0) + 1
                    self.log_usage(cid, key, batch_id, "missing from results", None)
                    tally["missing from results"] = tally.get("missing from results", 0) + 1
                    del self.state["pending"][cid]
            self.save_state()
            self.out(f"collected {batch_id}: " + ", ".join(f"{n} {o}" for o, n in sorted(tally.items())))
        return open_batches

    # ---- one step
    def step(self, dry_run=False):
        open_batches = 0 if dry_run else self.collect()
        todo, status = [], {}
        for row in self.man["papers"]:
            while not dry_run and self.align(row):
                pass
            reqs, status[row] = self.wanted(row)
            todo += [(row, p, k) for p, k in reqs]
        submitted = 0
        chunk, size = [], 0

        def flush():
            nonlocal chunk, size, submitted
            if not chunk:
                return
            if dry_run:
                self.out(f"dry run: would submit a batch of {len(chunk)} requests, {size / 1e6:.1f} MB")
            else:
                batch_id = self.client.create_batch([{"custom_id": c, "params": prm} for c, _, prm in chunk])
                for cid, key, _ in chunk:
                    self.state["pending"][cid] = {"batch_id": batch_id, "key": list(key)}
                self.state["batches"].append({"batch_id": batch_id, "requests": len(chunk),
                                              "submitted": datetime.datetime.now().isoformat(timespec="seconds")})
                self.save_state()
                self.out(f"submitted {batch_id}: {len(chunk)} requests, {size / 1e6:.1f} MB")
            submitted += len(chunk)
            chunk, size = [], 0
        for row, p, k in todo:
            missing = [x for x in pdfs_for(row) if not x.exists()]
            if missing:
                status[row] = f"PDF missing: {missing[0].name}"
                continue
            params = self.build_params(row, p)
            nbytes = len(json.dumps(params))
            if chunk and size + nbytes > BATCH_BYTES:
                flush()
            chunk.append((self.custom_id(row, p, k), (row, p, k), params))
            size += nbytes
        flush()
        if not dry_run:
            self.save_state()
        return open_batches, submitted, status

    def report(self, status):
        counts = {}
        for s in status.values():
            counts[s] = counts.get(s, 0) + 1
        self.out("papers: " + "; ".join(f"{n} {s}" for s, n in sorted(counts.items())))
        for row, s in status.items():
            if s.startswith(("failed", "to_vg", "PDF missing", "no experiments")):
                self.out(f"  {row}: {s}")
        path = self.dir / "usage.csv"
        if path.exists():
            rows = list(csv.DictReader(open(path)))
            tot = lambda f: sum(int(r[f] or 0) for r in rows)
            read, created, plain = tot("cache_read_input_tokens"), tot("cache_creation_input_tokens"), tot("input_tokens")
            cost = sum(float(r["est_cost_usd"] or 0) for r in rows)
            share = read / (read + created + plain) if read + created + plain else 0
            self.out(f"usage so far: {len(rows)} responses; input {plain + created + read:,} tokens "
                     f"({share:.0%} read from cache, {created:,} written to cache); output {tot('output_tokens'):,}; "
                     f"estimated cost ${cost:,.2f}")


def main():
    ap = argparse.ArgumentParser(description="Full-text extraction runner (see the module docstring).")
    ap.add_argument("command", choices=["step", "status", "check", "realign"])
    ap.add_argument("--tag", required=True, help="names the run, e.g. pilot")
    ap.add_argument("--model", required=True, help="e.g. claude-opus-5-5 or claude-fable-5-2")
    ap.add_argument("--papers", help="pilot | dev | all | comma-separated row_ids (first step only)")
    ap.add_argument("--effort", default=None, choices=["low", "medium", "high", "xhigh", "max"],
                    help="recorded in the manifest at the first step; default high")
    ap.add_argument("--cache-ttl", default=None, choices=["1h", "5m", "off"], help="default 1h")
    ap.add_argument("--paper", help="check: the row_id to send")
    ap.add_argument("--dry-run", action="store_true", help="step: build the requests, send nothing")
    ap.add_argument("--wait", action="store_true", help="step: poll once a minute until the run is finished")
    args = ap.parse_args()

    key = os.environ.get("ANTHROPIC_API_KEY")
    needs_key = args.command == "check" or (args.command == "step" and not args.dry_run)
    if needs_key and not key:
        sys.exit("set ANTHROPIC_API_KEY")
    papers = select_papers(args.papers) if args.papers else None
    exists = (DATA / "runs" / args.tag / args.model / "manifest.json").exists()
    if args.command == "check" and not exists and not papers:
        papers = [args.paper] if args.paper else sys.exit("check needs --paper (or an existing run)")
    run = Run(args.tag, args.model, papers,
              effort=args.effort or (None if exists else "high"),
              cache_ttl=args.cache_ttl or (None if exists else "1h"),
              client=ApiClient(key) if key else None)

    if args.command == "realign":
        # Recompute every voted record from the saved pass-2 runs (no API call). The frozen
        # pass-1 records are left alone: the pass-2 runs were made against them.
        n = 0
        for row in run.man["papers"]:
            frozen = read_json(run.pdir(row) / "frozen_pass1.json")
            have = run.have(row, 2)
            if frozen is None or frozen["alignment"]["status"] != "frozen" or have[:3] != [1, 2, 3]:
                continue
            if len(have) == 4:
                sys.exit(f"{row}: four pass-2 runs on disk; finish the run with `step` first")
            run.align(row, force=True)
            n += 1
        print(f"realigned {n} papers from the saved runs")
        status = {row: run.wanted(row)[1] for row in run.man["papers"]}
        run.report(status)
        return
    if args.command == "status":
        status = {row: run.wanted(row)[1] for row in run.man["papers"]}
        print(f"{len(run.state['pending'])} requests pending in "
              f"{len({v['batch_id'] for v in run.state['pending'].values()})} batches")
        run.report(status)
        return
    if args.command == "check":
        # One live (non-batch) request, to catch a malformed request before a batch does: the
        # Batches API validates requests only when the batch ends. Costs one pass-1 call at
        # the live price; the response is saved but is NOT one of the paper's runs.
        row = args.paper or run.man["papers"][0]
        msg = run.client.message(run.build_params(row, 1, max_tokens=20000))
        out = run.dir / "_check" / f"{row}_pass1.json"
        write_json(out, msg)
        text = "".join(b.get("text", "") for b in msg.get("content", []) if b.get("type") == "text")
        try:
            rec = parse_response_text(text)
            print(f"request accepted; response parses; {len(rec.get('experiments', []))} experiments listed")
        except Exception as e:
            print(f"request accepted, but the response did not parse as JSON ({e}); see {out}")
        print("stop_reason:", msg.get("stop_reason"), "| model reported:", msg.get("model"))
        print("usage:", json.dumps(msg.get("usage")))
        return
    while True:
        open_batches, submitted, status = run.step(dry_run=args.dry_run)
        run.report(status)
        active = open_batches or submitted
        if args.dry_run or not args.wait or not active:
            if not args.dry_run and active:
                print("batches are in progress: run the same command again later, or add --wait")
            break
        time.sleep(60)


if __name__ == "__main__":
    main()
