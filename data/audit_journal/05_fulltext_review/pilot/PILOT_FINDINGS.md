# Pass-1 pilot — findings for VG

*2026-12-09. Hand run of the pass-1 prompt (`code/audit_journal/05_fulltext_review/pass1_prompt.md`)
by Claude on the three development papers, per `journal_extraction_protocol.md` §9. Records and
verification reports are in this folder. These three papers are development papers and must never
enter the sealed test set. This was not run through the API: it tests whether the protocol's rules
survive contact with real papers, not model behaviour.*

## What was run

| paper | record | experiments | quotes verified |
|---|---|---|---|
| E&G (SF0089, MS version + supplement) | `pass1_SF0089_claude_2026-12-09.json` | 2 | 5/5 |
| PyEPO (SF0270, Springer MPC version) | `pass1_SF0270_claude_2026-12-09.json` | 5 | 11/11 |
| PredOpt survey (seed, `papers/Mandi2024_JAIRSurveyBenchmark.pdf`) | `pass1_SEED-JAIR_claude_2026-12-09.json` | 7 | 15/15 |

Every quote was checked by `validate_pass1.py` against the same per-page text extraction as the
corpus cache (`pdftotext <pdf> -`, split on form feeds), after ligature/whitespace **and Unicode
NFC** normalization. Structure checks (IDs, vocabularies, evidence completeness) all pass.

## Protocol questions needing VG's ruling

Ordered by how much they affect the counts.

1. **The noiseless arm of a noise sweep** (hits E&G and all three PyEPO §6.1 experiments; likely
   half the synthetic literature). Noise half-width varied over {0, 0.5} is a parameter change, so
   §1.1 keeps one experiment — but §1.4's `noise` vocabulary (synthetic noisy / synthetic
   noiseless / real / semi-synthetic) has no value for an experiment spanning both, and Gate B keys
   on it. Options: (a) record `noise` per sweep arm and apply Gate B per arm; (b) add a
   "mixed" value and a rule for how Gate B treats it; (c) split noiseless arms into their own
   experiments, carving an exception into the parameters-only rule.
   **RULED (VG, 2026-12-10):** Gate B restated as "Y is a deterministic function of X in every
   arm of the experiment." The `noise` field is replaced by two extracted fields:
   `data_provenance` ∈ {synthetic, real, semi-synthetic} (feeds the §8 cross-tab and §6
   correction feasibility) and `y_given_x` ∈ {stochastic, deterministic, mixed arms, unknown}
   (feeds Gate B alone). Real data is presumed stochastic unless the paper states the targets
   are a fixed function of the features — quote required (the Warcraft case). Protocol §1.4
   edit pending with the other rulings.
2. **A second decision metric on the same runs** (PyEPO Warcraft: per-instance relative regret and
   path accuracy, both in Fig. 15). The unit definition as written makes these two experiments
   (recorded as E4/E5). Confirm that is intended, or name a primary-metric rule.
   **RULED (VG, 2026-12-10):** the rule stands as written — each differently defined decision
   metric on the same runs is its own experiment. New optional experiment field
   `shares_runs_with` (list of sibling experiment IDs; observable from shared figures/stated
   setup, no judgment call) so every count can be reported per metric-experiment and per
   physical experiment, denominator stated.
3. **Are solution-distance metrics decision-quality metrics?** Path accuracy (PyEPO §7) and the
   mismatch rate (JAIR §5.1.7) measure distance to the optimal solution, not objective value. Both
   are enumerated in the records (consistently); reading them as "no decision-quality metric" would
   drop JAIR's subset selection entirely and merge PyEPO's E5 away.
   **RULED (VG, 2026-12-10):** solution-distance metrics ARE decision-quality metrics — the
   line is metric-of-the-decision (cost, regret, or distance to an optimal decision) vs
   metric-of-the-prediction (MSE/accuracy on coefficients), which stays out. They are
   enumerated and recorded as a distinct metric type (pass-2 vocabulary: metric_type =
   solution_distance); the contamination headline will report claims on them as a separate
   category rather than through the §3 regret properties. Pass-2 draft to carry both.
