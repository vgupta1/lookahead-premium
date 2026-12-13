#!/usr/bin/env python3
"""Tests for run_extraction.py with a stand-in for the API.

No network, no key, no PDF: the stand-in answers each batch request with the pilot's hand
record for that paper (optionally perturbed), and quote positions come from the pilot's
verification reports, as in test_align_runs.py. These tests check the runner's bookkeeping:
the order of requests, resuming, retries, further runs, and what is written to disk.

Run:  python3 test_run_extraction.py
"""
import copy, csv, json, tempfile
from pathlib import Path

import run_extraction as R
import test_align_runs as T

ROWS = {"SF0089": "EG", "SF0270": "PYEPO", "SEED-JAIR": "JAIR"}


class FakeChecker:
    """Stands in for quotecheck.QuoteChecker inside Run.accept."""
    loc = None

    def __init__(self, pdf_map):
        self.rows, self.failures = [], 0

    def check(self, location, ev):
        ok, place = self.loc.locate(ev)
        checked = (ev or {}).get("evidence_type") in ("quote", "equation")
        self.failures += (not ok)
        self.rows.append({"variant": "exact" if checked else "unchecked"})


class FakeClient:
    def __init__(self, responder):
        self.responder, self.batches, self.sent = responder, {}, []

    def create_batch(self, requests):
        bid = f"msgbatch_{len(self.batches) + 1:03d}"
        self.batches[bid] = requests
        self.sent.append([r["custom_id"] for r in requests])
        return bid

    def get_batch(self, bid):
        return {"id": bid, "processing_status": "ended", "results_url": bid}

    def get_results(self, batch):
        lines = []
        for r in self.batches[batch["results_url"]]:
            row, p, k, a = r["custom_id"].rsplit("_", 3)
            text = self.responder(row, int(p[1:]), int(k[1:]), int(a[1:]))
            if text is None:
                lines.append({"custom_id": r["custom_id"], "result": {"type": "errored", "error": {}}})
                continue
            lines.append({"custom_id": r["custom_id"], "result": {"type": "succeeded", "message": {
                "model": r["params"]["model"] + "-20261109", "stop_reason": "end_turn",
                "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": text}],
                "usage": {"input_tokens": 5000, "cache_creation_input_tokens": 80000 if k == "r1" else 0,
                          "cache_read_input_tokens": 0 if k == "r1" else 80000, "output_tokens": 9000}}}})
        return "\n".join(json.dumps(x) for x in lines)


def setup(responder, rows=("SF0089",)):
    tmp = Path(tempfile.mkdtemp())
    R.DATA = tmp
    pdfdir = tmp / "pdfs"
    pdfdir.mkdir()
    hand, locs = {}, {}
    for row in rows:
        p1, p2, loc = T.load(ROWS[row])
        hand[row], locs[row] = (p1, p2), loc
        for name in p1["pdf_files"]:
            (pdfdir / name).write_bytes(b"%PDF-1.4 stand-in")
    R.pdfs_for = lambda row: [pdfdir / n for n in hand[row][0]["pdf_files"]]
    R.Run.locator = lambda self, row: locs[row]
    FakeChecker.loc = None
    R.QuoteChecker = lambda pdf_map: _checker(locs, pdf_map)
    client = FakeClient(lambda row, p, k, a: responder(hand, row, p, k, a))
    return tmp, hand, client


def _checker(locs, pdf_map):
    c = FakeChecker(pdf_map)
    c.loc = next(l for row, l in locs.items() if any(n in pdf_map for n in [f[0] for f in l.bases]))
    return c


def plain(hand, row, p, k, a):
    return json.dumps(hand[row][p - 1], ensure_ascii=False)


