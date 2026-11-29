# Pre-registration: H5 — penalised score and the attribution pass

Written 2026-11-29 before any H5 data exist (no H5 persona has been generated) and committed publicly to
`Memoryport/ctxport` before generation, so the commit time is a third-party timestamp. It answers a review of the
H2–H4 paper: on the pooled H3+H4 sets, once a wrong answer costs as much as a correct one earns, `chmd5` tied the
summary at 1,400 characters (Δ −0.0) and lost at 4,000 (−2.6, n.s.).

## Data

H5 = 100 fresh memsynth personas: `benchmarks/memsynth/generate.py --personas 100 --conversations 80 --seed 6262 --db`.
Never used for development.

## Frozen methods (code in this commit)

- `chmd5` exactly as in H2–H4 (`pipeline.chmd_slots5` on recall-pass cards).
- `chmd10` = `chmd5` with two slot names clarified (languages spoken vs. reply language) and an attribution pass
  that moves values about other people, and near-miss values, out of the user's slots instead of deleting them
  (`pipeline.chmd_attr10`). It was written after the review from error analysis on the S development set only; its
  result on S was not known when this file was written.
- Baselines: `summary@B`, `summary-fill@B` (the summary with the same budget-filling step), `chmd-write@B`,
  `rolling@1400`, `bm25@B`, `none`. Budgets 1,400 and 4,000 characters. Extractor, merger, writer and summary model:
  `spur:spur-gemma4`. Reader: `spur:spur-gemma4`.

## Scoring

Rule-based memsynth scorer, then the second-opinion step of `benchmarks/migration/rescue.py`: every answered,
rule-wrong reply to a non-abstention question is shown to `spur:spur-chat-large` (Llama 3.3 70B) and `spur:spur-phi4`
(Phi-4); it becomes correct only if both judge it the same fact as the gold answer with no trap value. Applied
identically to every method. If one judge model is unavailable for more than two hours, `spur:spur-command-r` replaces
it, recorded as an amendment.

**Penalised score** per question: +1 correct, −1 answered and wrong, 0 abstained (any reply matching the scorer's
refusal pattern). Per persona: the mean; analysed as a persona-level paired difference.

## Hypotheses (Holm over P1 and P2, α = 0.05)

- **P1.** Penalised score of `chmd5@1400` > `summary@1400`.
- **P2.** Penalised score of `chmd10@1400` > `chmd5@1400`.

Secondary (reported, not used for claims): the same at 4,000; accuracy for every pair; `chmd10` and `chmd5` vs
`summary-fill`; λ = 0.5 penalty; rule-only scoring.

## Analysis

Persona-level paired difference, Monte Carlo sign-flip test (100,000 flips, two-sided), persona-cluster bootstrap 95%
CI (10,000 resamples, seed 1). No persona or question excluded after the fact; a persona whose pipeline fails after
retries is reported and treated as missing for every method; an unparsed reader reply counts as wrong.

## What would count against

P1 not significant means the accuracy gain of `chmd5` does not survive a symmetric penalty for wrong answers, and the
paper will say so. P2 not significant means the attribution pass does not fix it.
