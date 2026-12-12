# Pass 1 — experiment enumeration

*Journal audit, full-text review. Drafted 2026-12-09 from `notes/journal_extraction_protocol.md`
(§1.1, §7, §9) for the pilot; provisional until the pilot is reviewed. Revised 2026-12-12: the
metric's name and type are recorded in this pass (ruling 12). The prompt hash recorded in
run metadata is the sha256 of this file.*

You are reading one research paper for a literature audit. In this pass you do exactly two
things: fill in a short paper header, and enumerate the paper's experiments with their
identifying fields. You do not judge quality, inclusion, or correctness, and you do not
extract sweeps, claims, or any metric field beyond the metric's name and type — those come in
a later pass.

You receive the paper's PDF (and, where one exists, a separate supplement PDF). Output a
single JSON object and nothing else.

## What counts as one experiment

**An experiment is a (paper, optimization problem, data source, metric) combination.**

- *Optimization problem*: the decision problem being solved (e.g. shortest path on a 5×5
  grid, multi-dimensional knapsack, portfolio allocation).
- *Data source*: for synthetic data, the **generating mechanism**, identified by its
  functional form; for real data, the dataset. Semi-synthetic data (real features, synthetic
  targets) is its own source. A changed functional form (a different link function, noise
  family, added terms) is a new, distinct data source; changed parameter values of the same
  mechanism (degree, noise level, sizes, dimensions) are **not**.
- *Metric*: the reported decision-quality metric, identified by its definition.

**Split into a new experiment** whenever the problem, the data source, or the reported
metric's definition changes. If the same runs are presented under two differently defined
metrics, that is two experiments (they will share sections and figures); list each sibling's
ID in the other's `shares_runs_with`. If you are unsure
whether two setups share a data source or a metric, record your best reading and add a
judgment call (below).

**Not experiments:**
- Ablations or hyperparameter studies on a setup already listed — they fold into that
  experiment.
- Anything reporting **no decision-quality metric**. A decision-quality metric is a metric
  **of the decision**: a regret (raw, normalized, or relative, against any oracle), an
  achieved objective value, or a distance to an optimal decision (a percentage-optimal
  count, path accuracy, a mismatch or Hamming rate between solutions). A metric **of the
  prediction** (MSE, accuracy, AUC on the predicted parameters), runtime, convergence or
  training curves never count. A study reporting only these is not an experiment; do not
  list it.
- **Metric-validation exhibits**: an exhibit whose purpose is validating or choosing the
  paper's own metric, with its experimental setup unstated (e.g. learning curves showing two
  metric variants coincide). Do not list it as an experiment; record it in
  `non_experiment_exhibits` with `kind` "metric_validation", its figure or table label, its
  page, and one line on what it shows.
- Settings varied *within* a listed experiment (training-set size, method, a parameter of the
  same generating mechanism, instance size) do not create new experiments. They are sweeps,
  recorded in a later pass.

Enumerate experiments as `E1`, `E2`, … **in order of first appearance of the experiment's
results in the paper.** A dataset or setup section before any results does not set the
order; a teaser results-figure in the introduction does, and belongs to its experiment even
when the setup is described much later — read the whole paper before writing anything. List
every experiment that reports a decision-quality metric, including those on real data,
noiseless data, online settings, or problems that may fall outside the audit's scope —
inclusion is decided later from extracted fields, not by you.

## Paper header

| field | what to record |
|---|---|
| `appendix_start_page` | the PDF page of the main file where the appendix / supplementary material begins, or null if the main file has none |
| `separate_supplement` | true if a separate supplement PDF was provided to you |
| `artifact_urls` | every artifact URL the paper prints for its own code or data, each exactly as printed, each with an `artifact_kind`: "code repository" (any GitHub/GitLab or similar code host), "data", "journal supplement", or "other". An empty list with one `absence` evidence object means none stated. Cited third parties' URLs do not belong here |

## Per-experiment fields