def drive(tag, client, papers, lines=None, max_steps=12):
    """Run steps until nothing is pending or submitted. Returns the last status."""
    for i in range(max_steps):
        run = R.Run(tag, "claude-opus-5-5", papers if i == 0 else None,
                    effort="high" if i == 0 else None, cache_ttl="1h" if i == 0 else None,
                    client=client, out=(lines.append if lines is not None else (lambda s: None)))
        open_batches, submitted, status = run.step()
        if not open_batches and not submitted:
            return run, status
    raise AssertionError("the run did not finish")


def test_happy_path_order_and_files():
    rows = list(ROWS)
    tmp, hand, client = setup(plain, rows)
    run, status = drive("t", client, rows)
    assert set(status.values()) == {"done"}, status
    # four rounds: pass 1 run 1; pass 1 runs 2,3; pass 2 run 1; pass 2 runs 2,3
    assert [len(b) for b in client.sent] == [3, 6, 3, 6], client.sent
    assert all(c.endswith("_p1_r1_a1") for c in client.sent[0])
    assert sorted(c.split("_")[-2] for c in client.sent[3]) == ["r2"] * 3 + ["r3"] * 3
    for row in rows:
        d = run.pdir(row)
        voted = json.loads((d / "voted.json").read_text())
        assert voted["alignment"]["further_runs"] == "not needed" and voted["n_runs"] == 3
        assert len(voted["claims"]) == len(hand[row][1]["claims"])
        rec = json.loads((d / "pass2_run2.json").read_text())
        meta = rec["_run"]
        assert meta["model_reported"] == "claude-opus-5-5-20261109" and meta["effort"] == "high"
        assert meta["structure_errors"] == [] and meta["fragments_failed"] == 0 and meta["fragments_checked"] > 50
        assert (d / "voted.agreement.csv").exists()
    usage = list(csv.DictReader(open(run.dir / "usage.csv")))
    assert len(usage) == 18 and all(u["outcome"] == "ok" for u in usage)
    assert abs(float(usage[0]["est_cost_usd"]) - 0.5 * (5000 * 4 + 80000 * 8 + 9000 * 20) / 1e6) < 1e-6
    assert json.loads((run.dir / "state.json").read_text())["pending"] == {}
    run2, status2 = drive("t", client, None)             # running again does nothing
    assert len(client.sent) == 4 and set(status2.values()) == {"done"}


def test_request_shape():
    tmp, hand, client = setup(plain)
    drive("t", client, ["SF0089"])
    p1 = client.batches["msgbatch_001"][0]["params"]
    p2 = client.batches["msgbatch_003"][0]["params"]
    for prm in (p1, p2):
        content = prm["messages"][0]["content"]
        assert [b["type"] for b in content] == ["document", "document", "text"]       # paper first, then the prompt
        assert "cache_control" not in content[0] and content[1]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}
        assert prm["thinking"] == {"type": "adaptive"} and prm["output_config"] == {"effort": "high"}
        assert not {"temperature", "top_p", "top_k"} & set(prm) and prm["system"] == R.SYSTEM
        assert "`SF0089_main.pdf`, `SF0089_supp.pdf`" in content[2]["text"]
    assert p1["messages"][0]["content"][:2] == p2["messages"][0]["content"][:2]       # one cached prefix for both passes
    t2 = p2["messages"][0]["content"][2]["text"]
    assert t2.startswith((R.HERE / "pass2_prompt.md").read_text()) and "frozen_pass1.json" in t2
    assert '"alignment"' not in t2 and '"metric_type"' in t2


