# Pre-registration: final confirmatory test on H2

Written 2026-11-28, before any H2 reader output exists. H2 = 20 fresh memsynth personas (seed 31337, 80
conversations each), never used for development. Development used S (dev split for decisions) and H (seen in
rounds v2–v5, so no longer held out).

## Frozen method

`chmd5` = v3 extraction (v2 prompt: in-passing facts, no hypotheticals/negations; plus one recall pass per group of
conversations) → LLM merge to L2 → slot writer `SLOTS_PROMPT_V5` (fixed slots, previous values kept, other people
fenced off, empty slots left out) → budget-filling second call → empty-slot removal. Code: `pipeline.chmd_slots5`,
`pipeline.recall_cards`, commit of this file. The shipped `distill.write_profile` uses the same slot writer.

Extractor, merger and writer: `spur:spur-gemma4`. Summary baseline: `pipeline.summary` with the same model,
chunk 40,000 characters.

## Hypotheses

- **H1 (primary).** Accuracy of `chmd5@1400` > `summary@1400`, reader `spur:spur-gemma4`, all H2 questions.
- H2a (secondary). `chmd5@4000` vs `summary@4000`, same reader.
- H2b (secondary). H1 replicated with readers `spur:spur-chat-large` (Llama 3.3 70B) and `spur:spur-qwen2.5-32b`.
- H2c (secondary). `chmd5@1400` > `chmd-write@1400` (original CHMD) and > `rolling@1400`.

## Analysis

Persona-level paired difference; exact sign-flip test over the 20 personas (two-sided), persona-cluster bootstrap
95% CI (10,000 resamples, seed 1). H1 is tested alone at α = 0.05. Secondary hypotheses: Holm correction over the
five secondary comparisons. Scoring: the memsynth rule-based scorer (alias match; abstention questions correct only
when the reader abstains), exactly as in all earlier rounds. No question or persona is excluded after the fact;
a reader reply that fails to parse counts as wrong.

## What would count against the method

H1 not significant, or the point estimate below +2 points, means the S/H improvements did not replicate and will be
reported as such.
