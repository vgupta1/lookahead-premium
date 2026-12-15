# Generator and data-source scan (session B, 2026-12-14)

Candidates for the `generator` vocabulary and for named data sources (protocol §5; P13, P18 in
`PROMPT_CHANGES.md`). No API calls. VG's rulings are in P18.

## Scope
- Corpus: 318 rows minus the 20 sealed test papers (`dev_test_split_2026-12-13.csv`) = 298; 296 have cached text (SF0085 and SF0208 have none). Main text and supplement both read. Run on the local cache (`papers/journal/_text_cache/`).
- Every named data source counts (VG): synthetic generators, semi-synthetic benchmarks and reused real data sets. `generator_candidates.csv` has a `kind` column (generator / named data source) and a `status` column.
- Unit: papers. A paper counts once per source, whether it uses the source as published (`use`), changes it (`mod`) or introduced it (`origin`).

## Method
**Pass 1.**
1. `digest.py`: for each paper, up to six data sentences from the whole body minus the reference list, writing `digests.json`. Claude labeled every paper from its digest (`paper_sources_labels_pass1.txt`).
2. `recall.py`: for 17 frequently cited sources, every paper that names the source in a data sentence but whose label lacks it (`recall_check.json`). Each hit was read.
3. A corpus-wide search for the E&G/PyEPO cost formula and the 5 × 5 grid.

Pass 1 missed sources: the six-sentence cap dropped data sentences in some papers (SW0294, SW0296).

**Pass 2, uncapped.**
1. `cite_sentences.py`: every sentence past the first 10% of the main text, or anywhere in the supplement, that pairs a data cue with a citation. Numbered citations are resolved to "Surname Year" from the paper's own reference list. 4,235 sentences; 767 remain after keeping those where the citation sits next to a data word and dropping duplicates (`pass2_filtered.json`, laid out beside the pass-1 labels in `pass2_review.txt`). Claude read all 767.
2. A sweep for "<Name> dataset / data set / benchmark / instances / library / repository / database / test case", tallying names found in at least two papers.
3. Text fingerprints for the setups of the Kallus papers and related setups (Luedtke, shipment planning, StochOptForest, McCord, Mouchtaki, CombOptNet). Each hit was read in context.

Every change from pass 2, with its reason, is in `pass2_changes.txt` (69 changes). The merged labels are in `paper_sources_labels.txt` and, as a table, `paper_sources.csv`. Labels: `own` = the authors' own data; `-` = no data experiment.

**Table.** `build_table.py` counts papers per candidate and quotes one example passage per row from the cached page text, after NFC, ligature and whitespace normalization, with its page number. It writes `generator_candidates.csv`.

## Results in brief
- 296 papers: 140 with some of the authors' own data, 41 with no data experiment.
- E&G shortest-path family (E&G + PyEPO shortest path): 23 papers; any listed generator: 24.
- The corpus version of PyEPO (SF0270) has no portfolio generator, and no non-test paper uses PyEPO portfolio. Pass 1 had labeled it wrongly.

## Limits
- One reader (Claude), no second labeler.
- A source named only in a table, a figure, a footnote or the first 10% of a paper, with no data sentence, can still be missed.
- `use` against `mod` is a reading of the paper's own words. Whether a change is "parameters only" or "functional form" (protocol §5) is not settled here.

## Re-running
From any directory: `python3 digest.py`; `python3 cite_sentences.py`; then `python3 build_table.py` and `python3 recall.py` (both read `paper_sources_labels.txt`). The scripts find the folder root from their own location. `cite_sentences.py` reproduces `pass2_review.txt` byte for byte.