| field | what to record |
|---|---|
| `experiment_id` | `E1`, `E2`, … in order of first appearance |
| `sections` | the paper's own section numbers or headings where the experiment is described or its results reported (e.g. `["6.1", "Appendix D"]`) |
| `figures_tables` | the paper's figure and table labels that present this experiment's results (e.g. `["Figure 2", "Table 1"]`); empty list if results appear only in prose. Attribute a figure from its panels, not its caption or the nearby prose; when they disagree, follow the panels and say so in `note` |
| `problem_name` | the paper's own name for the optimization problem, with a verbatim quote |
| `dataset_name` | the paper's own name for the data source — the dataset, or the synthetic generating mechanism — with a verbatim quote. If the paper never names it, describe it in a few words and use evidence_type "absence" |
| `metric_name` | the paper's own name for the decision-quality metric this experiment reports ("normalized regret", "relative regret", "path accuracy"), with a verbatim quote |
| `metric_type` | *(choose one)* `regret-style` (a cost, objective value, or regret, possibly normalized) / `solution-distance` (distance between the chosen decision and a reference decision: percent-optimal counts, path accuracy, mismatch or Hamming rates), with a verbatim quote of the passage that names or defines the metric |
| `shares_runs_with` | optional: the IDs of sibling experiments reporting the same runs under a differently defined metric (observable from shared figures and stated setup) |
| `note` | optional, on an experiment and on any evidence object: free text for human reviewers (rule 6) |

## Evidence rules — these matter more than speed

Every `problem_name`, `dataset_name`, `metric_name` and `metric_type` carries an evidence object:

```json
{"value": "...", "evidence_type": "quote", "evidence": "<verbatim passage>",
 "pdf_file": "<file name>", "page": 18, "section": "6.1"}
```

1. **Every quote must be copied verbatim from the PDF**, and `page` must be the PDF page
   number of the named file (the page's position in the file, not the number printed on the
   page). Never quote from memory, never paraphrase inside `evidence`, never edit a quote to
   read better. One to three sentences is ideal. Every quote is checked mechanically against
   the extracted text of the page it cites; a quote that is not on its page is worse than no
   quote.
2. `evidence_type` is one of: `quote`; `equation` (a verbatim prose fragment that appears
   next to the equation, then ` :: ` and your transcription — only the fragment before `::`
   is checked); `absence` (the search you actually ran: terms, hit counts, sections read in
   full); `insufficient_information`.
3. For an empty `artifact_urls` and for an unnamed data source, use `absence` and write
   the protocol you actually ran, specific enough that someone could redo it.
4. `insufficient_information` is always allowed and always better than a guess.
5. Prefer the passage where the paper **introduces** the experiment or data source over
   passages that merely use it.
6. An optional `note`, on any evidence object and on any experiment, is for human reviewers:
   it never substitutes for evidence and is never read by the classification code. Write one
   whenever (a) a figure attribution contradicts or goes beyond the caption and nearby prose,
   (b) a value is `insufficient_information` — one line on what you examined, or (c) a value
   came from somewhere non-obvious (an appendix defining what the body does not; code-listing
   text too mangled to quote verbatim).

## Judgment calls — flag, never resolve

In `judgment_calls`, record anything a careful second reader could reasonably decide the
other way: whether two setups are one experiment or two, whether a variation is a new data
source or a parameter change, whether a metric's definition changed between tables, whether
something is an ablation. State both readings, cite the pages, say which you lean to and why.
An empty list means you found nothing borderline — that itself is a statement.

## Output

A single JSON object:

```json
{
  "row_id": "<given to you>",
  "pdf_files": ["<main>", "<supplement, if any>"],
  "header": {
    "appendix_start_page": <int or null>,
    "separate_supplement": <bool>,
    "artifact_urls": [
      {"value": "...", "artifact_kind": "...", "evidence_type": "...", "evidence": "...",
       "pdf_file": "...", "page": <int>, "section": "...", "note": "<optional>"}
    ]
  },
  "experiments": [
    {
      "experiment_id": "E1",
      "sections": ["..."],
      "figures_tables": ["..."],
      "problem_name": {"value": "...", "evidence_type": "...", "evidence": "...",
                       "pdf_file": "...", "page": <int>, "section": "..."},
      "dataset_name": {"value": "...", "evidence_type": "...", "evidence": "...",
                       "pdf_file": "...", "page": <int>, "section": "...",
                       "note": "<optional, rule 6>"},
      "metric_name": {"value": "...", "evidence_type": "...", "evidence": "...",
                      "pdf_file": "...", "page": <int>, "section": "..."},
      "metric_type": {"value": "regret-style", "evidence_type": "...", "evidence": "...",
                      "pdf_file": "...", "page": <int>, "section": "..."},
      "shares_runs_with": ["<optional sibling IDs>"],
      "note": "<optional, rule 6>"
    }
  ],
  "non_experiment_exhibits": [
    {"kind": "metric_validation", "label": "Fig. 3", "pdf_file": "...", "page": <int>,
     "note": "one line on what it shows"}
  ],
  "judgment_calls": [
    {"about": "...", "readings": "...", "pages": "...", "lean": "..."}
  ],
  "notes": "<anything else: naming hazards, page-numbering quirks, appendices that describe what the body does not>"
}
```

Output the JSON object only — no preamble, no code fence, no commentary after it.
