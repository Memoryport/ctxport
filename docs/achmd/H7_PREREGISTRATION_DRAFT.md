# H7 pre-registration — DRAFT, NOT FROZEN, NOT TIMESTAMPED

This draft must not be committed to a public branch or timestamped until the project owners authorize it, and must not
be run until every field marked FREEZE is filled from development evidence. H2–H6 data are historical evidence, not
held-out data for A-CHMD-2. Nothing in H7 may be used to tune anything.

## Why a new experiment

A-CHMD-2 changes extraction (evidence states, bounded L0, adaptive recall), canonicalization, temporal handling and
rendering. Every design choice so far used S, so S cannot test it. H7 needs freshly generated personas.

## Frozen items (to fill before timestamping)

| item | value |
|---|---|
| algorithm version | FREEZE (e.g. `achmd-2.0`, the `ALGORITHM_VERSION` string) |
| git commit | FREEZE (full SHA of the frozen code) |
| extractor / merger / reader model ids | FREEZE (development: `spur-gemma4`; cross-family reader: one of Llama 3.3 70B / Phi-4 if the endpoint is stable) |
| prompts | `achmd2/extract.py` PROMPT and RECALL at the frozen commit; reader prompt as in H6 |
| hyper-parameters | λ = 1.0, `OutcomeModel` defaults or a calibrated table (FREEZE which, and its file hash), recall mode adaptive with `Limits()` defaults |
| data generation | `benchmarks/memsynth/generate.py`, new seeds FREEZE (never used before), n personas (see sample size; working assumption 100), same generator commit |
| baselines | summary-fill, chmd5, chmd11, direct fact list (chmd3-list), A-CHMD-1 (`achmd`), A-CHMD-2 (`achmd2-grounded`) |
| budget | primary 1,400; secondary 4,000 |

## Hypotheses (candidates; choose at most two primaries from development evidence)

* **H7-P1.** At 1,400 characters, A-CHMD-2 (`achmd2-grounded`) has a higher penalised score (+1 correct, −1 wrong,
  0 abstain; per-persona mean) than chmd11.
* **H7-P2.** At 1,400 characters, A-CHMD-2 has a lower rate of wrong answers that name another person's value
  (attribution errors, judged against the trap list) than chmd5.
* Secondary (not confirmatory): non-inferiority at 4,000 (margin −2 points); current-value and previous-value
  accuracy separately; correct abstention and unnecessary abstention separately; cost (calls, tokens).

Development evidence does not yet support choosing P1: renderer-only alias availability of A-CHMD-2 equals A-CHMD-1
(DEV_RESULTS.md §4). If V15/V16 development reads do not show a positive direction, H7 should be framed as a
non-inferiority test with attribution as the primary outcome, or not run.

## Analysis (as in H5/H6)

Outcome categories per question, mutually exclusive: correct, wrong-attribution, wrong-outdated, wrong-other, correct
abstention (abstain questions), unnecessary abstention. Rescue re-grading of paraphrases by two judges blind to the
method (method names removed, order shuffled). Unit of analysis: persona (n); persona-paired bootstrap 95 % CI
(10,000 resamples) and sign-flip test (100,000 flips); Holm correction over the primary hypotheses only; failure =
Holm-adjusted p ≥ 0.05 or CI including 0. Non-significance is not reported as equivalence. All prespecified outcomes are
reported, including failures.

## Sample size

FREEZE from development variance: with the per-persona standard deviation of the paired difference σ_d estimated on S
development reads, choose n so that the 95 % CI half-width ≈ 1.96 σ_d / √n is at most the smallest effect worth
detecting. H6 (100 personas) reported +5.3 [+1.9, +8.7] for its primary contrast, a half-width of 3.4 points, which
implies σ_d ≈ 3.4 · √100 / 1.96 ≈ 17 points (approximate: bootstrap CI, not a normal interval). With σ_d = 17, a
half-width of 3.4 needs n ≈ 100 and a half-width of 2.5 needs n ≈ 180. 100 personas is the working assumption; the final
n is fixed from V15/V16 development reads, never from H7 data.

## Exclusions

A persona is excluded only if a pipeline stage fails after three retries for *every* method (outage); exclusions and
their reasons are reported. No question-level exclusion.
