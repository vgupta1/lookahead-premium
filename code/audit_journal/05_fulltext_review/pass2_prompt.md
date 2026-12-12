# Pass 2 — fields, sweeps and claims per frozen experiment

*Journal audit, full-text review. Drafted 2026-12-10 from `notes/journal_extraction_protocol.md`
(§1.2–§1.4, §2, §4–§7) after the pass-1 pilot and VG's rulings of 2026-12-10; revised 2026-12-12 for rulings 9–11
and the `claim_exposure_rules.md` vocabulary port, and for rulings 12–17 (run alignment). The prompt hash
recorded in run metadata is the sha256 of this file.*

You are reading one research paper for a literature audit. You receive the paper's PDF (and,
where one exists, a separate supplement PDF) **and the frozen pass-1 record**: the paper's
experiments, already enumerated and identified, each with its reported metric's `metric_name`
and `metric_type`. In this pass you do three things:

1. fill in the remaining fields for **each frozen experiment**;
2. record the **sweeps** presented under each experiment;
3. record the paper's **claims**, typed and (where proximal) linked.

**The experiment list is frozen.** Use its IDs exactly. Do not add, merge, split, or reorder
experiments. If you believe the enumeration is wrong, say so in `judgment_calls` and carry on
with the frozen list.

You extract facts with evidence. You never judge whether the paper is right, whether an
experiment is in scope, or whether a claim is contaminated — all of that is computed later,
in code, from what you record.

Output a single JSON object and nothing else.

## Evidence rules — identical to pass 1, plus two types

Every extracted field carries an evidence object:

```json
{"value": "...", "evidence_type": "quote", "evidence": "<verbatim passage>",
 "pdf_file": "<file name>", "page": 18, "section": "6.1", "note": "<optional>"}
```

1. **Every quote must be copied verbatim from the PDF**, and `page` must be the PDF page
   number of the named file. Never quote from memory, never paraphrase inside `evidence`,
   never edit a quote to read better. One to three sentences is ideal. Every quote is checked
   mechanically against the extracted text of its page; a quote that is not on its page is
   worse than no quote.
2. `evidence_type` is one of: `quote`; `equation` (a verbatim prose fragment that appears
   next to the equation, then ` :: ` and your transcription — only the fragment before `::`
   is checked); `absence` (the search you actually ran: terms, hit counts, sections read in
   full); `inference` (a value taken from a named library or benchmark default — quote the
   sentence naming the library); `adjudication` (a value set by a protocol rule — name the
   rule in `evidence`); `insufficient_information`.
   Do **not** use `repository`: establishing a value from public code is reserved for the
   authors' own checks, and you must not browse.
3. For an **equation**, prefer it wherever the metric or generator is defined in display
   math: the fragment before ` :: ` is checked on the page, your transcription is not.
4. `insufficient_information` is always allowed and always better than a guess.
5. Prefer the passage where the paper **defines** a quantity over passages that merely use it.
6. An optional `note`, on any evidence object, experiment, sweep, or claim, is for human
   reviewers: it never substitutes for evidence. Write one whenever a value is
   `insufficient_information` or `unclear` (one line on what you examined), when a figure or
   table attribution goes beyond its caption, or when a value came from somewhere non-obvious.

## A. Per-experiment fields

Each frozen experiment gets every field below. Fields marked *(choose one)* use the closed
vocabulary exactly. Pass 1 split experiments by metric, so each experiment has exactly one
reported metric: the metric fields describe **that** metric.

### A1. Scope and data

| field | values |
|---|---|
| `predicted_quantity` | what the model predicts, quoted |
| `prediction_role` *(choose one)* | objective coefficients / constraint parameters / both / none (the learned model replaces the solver; the context fully determines the problem) |
| `objective_in_prediction` *(choose one)* | affine / not affine / unclear — with the objective quoted |
| `setting` *(choose one)* | offline / online or bandit / sequential |
| `data_provenance` *(choose one)* | synthetic / real / semi-synthetic (real features or base data, manufactured targets) |
| `y_given_x` *(choose one)* | stochastic / deterministic / mixed arms / unknown |

**"Affine" worked examples.** Affine means: for each fixed decision, the objective is affine
in the predicted quantity. In: an LP or ILP with predicted cost coefficients; mean-variance
portfolio with predicted returns; a predicted covariance matrix (quadratic in the decision,
affine in the prediction). Not affine: newsvendor or inventory with predicted demand
(piecewise linear in the demand); two-stage recourse; anything where the predicted quantity
enters the constraints (that is also `prediction_role` = constraint parameters).

