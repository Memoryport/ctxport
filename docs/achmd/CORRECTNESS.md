# A-CHMD-2 correctness audit

Starting point: branch `research/migration-loss`, commit `14ecd15` (A-CHMD-1 + docs). Work branch:
`research/achmd-v2`. Test suite before any change: **450 passed** (`.venv/bin/python -m pytest -q`, Python 3.12.13,
macOS). A-CHMD-1 (`src/ctxport/achmd/`) is left unchanged so that its pending V13/V14 runs and any published number
stay reproducible; every fix below lives in `src/ctxport/achmd2/`.

"Reproduced" means the defect was triggered on the frozen A-CHMD-1 code by
`python benchmarks/migration/achmd2_bench.py repro` (output quoted). "Regression test" names the test in
`tests/test_achmd2.py` that fails on the old behaviour and passes on A-CHMD-2.

| # | file:line (A-CHMD-1) | existing behaviour | expected | minimal example | severity | correction (A-CHMD-2) | regression test | status |
|---|---|---|---|---|---|---|---|---|
| 1 | `achmd/extract.py:112` | `durable = mod not in NON_DURABLE and (by_user or not ev)`: a fact with **no valid evidence** is durable | no evidence, no trust | `{"evidence": []}` → `durable: true` (reproduced) | P0 | evidence states; trusted only if VERIFIED/SUPPORTED; empty → MISSING, unknown ids → INVALID | `test_claim_states[patch1..6]` | implemented, tested |
| 2 | `achmd/extract.py:91` | unknown `subject` coerced to `"user"` | invalid → rejected | `"subject": "martian"` → `"user"` (reproduced) | P0 | strict enum validation, no coercion | `test_claim_states[patch11]` | implemented, tested |
| 3 | `achmd/extract.py:96, 93` | unknown polarity → `"positive"`; unknown modality → `"uncertain"` | invalid → rejected | `"polarity": "maybe"` → `"positive"` (reproduced) | P0 | same | `test_claim_states[patch12,13]` | implemented, tested |
| 4 | `achmd/extract.py:104-105` | a valid message id is treated as support; an ASSISTANT line next to any USER line counts | id ≠ support | evidence `[USER line, ASSISTANT line]` with the value only in the assistant line | P0 | sentence-level anchors in *user* evidence for subject, object, predicate cue, polarity, modality, tense; assistant text only via a scoped confirmation | `test_claim_other_person_and_confirmation_scope`, `test_claim_fabricated_confirmation_and_unrelated_context` | implemented, tested (lexical, not entailment) |
| 5 | `achmd/extract.py:88-110` | fields silently truncated (`[:40]`, `[:120]`) | over-long → error | a 160-character object is cut mid-word | P1 | over-long field → INVALID | `test_claim_states[patch16]` | implemented, tested |
| 6 | `achmd/preprocess.py:155-162` | chunks can exceed `max_chunk` (pieces up to `max_chunk-200` plus a carried overlap line plus prefixes) | every chunk ≤ bound | 300 random conversations: longest chunk **1,589** characters for `max_chunk=1000` (reproduced, seed 3) | P0 | explicit bounded packing; overlap carried only if it fits; invariant asserted | `test_preprocess_bound_and_retention[0..39]` | implemented, tested |
| 7 | `achmd/preprocess.py:146` | the confirmed reply is labelled `[n-1]`, which is not its message number when filtered messages sit in between; any short "yes" confirms everything in the previous reply | real ids; scoped confirmation | assistant reply with three claims + "yes" | P0 | stable message ids (`<conversation>#<position>` or the message's own id), confirmation linked only to the immediately preceding assistant message, scope single/ambiguous | `test_preprocess_stable_ids_confirmation_and_duplicates`, `test_claim_other_person_and_confirmation_scope` | implemented, tested |
| 8 | `achmd/preprocess.py:140-142` | exact duplicates dropped without provenance | keep occurrences | same sentence on two dates | P1 | merged with all `(message id, time)` occurrences; never across conversations; confirmations never merged | same test | implemented, tested |
| 9 | `achmd/preprocess.py:_split_long` | hard cut can split a base character from a combining mark / ZWJ sequence | grapheme-safe cut | `"é" * 500` | P2 | `safe_cut` | `test_preprocess_bound_and_retention` | implemented, tested |
| 10 | `achmd/pipeline.py:91-128` | optimise → verify → repair → drop weakest line on overflow; `rep.objective` is the *pre-repair* objective | verify candidates first; re-optimise; report the final solution | any fact whose compact form fails attribution | P0 | candidates checked before optimisation; final text verified; failing candidates banned and the problem re-solved (≤ `max_reopt` rounds); objective recomputed from the final solution | `test_pipeline_reoptimizes_after_final_verification_failure`, `test_pipeline_budget_and_report` | implemented, tested |
| 11 | `achmd/optimize.py:131` | greedy sorts all frontier steps once and skips a step whose predecessor is not yet taken — forever | later steps reachable | items a: (10, 10), (20, 40); b: (10, 15); capacity 30 → v1 greedy **25.0**, optimum **55.0** (reproduced) | P1 | concave hull per item + priority queue | `test_greedy_does_not_skip_later_steps_forever` | implemented, tested |
| 12 | `achmd/optimize.py:solve_exact` | no input validation (negative capacity → empty; float costs; unknown solver silently falls back to `ranked` in `pipeline.py:89`) | reject malformed input | `solver="simplex"` → ranked | P1 | `validate()` raises `InputError`; unknown solver/estimator/layout/λ<0 raise | `test_solver_rejects_malformed_inputs`, `test_pipeline_rejects_bad_config_and_untrusted_claims` | implemented, tested |
| 13 | `achmd/represent.py:26` | `compress` deletes "currently" (a time qualifier) | keep qualifiers | "The user is currently in Hangzhou." → "is in Hangzhou" (reproduced) | P1 | semantic check rejects candidates that drop time/modality/negation/relation words | `test_semantic_checks` | implemented, tested |
| 14 | `achmd/verify.py:check_line` | attribution check = relation word kept; a changed value passes | value preserved | "sister Iris is a pharmacist" → "sister Iris is a doctor" passes | P0 | bidirectional content-token check | `test_semantic_checks` | implemented, tested (lexical) |
| 15 | `achmd/schema.py:Fact` | single `changed` flag; latest mention wins implicitly | temporal status | Sept "I live in Waterloo"; Nov "when I lived in Shanghai" | P1 | `temporal.resolve`: historical / superseded / conflict / plan / canceled with reasons | `test_temporal` | implemented, tested |
| 16 | `achmd/represent.py:month` | month from `time.localtime` (machine-dependent) | deterministic | same input, different time zone | P2 | `time.gmtime` in A-CHMD-2 | — | implemented |
| 17 | `achmd2/represent.py` (found during this work) | `re.I` on the whole subject regex made `[A-Z]` match lowercase, so "friend is" was read as a name (the same defect A-CHMD-1 had fixed in `schema.py`) | scoped flag | "The user's friend is a nurse." | P1 | `(?i:...)` scope | `test_semantic_checks` + development run | implemented |
| 18 | `achmd2/semantic.py` (found during this work) | Chinese tokens are per character, so the form word 用户 never matched and every Chinese compressed form was rejected (102.6 rejected candidates per persona on S) | form words removed before tokenizing | 用户叫何梓轩 → 叫何梓轩 | P1 | strip 用户/的/目前… before tokenizing | `test_semantic_checks` | implemented (3.2 rejections per persona after the fix) |

## What the tests establish, and what they do not

- **Established by tests:** the solver equals exhaustive enumeration on 300 random forests (and 1,500 in an ad-hoc run)
  including negative scores, zero capacity, ties, high set-up costs and optional node dependence; every L0 chunk is
  within its bound on 40 random Unicode-heavy conversations; every claim defect above has a failing-then-passing case;
  report fields equal what the exported text contains for 24 budget/layout combinations.
- **Not established:** that SUPPORTED claims are true (anchors are lexical necessary conditions), that semantic checks
  catch every meaning change (they are token-level), or that any of this improves answers (no reader run yet).

Test counts after the change: `tests/test_achmd2.py` 418 passed; full suite in `REPRODUCIBILITY.md`.