def test_unparseable_response_is_retried_then_fails():
    def flaky(hand, row, p, k, a):
        return "I could not finish." if (p, k, a) == (1, 2, 1) else plain(hand, row, p, k, a)
    tmp, hand, client = setup(flaky)
    run, status = drive("t", client, ["SF0089"])
    assert status == {"SF0089": "done"}
    assert client.sent[1] == ["SF0089_p1_r2_a1", "SF0089_p1_r3_a1"] and client.sent[2] == ["SF0089_p1_r2_a2"]
    assert (run.pdir("SF0089") / "pass1_run2.SF0089_p1_r2_a1.raw.txt").read_text() == "I could not finish."
    outcomes = [u["outcome"] for u in csv.DictReader(open(run.dir / "usage.csv"))]
    assert outcomes.count("unparseable") == 1

    def dead(hand, row, p, k, a):
        return None if (p, k) == (2, 1) else plain(hand, row, p, k, a)
    tmp, hand, client = setup(dead)
    run, status = drive("t", client, ["SF0089"])
    assert status["SF0089"].startswith("failed (pass 2 run 1"), status
    assert not (run.pdir("SF0089") / "voted.json").exists()


def test_wrong_experiment_ids_in_pass2_are_rejected():
    def renumber(hand, row, p, k, a):
        rec = copy.deepcopy(hand[row][p - 1])
        if (p, k, a) == (2, 3, 1):
            rec["experiments"].reverse()
        return json.dumps(rec, ensure_ascii=False)
    tmp, hand, client = setup(renumber)
    run, status = drive("t", client, ["SF0089"])
    assert status == {"SF0089": "done"} and "SF0089_p2_r3_a2" in sum(client.sent, [])


def test_unsettled_slot_triggers_two_further_runs():
    def split(hand, row, p, k, a):
        rec = copy.deepcopy(hand[row][p - 1])
        if p == 2:
            value = {1: "ratio of sums", 2: "mean of ratios", 3: "sum"}.get(k, "mean of ratios")
            rec["experiments"][0]["metric"]["aggregation"]["value"] = value
        return json.dumps(rec, ensure_ascii=False)
    tmp, hand, client = setup(split)
    lines = []
    run, status = drive("t", client, ["SF0089"], lines)
    assert status == {"SF0089": "done"}
    assert client.sent[-1] == ["SF0089_p2_r4_a1", "SF0089_p2_r5_a1"]
    voted = json.loads((run.pdir("SF0089") / "voted.json").read_text())
    s = voted["experiments"][0]["metric"]["aggregation"]
    assert voted["n_runs"] == 5 and s["value"] == "mean of ratios" and s["further_runs_used"]
    assert voted["alignment"]["further_runs"] == "used"


def test_paper_with_no_experiments_stops_after_pass1():
    def empty(hand, row, p, k, a):
        rec = copy.deepcopy(hand[row][0])
        rec["experiments"] = []
        return json.dumps(rec, ensure_ascii=False)
    tmp, hand, client = setup(empty)
    lines = []
    run, status = drive("t", client, ["SF0089"], lines)
    assert status == {"SF0089": "no experiments"} and len(client.sent) == 2
    run.report(status)
    assert any("SF0089: no experiments" in x for x in lines)


def test_changed_prompt_or_settings_refuse_to_continue():
    tmp, hand, client = setup(plain)
    run, _ = drive("t", client, ["SF0089"])
    for change, kwargs in (({"prompt_hashes": {"pass1": "x", "pass2": "y"}}, {}), ({}, {"effort": "medium"})):
        man = json.loads((run.dir / "manifest.json").read_text())
        saved = copy.deepcopy(man)
        man.update(change)
        (run.dir / "manifest.json").write_text(json.dumps(man))
        try:
            R.Run("t", "claude-opus-5-5", None, client=client, **{"effort": None, "cache_ttl": None, **kwargs})
            raise AssertionError("should have refused")
        except SystemExit as e:
            assert "new --tag" in str(e)
        (run.dir / "manifest.json").write_text(json.dumps(saved))


def test_parse_response_text():
    assert R.parse_response_text('```json\n{"a": 1}\n```') == {"a": 1}
    assert R.parse_response_text('Here it is:\n{"a": {"b": 2}}\nDone.') == {"a": {"b": 2}}


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    for name, fn in tests:
        fn()
        print(f"ok  {name}")
    print(f"\nall {len(tests)} tests passed")