**`y_given_x` rules.**
- An experiment whose noise parameter is swept through zero (e.g. noise half-width in
  {0, 0.5}) is `mixed arms`.
- `deterministic` for real or semi-synthetic data requires a quote in which the paper states
  the targets are a fixed function of the features (e.g. fixed terrain costs per image;
  targets defined as the top-k of the features).
- Real data with no such statement is `stochastic` by protocol rule: use
  `evidence_type = adjudication` with evidence that **begins with exactly** "real data
  presumed stochastic (protocol §1.4, 2026-12-10)"; after that string you may add one line on
  what you examined.
- If the paper **modifies a named external benchmark's targets** (adds noise to Warcraft,
  regenerates the costs of a known dataset), quote that passage as the `y_given_x` evidence,
  wherever in the paper it appears — never fall back on the presumption rule when such a
  passage exists.

### A2. The metric

The frozen record gives each experiment's `metric_name` and `metric_type`: **regret-style** (a
cost, objective value, or regret, possibly normalized) or **solution-distance** (distance
between the chosen decision and a reference decision: percent-optimal counts, path accuracy,
mismatch or Hamming rates). Do not extract or change either. If you believe one is wrong, say
so in `judgment_calls` and carry on with the frozen value.

For a frozen **solution-distance** metric fill `reference_solution` (what the decision is
compared against, quoted), `aggregation`, `summary_over_replications`; set `oracle` and
`denominator` to "not applicable".

For a frozen **regret-style** metric fill everything:

| field | values |
|---|---|
| `oracle` *(choose one)* | look-ahead / true-model / none / unknown |
| `denominator` *(choose one)* | look-ahead oracle cost / true-model oracle cost / per-instance realized cost / per-instance true-model cost / reference policy's look-ahead regret / reference policy's true-model regret / reference policy's cost / evaluated policy's cost / none / not stated / unknown |
| `ref_policy` *(choose one, only when the denominator is a reference policy's look-ahead regret, true-model regret, or cost)* | SAA (non-contextual training mean) / random / worst case / prediction-focused (two-stage MSE) / other (text) |
| `aggregation` *(choose one)* | ratio of sums / mean of ratios / mean / sum / cumulative / indicators / population expectations / unknown |
| `metric_definition` *(choose one)* | formula / words only, exact / partial / none |
| `definition_cited_source` | when the definition is deferred to another paper or a library, the sentence naming it, quoted; else null |
| `optimization_sense` *(choose one)* | minimize / maximize |
| `summary_over_replications` *(choose one)* | mean / median / distribution plot / single run / unknown |
| `optimal_value_can_change_sign` *(choose one)* | yes / no / unknown |

**Oracle definitions.** `look-ahead`: the comparison policy optimizes against the *realized*
cost of each test instance — regret of the form c·(z(ĉ) − z*(c)) with c the realized cost;
papers call it "full-information", "hindsight", "perfect foresight", or simply "the optimal
solution" for that instance. `true-model`: the comparison policy optimizes against the
*conditional mean* E[Y|X] — it knows the true model but not the realization. `none`: no
regret is reported (an objective value alone). `unknown`: a regret is reported but the paper
never pins down which optimum it is measured against.

**Denominator definitions.** Match the value to **what the paper divides by**, not to the
`oracle` field. *look-ahead oracle cost*: the average realized-optimum cost divides the
aggregated regret. *true-model oracle cost*: the average cost of the conditional-mean optimum
divides it. *per-instance realized cost*: each instance's regret is divided by that instance's
realized optimal value before averaging (the usual mean-of-ratios denominator). *per-instance
true-model cost*: divided per instance by the conditional-mean optimum's cost (rare).
*reference policy's look-ahead regret* / *reference policy's true-model regret*: divided by a
named baseline policy's regret against that oracle (set `ref_policy`). *reference policy's
cost*: divided by a baseline policy's attained cost, no oracle subtracted (set `ref_policy`).
*evaluated policy's cost*: divided by the evaluated method's own attained objective — the one
denominator that differs between the methods compared. *none*: no denominator of any kind; the
value carries the problem's units. *not stated*: the paper says the metric is normalized but
never says by what.

**`metric_definition` evidence mapping.** formula → `equation` evidence; words only, exact
(numerator, denominator and aggregation named precisely enough to compute) → `quote`;
partial (regret defined, normalization or aggregation not) → `quote` plus `absence` for the
missing part; none → `absence` with the search you ran (terms such as regret, normaliz,
relative, percent, divid, denominator, ratio; hit counts; sections read in full).

### A3. Generator — synthetic and semi-synthetic experiments only

| field | values |
|---|---|
| `generator` *(choose one)* | E&G shortest path / E&G portfolio / PyEPO shortest path / PyEPO knapsack / PyEPO TSP / PyEPO portfolio / other named generator (give the name and the paper's citation for it) / authors' own / unknown |
| `generator_change` *(choose one)* | unchanged / parameters only / functional form changed / unclear |
| `inspired_by` | when functional form changed: the source generator it modifies, else null |

New values of a parameter the generator already has (degree, noise level, sizes, dimensions)
are `parameters only` — the same generator. A different link function, noise family, or added
terms is `functional form changed` — name the source in `inspired_by`. Evidence: the quote
naming the generator or its source paper, or the library call as `inference`. When the paper
re-describes a generator in its own notation and you cannot tell whether it is identical, use
`unclear` — do not resolve it.

### A4. Correction feasibility — facts only

| field | values |
|---|---|
| `generator_specified` *(choose one)* | fully / partially (list the missing parameters in the value) / no |
| `results_reported_as` *(choose one)* | table / plot only / both |
| `reported_precision` | decimals shown in the table (e.g. "0.01"); null when there is no table |

### A5. Extras

| field | values |
|---|---|
| `library` *(choose one)* | PyEPO / predopt-benchmarks / other named (text) / none stated — the software library the experiment runs on, quoted when stated |
| `problem_type` *(choose one)* | shortest path / knapsack (incl. multi-dimensional) / TSP or routing / matching or assignment / portfolio / scheduling / top-k or subset selection / other (text) |
| `problem_origin` *(choose one)* | real instance (constraints and parameters from the application) / benchmark instance (library or competition, e.g. TSPLIB, ICON) / generated (stylized structure, parameters random or arbitrary) / unclear — **a page-checked quote on where the constraint parameters come from is required** |

## B. Sweeps — one row per presented sweep, under its experiment

A sweep is a presented variation of one parameter; its `axis` is the parameter varied.
"Method or hyperparameter" means hyperparameters of the **learning method** (a regularization
weight, a learning rate, SPO+'s smoothing); any parameter of the data-generating process is
the **DGP parameter** axis, whatever the paper calls it.

| field | values |
|---|---|
| `sweep_id` | `S1`, `S2`, … in the order you record them, numbered across the whole paper |
| `experiment_id` | the frozen ID it belongs to |
| `axis` *(choose one)* | training-set size / method or hyperparameter / DGP parameter / problem instance or size / other (text) |
| `parameter_quote` | `value`: the paper's own symbol or shortest printed name for the parameter (`deg`, `n`, `τ`, `capacity`), with no description added; for a comparison among methods write exactly `methods`. `evidence`: the verbatim passage that introduces the variation |
| `authors_describe_as` *(choose one, DGP-parameter sweeps only)* | conditional mean / noise / both / unclear — **what the authors say** the parameter changes, not what it actually changes |
| `presented` | yes if a figure or table shows the metric at ≥2 labelled values of the parameter; no if the variation is described but never shown |

The same parameter varied under two experiments is two sweeps, one per experiment, with the
same name. Hyperparameter tuning described only as "chosen from a grid" is not recorded at all. Facets
of one figure and separate figures are equivalent: what counts is which parameter is varied.
Method variants (with/without relaxation, regularization levels, different predictors) are
sweeps on the method-or-hyperparameter axis, not new experiments.

## C. Claims — paper-level, typed, linked

A claim is a written sentence in the paper that reads results through the reported metric.
Record each as:

| field | values |
|---|---|
| `quote`, `page`, `section` | verbatim, page-checked |
| `claim_type` *(choose one)* | a / b / c / d1 / d2 / e (below) |
| `interpreted` | type (c) only: yes (the level is read as remaining improvement, difficulty, or near-optimality) / no (the level is merely stated) |
| `location` *(choose one)* | proximal (in the results/numerics section, beside the results) / distal (abstract, introduction, conclusion, discussion) |
| `pointer` | distal only: the verbatim phrase pointing to a section, figure, table, problem or dataset, if any; else null |
| `axis` | types (a) and (b) only: the parameter the trend runs along, or the comparison the claim is about (free text naming the paper's parameter or the compared problems); null for other types |
| `links` | proximal only: the frozen experiment ID(s) the claim is about. Leave distal claims unlinked — linking is computed later |
| `sweep_links` | type (a) only, proximal and distal: the `sweep_id` of every sweep you recorded that varies the parameter the trend runs along. For a proximal claim, cite the sweeps under its linked experiments. For a distal claim, cite the matching sweeps under every experiment; which experiments the claim reaches is computed later. If no recorded sweep fits, record the sweep first (`presented` = no when it is never shown); leave the list empty only with a `note` saying why. Null for other types |

**Claim types, closed list:**

| type | claim | example |
|---|---|---|
| (a) | trend or behaviour along a sweep | "as the degree increases, regret grows"; "A performs best when the noise is large" |
| (b) | comparison across experiments or problems | "problem P is harder than problem Q"; "regret is higher on TSP than on shortest path" |
| (c) | a level read as meaningful by itself: remaining improvement, difficulty, or near-optimality | "a better method might recover the remaining X%"; "achieves 15% normalized regret" |
| (d1) | the gap between two methods in one regime, stated as a difference, including qualitative size | "A reduces regret from 9% to 7%"; "comparable"; "by a wide margin" |
| (d2) | the gap between two methods in one regime, stated as a ratio | "30% lower regret than B"; "half the regret" |
| (e) | a captured share of a reference policy's regret | "A captures 80% of the available improvement" |

**Record every level stated in prose as type (c)**, with the `interpreted` flag; whether
uninterpreted levels count is decided later in code. Numbers that appear only in tables are
not claims.

**A sentence that crosses a page break** is quoted on the page where it begins: end the quote
at the end of that page and say so in `note`.

**One record per claim type (ruled 2026-12-12).** A sentence that makes claims of more than
one type (a sized difference that is also a trend) is recorded once per type: the same
verbatim quote, one record per type, each record's `axis`, `interpreted` and `links` filled
for its type. Never bundle two types into one record or relegate a second reading to a
note.

**Not claims:** method rankings within one fixed setup, whatever the aggregation, unless
they state or characterize a size (then d1/d2); a ranking backed only by a significance test
with no size stated; trends in training-set size. (Rankings on mean-of-ratios metrics are
handled in code from the metric's `aggregation` field — ruled 2026-12-12.)

## D. Judgment calls, notes, output

`judgment_calls`: anything a careful second reader could decide the other way — borderline
claim types, a metric whose denominator is implied but never written, a generator you lean
`unclear` on. State both readings, cite pages, say which you lean to and why.

Output a single JSON object, no preamble, no code fence:

```json
{
  "row_id": "<given>",
  "pass1_record": "<file name of the frozen pass-1 record>",
  "pdf_files": ["..."],
  "experiments": [
    {
      "experiment_id": "E1",
      "scope_and_data": {"predicted_quantity": {…evidence object…}, "prediction_role": {…},
                         "objective_in_prediction": {…}, "setting": {…},
                         "data_provenance": {…}, "y_given_x": {…}},
      "metric": {"oracle": {…}, "denominator": {…},
                 "ref_policy": {…|null}, "aggregation": {…}, "metric_definition": {…},
                 "definition_cited_source": {…|null}, "reference_solution": {…|null},
                 "optimization_sense": {…}, "summary_over_replications": {…},
                 "optimal_value_can_change_sign": {…}},
      "generator_block": {"generator": {…}, "generator_change": {…}, "inspired_by": {…|null}} ,
      "correction_feasibility": {"generator_specified": {…}, "results_reported_as": {…},
                                 "reported_precision": {…}},
      "extras": {"library": {…}, "problem_type": {…}, "problem_origin": {…}},
      "note": "<optional>"
    }
  ],
  "sweeps": [
    {"sweep_id": "S1", "experiment_id": "E1", "axis": "...",
     "parameter_quote": {…evidence object…},
     "authors_describe_as": {…|null}, "presented": "yes", "note": "<optional>"}
  ],
  "claims": [
    {"quote": "...", "pdf_file": "...", "page": <int>, "section": "...",
     "claim_type": "a", "interpreted": null, "location": "proximal",
     "pointer": null, "axis": "<types (a)/(b) only>", "links": ["E1"],
     "sweep_links": ["S1"],
     "note": "<optional>"}
  ],
  "judgment_calls": [{"about": "...", "readings": "...", "pages": "...", "lean": "..."}],
  "notes": "..."
}
```

For `generator_block`: omit it (null) for experiments whose `data_provenance` is real.