4. **Figure panels contradict captions.** PyEPO's Fig. 12 caption says "under different problems";
   the figure shows shortest path and knapsack only — no TSP — and the surrounding text ("same
   instances ... as before") follows the knapsack/TSP section. Correct attribution required looking
   at the figure. Implication: the runner must read the PDF (it does), the prompt should say
   figure-to-experiment attribution comes from the panels themselves, and the verifier cannot check
   these attributions mechanically — `figures_tables` will need the human sample or run-to-run
   votes.
5. **Metric-validation exhibits with unstated setup** (PyEPO Fig. 3: regret vs unambiguous regret
   learning curves, with a written conclusion). Not enumerated in the record; strictly the rules
   could call it an experiment. A rule for these would remove a vote-splitting hazard.
   **RULED (VG, 2026-12-10):** not an experiment; recorded in a typed `non_experiment_exhibits`
   list (`kind = metric_validation`, figure label, page, one line), with a post-run review of how
   often it occurs.
6. **"Order of first appearance"** is ambiguous when datasets are described before any results
   (both PyEPO §5 and JAIR Table 2). The records order by where results first appear. If VG
   agrees, the protocol should say so, since experiment IDs must align across the three runs.
   **RULED (VG, 2026-12-10):** order = first appearance of the experiment's results; a teaser
   figure counts and is attributed to its experiment (enumeration reads the whole paper first).
7. **`repository` scope** (E&G): the only URL is the journal's Supplemental Material DOI — data and
   the online appendix, not code. Recorded as quoted, with a note. Confirm "URL as quoted" covers
   any artifact URL, or restrict to code/data repositories.
   **RULED (VG, 2026-12-10):** `repository` becomes `artifact_urls`: any artifact URL as quoted,
   each with `artifact_kind` ∈ {code repository, data, journal supplement, other}; GitHub/GitLab
   → code repository, keeping the dominant case trivially filterable.
8. **Instance variations within a problem** (JAIR: three knapsack capacities, three (ρ1, ρ2)
   matching settings, three scheduling instances, four Warcraft sizes). Recorded as one experiment
   each, with sweeps on the "problem instance or size" axis. Capacity and (ρ1, ρ2) change the
   feasible region, not just size — confirm that still falls under the axis.
   **RULED (VG, 2026-12-10):** one experiment each; §5 already defines sizes and dimensions as
   parameters of the same generator, and cross-size claims are caught either way (type (a) along
   the sweep vs type (b) across experiments) — splitting would only hollow out §8's sweep-level
   mechanism count.

## Mechanical findings

- **Unicode NFC normalization is required** on top of the workshop's ligature/whitespace rule:
  pdftotext emits "Pogančić" with combining accents, and a composed-form quote fails the page
  check. `validate_pass1.py` now normalizes both sides to NFC. The workshop's 448/448 never hit
  this because its quotes avoided accented names.
- The E&G supplement (`SF0089_supp.pdf`) is the working-paper appendix with its own printed page
  numbers (45–46); PDF pages must be used, and the record's `separate_supplement` flag plus a
  file-level rule ("anything cited to the supp file is appendix material") substitute for
  `appendix_start_page`.
- Mangled code listings and display math in the page text make some natural name-quotes
  (e.g. `pyepo.data.shortestpath` import lines) unquotable; nearby prose quotes work. The prompt's
  "prefer the passage where the paper introduces the source" rule held up.

## Files

- `pass1_prompt.md` (code folder) — the draft prompt; **not yet updated for rulings 1–8**.
- `validate_pass1.py` (code folder) — structure + quote verification; writes `*.verify.csv` beside
  each record; pilot-only text goes to `papers/journal/_text_cache_pilot/`, keeping the corpus
  cache clean.
- Three records + three `*.verify.csv` in this folder.

---

## Pass 2 (2026-12-10, late) — hand run on all three papers

Prompt: `pass2_prompt.md`; validator: `validate_pass2.py` (+ shared `quotecheck.py`). Records:

| paper | record | fragments verified |
|---|---|---|
| E&G | `pass2_SF0089_claude_2026-12-10.json` — 2 experiments, 8 sweeps, 11 claims | 63/63 |
| PyEPO | `pass2_SF0270_claude_2026-12-10.json` — 5 experiments, 18 sweeps, 16 claims | 137/137 |
| PredOpt survey | `pass2_SEED-JAIR_claude_2026-12-10.json` — 7 experiments, 14 sweeps, 19 claims | 172/172 |

The validator caught two real errors during the run (a claim quoted from the wrong page; a
quote spanning a control glyph), which is the verify-loop doing its job.

## New protocol questions from pass 2 (9-11)

9. **Multi-typed sentences.** "Significant improvement … in particular, when … misspecified"
   is a sized difference (d1) and a trend (a) in one sentence; Findings boxes mix a level
   reading with a ranking. Recorded once under the leaned type with the other reading in a
   note. Ruling needed: one record per sentence (primary type + note), or one record per type
   (breaking claim alignment on the verified quote)?
   **RULED (VG, 2026-12-12):** one record per type. A sentence making claims of several types
   is recorded once per type, with the same verified quote and each record's fields (`axis`,
   `interpreted`, `links`) filled for its type. Claims align across runs on the pair (verified
   quote, `claim_type`), so each type is voted on separately. No change to
   `classify_claims.py` or the validator's field checks; claim-level counts are of records, and
   sentence counts are of distinct quotes. **Review after the full run:** count the split
   sentences; if excessive, revisit.
