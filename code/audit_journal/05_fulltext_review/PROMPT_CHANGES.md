# Prompt changes pending for the full run

*Started 2026-12-14; status 2026-12-15: P1–P14 and P16–P20 ruled; P15
rejected.* Changes to `pass1_prompt.md` and `pass2_prompt.md` that the model pilot
(`data/audit_journal/05_fulltext_review/runs/pilot/`) showed are needed. **None is applied yet.**
They are applied together, once, after VG's adjudication of the pilot, because a changed prompt
is a new run: the prompt hash changes and all 316 papers, the 15 pilot papers included, are
read under the new prompt. Tuning on the pilot papers is allowed (they are development papers);
the sealed test papers are not consulted. They are finalized after the classification step has
shown which unknowns widen the headline's bracket (handoff, 2026-12-14).

Status: **ruled** (VG decided), **proposed** (Claude's proposal, VG has not ruled), **applied**.
Each entry names the evidence from the pilot and every file that must change with the prompt.

| # | Change | Status |
|---|---|---|
| P1 | `aggregation`: define every value; five-value vocabulary; `unknown` only for a ratio whose order is unstated | ruled 2026-12-14 (the addition too) |
| P2 | `prediction_role`: add a value for predictions that are neither objective coefficients nor constraint parameters | ruled 2026-12-14 |
| P3 | Sweep `axis`: four placement rules, so `other` becomes rare | ruled 2026-12-14 |
| P4 | `problem_origin`: separate "generated" from "benchmark instance" | ruled 2026-12-14 (as proposed) |
| P5 | Solution-distance metrics: say which unused metric fields are empty | ruled 2026-12-14 (amended) |
| P6 | Claim types: boundary rules for (c) against (d1)/(d2), (a) against (d1), (a) against (b) | ruled 2026-12-14 |
| P7 | `results_reported_as`: add "prose only" | ruled 2026-12-14 (as proposed) |
| P8 | Write the bare vocabulary label, without the gloss | ruled 2026-12-14 (as proposed) |
| P9 | `denominator`: a denominator with an added constant or an absolute value is recorded as the underlying quantity | ruled 2026-12-14 |
| P10 | Figure and table labels without panel letters | ruled 2026-12-14 (the alignment code already ignores panels) |
| P11 | Feasibility and violation rates are not decision-quality metrics, so they make no experiment | ruled 2026-12-14 |
| P12 | `data_provenance` records who made the data; a fixed external dataset is "real" | ruled 2026-12-14 |
| P13 | `generator`: use the listed value when the paper cites a listed generator | ruled 2026-12-14 |
| P14 | Sweeps: one `methods` sweep per experiment | ruled 2026-12-14 (VG: fine if it changes little) |
| P15 | Judgment calls and notes: only those that could change a recorded value | **rejected by VG 2026-12-14**: not worth losing the information |
| P16 | Scope fields recast around the uncertain quantity: renamed fields, affinity in the uncertain quantity, new `decision_set` and `model_output` | ruled 2026-12-15 (replaces the first proposal) |
| P17 | `uncertain_quantity_role` decided from how decisions are scored, not from the model's architecture | ruled 2026-12-15 (rewritten) |
| P18 | `generator`: six setups added; new `data_source` field naming shared data sources | ruled 2026-12-14 (VG) |
| P19 | New pass-2 field `decision_affects_outcomes`: does the decision change the distribution of the outcome (pricing, assortment)? Reported, not a gate | ruled 2026-12-15 (VG) |
| P20 | New pass-2 field `metric_matches_objective`; a metric that evaluates something other than the problem's objective excludes the experiment | ruled 2026-12-15 (VG) |

## P1. `aggregation` — ruled by VG, 2026-12-14

**Evidence.** The prompt lists the aggregation values and defines none of them. Runs split on
9 of 63 slots (Opus 5.5) and 12 of 67 (Fable 5.2): mean against sum, and mean against unknown.
The models' voted values differ on 14 of 56 matched experiments, the most of any headline field.

**VG's points.** (1) "Ratio of sums" as glossed presumes the denominator is the total oracle
cost; any normalization applied to aggregated quantities belongs there, a ratio of two regrets
included. (2) Mean against sum is moot: they differ by the constant n. (3) "Population
expectations" feeds no analysis and is not an aggregation: any metric can be evaluated on a
test set or at the population level. Fold it into the other definitions and say the
distinction is moot.

**New vocabulary (VG, 2026-12-14; five values).** The field records the order of operations:
whether a ratio is taken, and whether instances are aggregated before or after it.

| Value | Definition |
|---|---|
| ratio of sums | The numerator and the denominator are each aggregated over instances (summed, averaged, or taken in expectation) before dividing. The denominator can be anything: for example the oracle's cost, a reference policy's regret or cost, or the evaluated policy's cost. A constant added to the denominator, or an absolute value around it, does not change this value. |
| mean of ratios | A ratio is formed for each instance and the ratios are then averaged. Again whatever the denominator, and whether or not it carries an added constant or an absolute value. |
| mean or sum | No ratio: the size of the quantity is averaged or totalled, over instances or over time, or taken in expectation. Whether it is divided by the number of instances does not matter. |
| indicators | The share (or count) of instances on which a yes/no event occurs, such as "regret below 1%" or "beats the baseline". A share is arithmetically an average of 0/1 values, but record it here and never as `mean or sum`: it measures how often, not how much. |
| unknown | The paper reports a metric and never says how instances are combined. |

Whether an average is over a test set or a population expectation is not recorded.
Dropped or merged: `population expectations` (with a ratio it is `ratio of sums`, without one
`mean or sum`); `mean` and `sum` (merged); `cumulative` (folded into `mean or sum` by Claude,
VG deferring: the online setting is already recorded in `setting`, and the classifier treats a
cumulative total like any other total).

**Why `indicators` stays separate.** An indicator metric averages a yes/no event, not a
magnitude. The premium does not pass through a threshold event additively, so the rules file
routes such metrics to review (J4, ruled 2026-12-11).

**Files.** `pass2_prompt.md` (vocabulary and definitions); `validate_pass2.py` (`VOCAB`, and
`canonical_value` maps the old values `mean`, `sum`, `cumulative`, `population expectations` so
saved runs still compare); `classify_claims.py` (`AGGREGATIONS`) and `test_classify_claims.py`
(**applied 2026-12-14, session A**: five values plus `translate_aggregation` for the old ones);
`notes/journal_extraction_protocol.md` §4; the three hand pass-2 records in `pilot/`.

## P2. `prediction_role` — ruled by VG, 2026-12-14

**Evidence.** SW0017 (restless bandits) predicts each arm's transition probabilities. Neither
label fits. One run in each model dissents on all six experiments, and the two models settle on
opposite values (Opus: constraint parameters; Fable: objective coefficients). The paper is
excluded either way (`objective_in_prediction` is "not affine", unanimous in both), but
sequential and reinforcement-learning papers will recur.

**Change.** Add the value `other (text)`: the prediction is neither a coefficient of the
objective nor a parameter of the constraints, for example the transition dynamics of a
sequential problem. Inclusion treats it as out of scope, like `constraint parameters` and `both`.

**Files.** `pass2_prompt.md`; `validate_pass2.py` (`VOCAB`: prefix `other`);
`notes/journal_extraction_protocol.md` §1.4; the inclusion rule when the classification step
is written.

## P3. Sweep `axis` — ruled by VG, 2026-12-14

**Evidence.** Opus splits on 14 of 165 sweeps, all between "method or hyperparameter" and
"other": training epochs, and an input variant ("40% of edges observed" against the full graph,
SF0292).

**Change (as first proposed).** State that training epochs and other settings of the training procedure are
"method or hyperparameter". Give a rule for variants of what the learner observes: propose
"other (text)", decided on review as now, since it is neither the learning method nor a
parameter of the data-generating process as the protocol defines it.

**Ruling (VG, 2026-12-14, session A).** The pilot's `other` sweeps (23 on Opus, 26 on Fable) fall
into four kinds; the prompt's axis definition gains one rule for each:
1. Settings of the training or inference procedure — epochs, iterations, the base model, a
   method's tuning level such as a conformal α, the number of rollouts — are **method or
   hyperparameter**.
2. The number of rounds or the horizon of an online problem is **training-set size**.
3. What the learner observes (which features; a partial or the full input, as in SF0292) is a
   **DGP parameter**: it changes the joint law of (X, Y) the learner faces, and so the premium.
4. A slice of the data (a product category, SF0100; a site, SW0260; a time period, SW0225) is a
   **DGP parameter**: the optimization problem is unchanged and the population the data come from
   changes. (Claude first proposed "problem instance or size"; VG asked, and the instances showed
   no change to the optimization problem.)

Also state in the prompt (VG): **"problem instance or size" covers every sweep that changes the
optimization problem** — its size, its constraint set, or the instance — whether or not the DGP
changes with it. A change of problem size usually changes the DGP too, because Y must have the
dimension of the new problem; such a sweep is still recorded as "problem instance or size", and so
is one that changes only the constraint set. `premium_can_change` is yes for both axes, so the
choice affects only the sweep-level table by axis and whether `authors_describe_as` is asked.

## P4. `problem_origin` — ruled by VG, 2026-12-14: accepted as proposed

**Evidence.** Fable splits on 20 of 67 slots, mostly "generated" against "benchmark instance",
where the data come from a benchmark's generator; the models' voted values differ on 20 of 56.
The field feeds only the descriptive cross-tab.

**Change.** Define by the constraints: "benchmark instance" when the feasible region is a named
instance from a library or competition; "generated" when the paper or a generator draws the
constraint parameters, even when the generator belongs to a benchmark library.

## P5. Solution-distance metrics — ruled by VG, 2026-12-14 (amended)

**Evidence.** `optimization_sense`, `optimal_value_can_change_sign` and `metric_definition`
split mostly between a value and empty on solution-distance metrics, where the prompt says
only three fields are needed.

**Change (as first proposed).** Say outright: for a solution-distance metric set these three fields to null.

**Ruling (VG, 2026-12-14, session A, Claude's amended proposal).** For a solution-distance metric,
`optimization_sense` and `optimal_value_can_change_sign` are null (neither means anything for a
distance between decisions); `metric_definition` is **filled**, as for any metric, so that the
§8 finding on how well papers define their metrics covers every metric. Pilot instability on
these fields is mostly on solution-distance experiments (Opus: 10 of 13 `optimization_sense`
splits, 9 of 11 `metric_definition`; Fable: 6 of 6 and 6 of 10). No classification reads them.

## P6. Claim types — ruled by VG, 2026-12-14

**Evidence.** Real type splits on 13 of 239 claims (Opus) and 14 of 246 (Fable): (a) against
(d1) on Opus, (d2) against (c) on Fable.

**Change (as first proposed).** One boundary example for each pair. Wording to draft after the adjudication, which
will show which reading is right.

**Ruling (VG, 2026-12-14, session A).** The decisive case was SW0260 (raw portfolio returns: no
oracle, no denominator): "LDR disappointingly performs as if it were oblivious to the side
information" and "LDR indeed performs as poorly as the model that disregards the side
information" — (c) on Opus (2 of 3 calls), (d1) on Fable. **VG: the read is (d1).** As (c) the
sentences are contaminated on shift and scale; as (d1) they are clean, so the ruling moves
SW0260 to clean on Opus (headline 5/5 → 4/5 there). Three rules go into the prompt, with these
examples:
1. **(c) against (d1)/(d2).** A level is read as meaningful by itself (c) only when it is judged
   without another method as the reference: as small or large, near optimal, difficult, or as
   room left for improvement. A sentence that measures one method against another method or a
   baseline is a gap — (d1) or (d2) — even when it uses words of judgment ("disappointingly",
   "fail miserably"). "LDR performs as poorly as the model that ignores the side information" is
   (d1). A comparison with the oracle ("near optimal") stays (c): the oracle is not a method.
2. **(a) against (d1).** If the sentence says how a gap or a ranking changes as a parameter varies
   ("except when deg = 1", "with larger τ"), record (a) along that sweep; if it also states the
   size of a gap, record (d1) as well (one record per type, ruling 9). A gap stated in one regime,
   or the same in every regime, is (d1) alone. Example: "when n ∈ {100, 1,000}, random forests
   almost always performs worst, except when n = 1,000 and deg ∈ {6, 8}" is (a).
3. **(a) against (b).** Ruling 9 restated with an example: "comparable to or slightly worse than
   MAP for most problems other than the synthetic shortest path problem with high values of Deg"
   makes two claims, across problems (b) and along Deg (a), and gets one record for each.

## P7. `results_reported_as` — ruled by VG, 2026-12-14: accepted as proposed

**Evidence.** Both models invented "prose only" for experiments whose results appear in no
table or plot. The validator accepts it since 2026-12-14.

**Change.** Add "prose only" to the prompt's list.

## P8. Bare labels — ruled by VG, 2026-12-14: accepted as proposed

**Evidence.** Runs copy a label with the gloss the prompt prints after it (`problem_origin`:
227 times on Fable). `canonical_value` now compares these correctly, so this is tidiness.

**Change.** One sentence: "For a closed-vocabulary field write the label alone, without the
explanation that follows it in the tables."

## P9. `denominator` with an added constant or an absolute value — ruled by VG, 2026-12-14

**Evidence.** Raised by VG on 2026-12-14 for `aggregation`: denominators such as 1 + cost or
|cost| occur (the absolute value perhaps often). The `denominator` vocabulary has the same gap.

**Change (VG, 2026-12-14).** Record the underlying quantity ("look-ahead oracle cost" for
|z*(c)| or 1 + z*(c)) and state the transformation in `note`. An absolute value does **not**
switch off the sign side flag: the flag is about denominators that come close to zero, and an
absolute value does not prevent that. No new field.

## P1, addition (Claude, 2026-12-14): when `unknown` applies

**Evidence.** The models' voted `aggregation` differs on 14 of 56 matched experiments; 11 of the
14 are "unknown" (Opus) against "mean" (Fable) on metrics with no denominator.

**Change.** Add to the definitions: "If the metric has no denominator, the value is `mean or
sum` (or `indicators`). Use `unknown` only when the metric is a ratio and the paper does not say
whether instances are aggregated before or after dividing."

## P10. Figure and table labels — ruled by VG, 2026-12-14

**Evidence.** One model writes "Figure 3" where the other writes "Figure 3b"; the matcher then
found no shared label. Within Fable's own runs this left 5 of SW0017's experiments unfrozen.
Fixed in `align_runs.label_key` on 2026-12-14 (panel letters are ignored); the prompt line makes
the records uniform as well.

**Change.** "Give a figure's or table's label without panel letters: `Figure 3`, not `Figure 3b`."

## P11. Which metrics make an experiment — ruled by VG, 2026-12-14

**Evidence.** SW0072 (driving) reports trajectory error together with an overlap rate and an
offroad rate. Fable lists each rate as its own experiment (6 experiments, the rates typed
regret-style); Opus folds them into the trajectory-error experiments (2) and flags the choice.
The protocol counts a decision's "cost, regret, or distance to an optimal decision"; a
feasibility or violation rate is none of the three as written.

**RULED (VG, 2026-12-14): no.** A feasibility rate or a constraint-violation rate (collisions,
leaving the road, infeasible solutions) is not a decision-quality metric. A decision-quality
metric is the decision's cost or objective value, its regret, or its distance to an optimal
decision. Such a rate has no oracle, so the contamination analysis has nothing to say about it.
It creates no experiment and is not recorded as a sibling metric. The prompt (pass 1, "Not
experiments") and the protocol (§1.1) say so; the e-companion's description of the procedure
must say so too.

## P12. `data_provenance` for benchmark datasets — ruled by VG, 2026-12-14

**Evidence.** Warcraft is "real" in the hand records and on Fable, "semi-synthetic" on Opus
(PyEPO and the JAIR survey both); the models differ on 4 of 56 experiments. The definition
("real features or base data, manufactured targets") can be read either way for game maps
whose costs are assigned by terrain type.

**RULED (VG, 2026-12-14).** `data_provenance` records who made the data, as the paper says:
*synthetic* — the authors generate features and targets; *semi-synthetic* — the authors
manufacture targets on top of existing features; *real* — a fixed external dataset the authors
did not generate, whatever produced it. Warcraft is real. VG's operational distinction (more
data at will: synthetic; a fixed dataset with f* known: semi-synthetic; a fixed dataset with f*
unknown: real) is applied **in code** as `f_star_status` (protocol §6), which gains the case
"known because the targets are a fixed function of the features", from the paper's statement
or the known-benchmarks table. The model is not asked whether f* is known, because papers often
do not say (PyEPO never states that Warcraft's costs are fixed). Add two or three worked
examples to the prompt.

**Files.** `pass2_prompt.md`; `notes/journal_extraction_protocol.md` §1.4 and §6 (done
2026-12-14); the classification step (`f_star_status`).

## P13. `generator` — ruled by VG, 2026-12-14

**Evidence.** A paper that says it uses Elmachtoub and Grigas's generator is recorded as
"other named generator: Elmachtoub…" by one model and "E&G shortest path" by the other (2
experiments).

**Change.** "When the paper names a generator on the list, or cites its paper, use the listed
value."

## P14. Sweeps over methods — ruled by VG, 2026-12-14

**Evidence.** 30 sweeps (Opus) and 44 (Fable) were recorded by a single run and dropped, against
165 and 169 kept. They are mostly method or hyperparameter variations listed at different
granularity (`methods`, `relaxation`, `epoch`, `formulation`). The premium cannot change along
any of them, so they affect stability and cost, not the headline.

**Change.** "Record the comparison among methods as one `methods` sweep per experiment. Record a
hyperparameter as its own sweep only when a figure or table is devoted to it."

## P15. Judgment calls and notes — rejected by VG, 2026-12-14

**Evidence.** 731 judgment calls (Opus) and 1,044 (Fable) across 116 records each; judgment
calls, paper notes and field notes are 19% (Opus) and 31% (Fable) of the JSON returned. Thinking
is about half of all output tokens, so the saving is of the order of 10% of output cost.

**Change.** "Record a judgment call only when the other reading would change a value you
recorded; at most five per record. Write a note only where rule 6 requires one."

## P16. Scope fields recast around the uncertain quantity — ruled by VG, 2026-12-15

*The first proposal (below, kept for the record) was "affine in the learned model's output,
before any fixed transformation". VG rejected it on 2026-12-15: it tests the learner's
architecture, not the decision problem. The ruling follows the first proposal.*

**Evidence (session A, 2026-12-14).** SF0100 (multiproduct price optimization) decides whether the
paper is counted. Revenue is linear in the forecast sales D̃, and D̃ = Σ min{inventory, predicted
demand û}. Opus (2 of 3 calls, the outvoted call agreeing with Fable) records "not affine",
reading the prediction as û; Fable (unanimous) records "affine", reading it as D̃. Both models
note the other reading. The dissent check (`classify_run.py`, comparison §6) flags it from
inside either extraction.

**Change.** "Affine means affine in the learned model's output, before any fixed transformation
the paper applies to it (a minimum with inventory, a rounding, a projection). If the output passes
through such a transformation before it enters the objective, record `not affine`." The
newsvendor example the prompt already gives is the same case. Under this rule SF0100 is not
affine and is excluded.

**Files.** `pass2_prompt.md` (definition and a worked example); `notes/journal_extraction_protocol.md`
§1.4 (the affine examples).

**Ruling (VG, 2026-12-15, session A).**

*The test is on the decision problem.* Let the **uncertain quantity** Y be what is unknown when the
decision is made, revealed afterwards (perhaps only implicitly: the paper evaluates each decision
against it as if revealed), and determines the cost. Quantities known at decision time
(inventory, capacities, the context) are fixed and join X. We are free to choose Y: for SF0100,
Y = sales = min(demand, inventory) with X̄ = [X, inventory], and the paper's min(D̂(X), I) is one
predictor of Y. What the analysis needs is f*(X) = E[Y | X] for that Y. An experiment passes this
part of scope when the uncertain quantity does not enter the constraints and **either** the
objective is affine in a finite-dimensional uncertain quantity **or** the decision set is finite
(with finitely many decisions, Y_k = c(k, D) makes any cost linear; RegLA = RegTM + LAP holds once
f* is defined for that Y; VG excluded the newsvendor with a continuous order quantity in mind).
Exogeneity in the potential-outcomes sense is enough (P19).

*Facts in the prompt, inclusion in code.* The fields are renamed so that each name says what the
definition says (VG: "rename"):

| Was | Now | Values |
|---|---|---|
| `predicted_quantity` | `uncertain_quantity` | free text, quoted: what is unknown at decision time and determines the cost |
| *(new)* | `model_output` | free text, quoted: what the network outputs (VG: record it) |
| `prediction_role` | `uncertain_quantity_role` | objective only / constraints / both / none (the network outputs the decision itself) / other (P2) |
| `objective_in_prediction` | `objective_affine_in_uncertain` | affine / not affine / unclear |
| *(new)* | `decision_set` | finite / not finite / unclear |

Scope in code: `uncertain_quantity_role` = objective only, and (`objective_affine_in_uncertain` =
affine or `decision_set` = finite). With P19 (`decision_affects_outcomes`) and P20
(`metric_matches_objective`) the A1 table gains five fields in all.

*Prompt text (A1), as reviewed with VG.* A paragraph defining the uncertain quantity before the
table uses it; then the affinity definition with these examples. Affine: an LP or ILP with
predicted cost coefficients; a mean-variance portfolio with predicted returns and a known
covariance (the risk term involves only the decision); revenue linear in sales, with sales =
min(demand, inventory) and the inventory known; a risk or similarity matrix computed from returns
after the decision, against which each decision is evaluated (SF0286: for each fixed decision,
w^T Q w is linear in Q). Not affine: a newsvendor or inventory problem with predicted demand;
two-stage recourse. `decision_set`: finite for a path, assignment, subset, schedule, choice among
candidate prices, any bounded integer program, and for a paper that trains on a relaxation but
evaluates integer decisions; not finite when any decision variable is continuous.

*Dropped after discussion.* The old example "a predicted covariance matrix" suggested a covariance
is revealed after the decision; it is replaced by the SF0286 example. A synthetic paper evaluating
with the true covariance (a true-model regret by construction) is not written into the prompt: VG
expects it not to occur, and the `oracle` field already records it.

*Consequences.* SF0100 is in scope (affine in sales; also a finite price grid). The renamed fields
need a map from the old names in `classify_run.py`, so the pilot records still classify and
compare. A finite-decision experiment with a nonlinear cost and `oracle = true-model` is counted in
the run review: such a paper's "true model" usually plugs in E[D | X], not E[Y | X].

**Files (ruling).** `pass2_prompt.md` (A1); `validate_pass2.py` (field names, vocabularies);
`align_runs.py` (field lists); `classify_run.py` (inclusion rule, name map); hand records;
`notes/journal_extraction_protocol.md` §1.4 (field table, gate wording) and the e-companion.

## P17. `uncertain_quantity_role` from the scored cost — ruled by VG, 2026-12-15

*The first proposal (below, kept for the record) centred on "a learned layer feeding a solver
layer". VG rejected that framing on 2026-12-15: the field concerns where the uncertain quantity
enters the cost the decisions are scored by, and the model's architecture should not appear in it.
The ruling follows the first proposal.*

**Evidence (session A, 2026-12-14).** SF0289 E3 (partial graph matching): a network outputs a
matrix of matching scores, which a LinSAT layer projects onto a partial matching; the metric is
solution-distance. Opus (3 of 3) records `none` ("the learned model replaces the solver"), so the
experiment fails Gate A; Fable (5 of 5) records `objective coefficients`, `affine`, so it is
included. No headline count moves (a solution-distance-only paper is outside the count), but
end-to-end layers of this kind will recur.

**Change.** "If the learned model's output is the input to an optimization or projection layer
(LinSAT, a differentiable solver, a projection onto the feasible set), the output is the
prediction: record its role in that problem (objective coefficients when it weights the
objective). Record `none` only when no optimization problem takes the output as a parameter (the
network emits the decision directly)."

**Files.** `pass2_prompt.md`; `notes/journal_extraction_protocol.md` §1.4 (`prediction_role` gloss).


**Ruling (VG, 2026-12-15, session A).** The row's definition in A1 becomes:

> `uncertain_quantity_role`: where the uncertain quantity enters the problem whose cost the
> decisions are scored by: the objective only, the constraints, both, or `none` when the cost
> depends on nothing unknown at decision time (the problem is fully known and the model serves as
> a solver or heuristic). Decide from how decisions are scored, not from the model's
> architecture: an optimization or projection layer inside the model does not change the answer.

SF0289 E3 (partial graph matching, scored by F1 against the annotated correspondence; LinSAT and a
Hungarian step inside the model) becomes objective only on both models; its TSP experiments E1–E2
(learning to solve fully known instances) stay `none`. Nothing in the pilot's count moves (E3's
metric is solution-distance, and Gate B may apply: the annotated correspondence is close to a
fixed function of the images). Gate A ("the prediction is not a parameter of the problem") is
restated as "no uncertain quantity" in the protocol and the comparison doc.
## P18. `generator` list and named data sources — ruled

**Evidence (session B, 2026-12-14).** A scan of the 296 non-test papers with cached text
(`data/audit_journal/05_fulltext_review/generator_scan/`, README there): every paper's data
sources labeled by hand, from a digest of its data sentences and from every sentence that pairs a
data cue with a citation, with recall checks by source name, by formula fingerprint and by a
sweep for "<Name> dataset/benchmark/instances". Shared synthetic generators are few: the E&G
shortest-path family (E&G and PyEPO) is used in 23 papers, any listed generator in 24. The other
shared sources are mostly real or semi-synthetic data (counts in `generator_candidates.csv`).
The PyEPO version in the corpus (SF0270) has no portfolio generator; no non-test paper uses
PyEPO portfolio.

**Change, ruled by VG.**
1. `generator` gains three values: Hu, Kallus & Mao (2022) stochastic shortest path (3 papers);
   Bertsimas & Kallus (2020) shipment planning (2); Kallus & Mao (2023) CVaR portfolio (2). No
   premium code exists for any of the three yet.
2. Data sources shared across papers get named values, so experiments on the same data can be
   grouped. Candidates with at least two papers: Warcraft maps (15); ICON / SEM-O energy prices,
   with the knapsack and scheduling instances built on them (16); Quandl / Nasdaq S&P 500
   stocks (9); PJM grid data, including Donti et al.'s power scheduling (9); CORA bipartite
   matching, Wilder et al. and Ferber et al.'s diverse variant (6); Hong Kong port-state-control
   inspection records (6); Shah et al. (2022) LODL domains (5); Amos & Kolter (2017) sudoku (4);
   Kallus & Mao (2023) Uber Movement travel times (2); Paulus et al. (2021) knapsack data (2);
   Fama-French factors (2); MNIST (11); CIFAR (5); MovieLens (4); BeerAdvocate (4); SPair-71k /
   Pascal VOC keypoints (4); UCI repository (4).

**Further rulings (VG, 2026-12-14, later the same day).**
3. *Mechanism:* a new pass-2 field `data_source` with the closed list in item 2, filled by the rule
   of P13 (use the listed value when the paper names or cites the source). `dataset_name` keeps
   the paper's own quoted name. The list keeps a slot for anything else: **"other named data
   source" (name and citation)**, plus "authors' own" and "unknown". (`generator` already has
   "other named generator"; it stays.)
4. *Three more generators promoted:* Donti et al. (2017) inventory (3 papers); Bertsimas & Van
   Parys (2022) newsvendor with temperature and weekday features (2); Demirović et al. artificial
   knapsack (2). No premium code for any of them yet.
5. *PyEPO portfolio stays on the list,* although no non-test paper uses it.

**Resulting `generator` list:** E&G shortest path; E&G portfolio; PyEPO shortest path; PyEPO
knapsack; PyEPO TSP; PyEPO portfolio; Hu, Kallus & Mao (2022) shortest path; Bertsimas & Kallus
(2020) shipment planning; Kallus & Mao (2023) CVaR portfolio; Donti et al. (2017) inventory;
Bertsimas & Van Parys (2022) newsvendor; Demirović et al. artificial knapsack; other named
generator (name and citation); authors' own; unknown.

**Resulting `data_source` list:** the seventeen sources in item 2; other named data source (name
and citation); authors' own; unknown.

**Files.** `pass2_prompt.md` (the `generator` row, a `data_source` row); `validate_pass2.py`
(both vocabularies); `notes/journal_extraction_protocol.md` §5 (list, facts for the new
generators) and §1 (field table); `classify_run.py` if the experiment-level shares are to be
reported by data source.


## P19. `decision_affects_outcomes` — ruled by VG, 2026-12-15

**Issue (raised by VG, discussing P16).** The analysis needs (X, Y) exogenous: their distribution
must not depend on the decision. No gate checks this. "Offline" removes sequential settings, where
a decision changes future states, but a one-shot pricing or assortment problem passes every gate
although the price changes demand (SF0100 is such a case).

**Ruling.** Exogenous in the potential-outcomes sense is enough: with Y the vector of outcomes at
every candidate decision (sales at every candidate price), the decision only selects a coordinate
and the analysis goes through. **No new gate.** A new pass-2 field records the case so it can be
counted: `decision_affects_outcomes` = no / yes / unclear, with a quote ("yes" when the paper's
decision changes the distribution of the outcome it observes, as a price changes demand). §8
reports how many included experiments have "yes". A look-ahead metric on such an experiment
needs the outcome at decisions that were not taken, which real data do not reveal; the run review
should note how such papers compute their oracle.

**Files.** `pass2_prompt.md` (new field, with a pricing example); `validate_pass2.py` (`VOCAB`,
`BLOCKS`); `align_runs.py` if the field needs a block of its own; `classify_run.py` (the count);
`notes/journal_extraction_protocol.md` §1.4 (field table) and §8.

## P20. `metric_matches_objective` — ruled by VG, 2026-12-15

**Issue (raised by VG, discussing P16).** A paper can solve a problem with one objective and report
a metric of another: a portfolio chosen with a variance penalty but reported only by cumulative
return. The reported number then says nothing about decision quality for the problem solved.

**Ruling.** A misaligned metric excludes the experiment. A new pass-2 field records the fact:
`metric_matches_objective` = yes / no / unclear, with the objective and the metric quoted. `yes`
when the metric evaluates the decision under the objective of the problem the paper solves (its
cost, its regret, or a normalization of either); `no` when it evaluates something else. Inclusion
in code: a new exclusion reason, "metric does not match the objective", after Gate B in the fixed
order; counted with the other exclusions. `unclear` makes inclusion unknown (a silent unknown).

**Files.** `pass2_prompt.md` (A1 table and definition); `validate_pass2.py`; `classify_run.py` (the
gate and its order); hand records; `notes/journal_extraction_protocol.md` §1.4 (gate list) and §8.