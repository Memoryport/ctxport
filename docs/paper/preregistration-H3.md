# Pre-registration: independent replication on H3

Written 2026-11-28, after the H2 result and before any H3 context or reader output exists. H3 = 60 fresh memsynth
personas (`benchmarks/memsynth/generate.py --personas 60 --conversations 80 --seed 4242`), never used for
development. Purpose: replicate the H2 primary result with three times the personas, so the confidence interval
narrows.

## Frozen method

Exactly the H2 method, unchanged: `chmd5` (see `preregistration-H2.md`), with `spur:spur-gemma4` as extractor,
merger and writer. Summary baseline: `pipeline.summary`, same model, chunk 40,000 characters.

## Hypotheses

- **R1 (primary).** Accuracy of `chmd5@1400` > `summary@1400`, reader `spur:spur-gemma4`, all H3 questions.
- R2a. `chmd5@4000` > `summary@4000`, same reader.
- R2b. R1 replicated with reader `spur:spur-chat-large` (Llama 3.3 70B).
- R2c. `chmd5@1400` > `chmd-write@1400` and > `rolling@1400`.

The Qwen reader planned for H2 is dropped: its shared node was too slow to finish (H2b Qwen reported as not run).

## Analysis

As for H2: persona-level paired difference, Monte Carlo sign-flip test over the 60 personas (100,000 flips,
two-sided), persona-cluster bootstrap 95% CI (10,000 resamples, seed 1). R1 alone at α = 0.05; Holm over the four
secondary comparisons. memsynth rule-based scorer. No exclusions; an unparsed reply counts as wrong; a persona whose
pipeline fails after retries is reported, and analysed as missing for every method.

## What would count against the method

R1 not significant, or a point estimate below +2 points.
