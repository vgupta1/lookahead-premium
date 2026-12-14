# Prompt changes pending for the full run

*Started 2026-12-14; status at the end of that day: P1, P2, P9–P14 ruled; P3–P8 proposed; P15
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
| P3 | Sweep `axis`: say where training epochs and input variants go | proposed |
| P4 | `problem_origin`: separate "generated" from "benchmark instance" | proposed |
| P5 | Solution-distance metrics: leave the unused metric fields empty | proposed |
| P6 | Claim types: boundary examples for (a) against (d1) and (d2) against (c) | proposed |
| P7 | `results_reported_as`: add "prose only" | proposed (the validator already accepts it) |
| P8 | Write the bare vocabulary label, without the gloss | proposed |
| P9 | `denominator`: a denominator with an added constant or an absolute value is recorded as the underlying quantity | ruled 2026-12-14 |
| P10 | Figure and table labels without panel letters | ruled 2026-12-14 (the alignment code already ignores panels) |
| P11 | Feasibility and violation rates are not decision-quality metrics, so they make no experiment | ruled 2026-12-14 |
| P12 | `data_provenance` records who made the data; a fixed external dataset is "real" | ruled 2026-12-14 |
| P13 | `generator`: use the listed value when the paper cites a listed generator | ruled 2026-12-14 |
| P14 | Sweeps: one `methods` sweep per experiment | ruled 2026-12-14 (VG: fine if it changes little) |
| P15 | Judgment calls and notes: only those that could change a recorded value | **rejected by VG 2026-12-14**: not worth losing the information |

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
saved runs still compare); `classify_claims.py` (`AGGREGATIONS`) and `test_classify_claims.py`;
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

## P3. Sweep `axis` — proposed

**Evidence.** Opus splits on 14 of 165 sweeps, all between "method or hyperparameter" and
"other": training epochs, and an input variant ("40% of edges observed" against the full graph,
SF0292).

**Change.** State that training epochs and other settings of the training procedure are
"method or hyperparameter". Give a rule for variants of what the learner observes: propose
"other (text)", decided on review as now, since it is neither the learning method nor a
parameter of the data-generating process as the protocol defines it.

## P4. `problem_origin` — proposed

**Evidence.** Fable splits on 20 of 67 slots, mostly "generated" against "benchmark instance",
where the data come from a benchmark's generator; the models' voted values differ on 20 of 56.
The field feeds only the descriptive cross-tab.

**Change.** Define by the constraints: "benchmark instance" when the feasible region is a named
instance from a library or competition; "generated" when the paper or a generator draws the
constraint parameters, even when the generator belongs to a benchmark library.

## P5. Solution-distance metrics — proposed

**Evidence.** `optimization_sense`, `optimal_value_can_change_sign` and `metric_definition`
split mostly between a value and empty on solution-distance metrics, where the prompt says
only three fields are needed.

**Change.** Say outright: for a solution-distance metric set these three fields to null.

## P6. Claim types — proposed

**Evidence.** Real type splits on 13 of 239 claims (Opus) and 14 of 246 (Fable): (a) against
(d1) on Opus, (d2) against (c) on Fable.

**Change.** One boundary example for each pair. Wording to draft after the adjudication, which
will show which reading is right.

## P7. `results_reported_as` — proposed

**Evidence.** Both models invented "prose only" for experiments whose results appear in no
table or plot. The validator accepts it since 2026-12-14.

**Change.** Add "prose only" to the prompt's list.

## P8. Bare labels — proposed

**Evidence.** Runs copy a label with the gloss the prompt prints after it (`problem_origin`:
227 times on Fable). `canonical_value` now compares these correctly, so this is tidiness.

**Change.** One sentence: "For a closed-vocabulary field write the label alone, without the
explanation that follows it in the tables."

## P9. `denominator` with an added constant or an absolute value — proposed; question for VG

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

## P10. Figure and table labels — proposed

**Evidence.** One model writes "Figure 3" where the other writes "Figure 3b"; the matcher then
found no shared label. Within Fable's own runs this left 5 of SW0017's experiments unfrozen.
Fixed in `align_runs.label_key` on 2026-12-14 (panel letters are ignored); the prompt line makes
the records uniform as well.

**Change.** "Give a figure's or table's label without panel letters: `Figure 3`, not `Figure 3b`."

## P11. Which metrics make an experiment — needs VG's ruling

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

## P12. `data_provenance` for benchmark datasets — needs VG's ruling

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

## P13. `generator` — proposed

**Evidence.** A paper that says it uses Elmachtoub and Grigas's generator is recorded as
"other named generator: Elmachtoub…" by one model and "E&G shortest path" by the other (2
experiments).

**Change.** "When the paper names a generator on the list, or cites its paper, use the listed
value."

## P14. Sweeps over methods — proposed

**Evidence.** 30 sweeps (Opus) and 44 (Fable) were recorded by a single run and dropped, against
165 and 169 kept. They are mostly method or hyperparameter variations listed at different
granularity (`methods`, `relaxation`, `epoch`, `formulation`). The premium cannot change along
any of them, so they affect stability and cost, not the headline.

**Change.** "Record the comparison among methods as one `methods` sweep per experiment. Record a
hyperparameter as its own sweep only when a figure or table is devoted to it."

## P15. Judgment calls and notes — proposed (cost)

**Evidence.** 731 judgment calls (Opus) and 1,044 (Fable) across 116 records each; judgment
calls, paper notes and field notes are 19% (Opus) and 31% (Fable) of the JSON returned. Thinking
is about half of all output tokens, so the saving is of the order of 10% of output cost.

**Change.** "Record a judgment call only when the other reading would change a value you
recorded; at most five per record. Write a note only where rule 6 requires one."