10. **A known-benchmarks override table for `y_given_x`.** PyEPO's paper never states the
   Warcraft costs are fixed, so the presumption rule records `stochastic` — known false; the
   JAIR survey states it outright and gets `deterministic`. Same physical benchmark, opposite
   Gate B outcomes. Proposed: the model records provenance and the named dataset; a small
   known-benchmarks table in the classification code (like §5's generator list) overrides
   `y_given_x` for named external benchmarks, as an `adjudication`.
   **RULED (VG, 2026-12-12):** accepted, with explicit guards against overriding a benchmark
   the paper has modified (e.g. noise added to Warcraft without saying so plainly).
   - *The table.* `known_benchmarks.csv` in the classification code: canonical benchmark,
     `y_given_x` value, source of the value (a page-cited quote, e.g. JAIR's "Each of the d2
     pixels has a fixed underlying cost"). Built **after** the run: list the distinct real and
     semi-synthetic `dataset_name`s extracted, map each by hand to a canonical benchmark or to
     "no override". No fuzzy name matching in code. Synthetic data never uses the table.
   - *Guard 1 — override presumptions only.* The table replaces `y_given_x` only when the
     extracted value rests on the presumption rule (`evidence_type = adjudication`, the
     presumption string). A value the paper supports with a quote or equation is never
     replaced.
   - *Guard 2 — conflicts go to review.* A quoted value that disagrees with the table is not
     resolved by the classifier: the experiment goes to the human-review queue as "possible
     modified benchmark", and its inclusion is unknown until reviewed.
   - *Guard 3 — per-benchmark consistency report.* For each canonical benchmark, every
     experiment's extracted value, evidence type and quote, plus whether an override was
     applied. A benchmark whose quoted values disagree across papers is flagged. Every
     override is listed; none is silent. The extracted value is kept beside the override.
   - *Guard 4 — prompt and validator.* Pass-2 prompt gains one line: if the paper changes a
     named benchmark's targets (adds noise, regenerates costs), quote that passage as the
     `y_given_x` evidence, wherever it appears, rather than using the presumption.
     `validate_pass2.py` checks that `adjudication` evidence on `y_given_x` begins with the exact
     presumption string (explanation may follow), so a presumption is always machine-distinguishable.
   - Cross-run disagreement on `y_given_x` goes to review under the voting design anyway.
   - Expected review volume: small (only guard 2 queues items); measure it after the run.
11. **Type (f) on mean-of-ratios metrics — materially moves claim counts.** The JAIR survey's
   Eq. (50) is a mean of per-instance ratios, and §2 as written makes *every* within-problem
   ranking sentence there a type (f) claim — dozens per survey-style paper; the pass-2 record
   typed only sized sentences (d1/a/c) and left plain rankings out, under-counting (f).
   Observation: §3's draft table already derives the (f) flag from the metric's `aggregation`,
   so (f) need not be an extracted type at all — the rule could become "when the linked
   metric's aggregation is mean of ratios, ranking sentences are recorded (and flagged in
   code)". Ruling needed on which way, and on how many ranking sentences to record.
   **RULED (VG, 2026-12-12): type (f) is dropped from the extracted claim-type list.** The
   model never types ranking sentences; §2's list becomes (a)-(e). Rationale: the rules file
   (`notes/claim_exposure_rules.md` §3) already applies the aggregation contamination mode
   uniformly - every claim of every type linked to a mean-of-ratios metric is flagged in code
   from the voted `aggregation` field (F7) - so (f) uniquely captured only plain "A beats B"
   sentences that are no other type, and the pilot showed the model cannot record those
   consistently (the recording decision depends on a mid-read aggregation judgment).
   - Aggregation contamination stays exactly as `classify_claims.py` computes it: in code,
     uniformly, for every claim. No logic change.
   - One derived paper-level count covers the residual, beside the headline: share of included
     papers with at least one included experiment on a mean-of-ratios metric. Computed from
     fields already extracted and voted; no new prompt text, no validator change.
   - Residual accepted: a paper whose only conclusions are plain rankings (no trend, level or
     sized-gap sentence anywhere) does not enter the claim headline; it is reported through
     the derived count instead, which is what is mechanically verifiable ("compares methods on
     a mean-of-ratios metric").
   - Port consequences: protocol §2 drops row (f) (the "not claims" note subsumes rankings);
     §8 gains the derived count; `pass2_prompt.md` and `validate_pass2.py` drop f from the
     claim-type vocabulary; `classify_claims.py` keeps its (f)/lookup machinery for the
     e-companion table but the per-claim path no longer receives type f.

## Pass-2 mechanical findings

- **Control glyphs in math-adjacent prose.** pdftotext renders some '=', '≤', 'ε' as control
  bytes; several natural quotes had to stop short of them, with a note. The prompt warns
  about this implicitly ("a quote that is not on its page is worse than no quote"); the model
  run will hit it often, and trimmed-with-note is the right behaviour to teach.
- **Claims spanning page breaks** (JAIR p. 51→52: "very high (higher than | 80%)"). The
  one-page rule forces truncation; the prompt should bless a truncated quote plus a
  continuation note, and the verifier could optionally check a two-page window.
- **Shared metric definitions** (one §4.7/Eq. (50) definition serving 3-5 experiments) make
  pass-2 metric blocks near-duplicates; harmless, but the voting can exploit it (identical
  evidence should vote identically).
