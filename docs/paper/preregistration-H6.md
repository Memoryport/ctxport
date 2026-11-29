# Pre-registration: H6 — a budget-adaptive memory on the penalised score

Written 2026-11-29 after H5 and before any H6 data exist; committed publicly to `Memoryport/ctxport` before the H6
personas are generated, so GitHub's server record of the push is a third-party timestamp.

## Background

H5 (pre-registered) found that `chmd5` answers more questions correctly than an LLM summary but also more wrongly; on
the penalised score (+1 correct, −1 wrong, 0 abstained) its advantage at 1,400 characters was not significant. H4
ablations showed that at 4,000 characters a plain importance-ordered list of the canonical facts had fewer wrong
answers than the slot writer. On the S development set (30 personas, dev split, re-graded), `chmd11@4000` — that list
plus one line naming the personal topics no fact supports — scored +10.6 pp over `summary@4000` on the penalised score
(p = 0.034) and +7.6 pp over `chmd5@4000`. Two other ideas failed on S and are not tested here: the never-mentioned line
with the slot writer at 1,400 (−1.2 pp vs `chmd5`) and per-fact compression (`chmd12`, −15.8 pp vs `chmd5` at 1,400).
S has been used for every development decision, so its estimates are optimistic.

## Data

H6 = 100 fresh memsynth personas: `benchmarks/memsynth/generate.py --personas 100 --conversations 80 --seed 7373 --db`.

## Frozen method (code in this commit)

`chmd11@4000` (`pipeline.chmd_v11`, budget 4,000, body = list): recall-pass extraction and L2 merge as in `chmd5`; the
canonical facts listed by importance with their month (`pipeline.render`), truncated to the room left after the
never-mentioned line; the line comes from `pipeline.never_line` (the model must cite fact ids for each of 23 personal
topics; a topic with no cited fact is listed). Extractor, merger, writer and summary model: `spur:spur-gemma4`. Reader:
`spur:spur-gemma4`.

Baselines: `summary-fill@4000` (summary plus the budget-filling call; it uses about as many characters as `chmd11`),
`summary@4000`, `chmd5@4000`, `chmd3-list@4000` (the list without the line). Also run, secondary: the same methods at
1,400 (`chmd11@1400` = slot writer + line, `chmd5@1400`, `summary@1400`, `summary-fill@1400`), `none`, `bm25@4000`.

## Scoring

Exactly as H5: rule scorer, then the two-judge paraphrase re-grading of `benchmarks/migration/rescue.py`
(`spur:spur-chat-large`, `spur:spur-phi4`; both must agree), applied to all methods in one run. Penalised score +1 / −1 / 0
per question; persona mean.

## Hypotheses (Holm over P1 and P2, α = 0.05)

- **P1.** Penalised score (λ = 1) of `chmd11@4000` > `summary-fill@4000`.
- **P2.** Penalised score (λ = 1) of `chmd11@4000` > `summary@4000`.

Secondary (reported, not used for claims): accuracy for both; λ = 0.5; `chmd11@4000` vs `chmd5@4000` and vs
`chmd3-list@4000`; all 1,400-character comparisons; rule-only scoring.

## Analysis

Persona-level paired difference, Monte Carlo sign-flip test (100,000 flips, two-sided), persona-cluster bootstrap 95%
CI (10,000 resamples, seed 1). No exclusions after the fact; a persona whose pipeline fails after three retries is
missing for every method; an unparsed reader reply counts as wrong.

## What would count against

P1 not significant means the 4,000-character improvement does not beat a summary that uses the same budget, and the
paper will say so.
