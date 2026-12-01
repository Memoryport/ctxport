# A-CHMD development results (S, development split only)

Status on 2026-12-01: **no reader result exists for A-CHMD-1 or A-CHMD-2.** The model endpoint used for every reader
(SPUR, OpenAI-compatible) returns HTTP 500 for chat completions on every key and model since before this work began
(re-checked today: `spur-gemma4` → 500). A waiter script runs the V13/V14 reads and rescue judging automatically when it
recovers. Everything below is deterministic and computed from cached canonical facts; nothing here is answer accuracy.

Data: memsynth set S, 30 personas, recall-pass canonical facts (the same L1/L2 as chmd5/chmd11), mean 89.0 eligible
facts per persona. Only the 270 *development* questions are used (194 with a value answer); the 605 test questions are
not read by any script in this round.

## 1. Defect reproductions on frozen A-CHMD-1 (`achmd2_bench.py repro`)

| defect | A-CHMD-1 | A-CHMD-2 |
|---|---|---|
| fact with empty evidence list | `durable: true` | state MISSING, not durable |
| `subject: "martian"` / `polarity: "maybe"` | coerced to "user" / "positive" | INVALID |
| longest L0 chunk, `max_chunk = 1000`, 300 random conversations | 1,589 characters | ≤ 1,000 (asserted) |
| greedy on items a: (10, 10), (20, 40); b: (10, 15); capacity 30 | 25.0 | 55.0 (= exact) |
| `compress("The user is currently in Hangzhou.")` | "is in Hangzhou" (time word lost) | candidate rejected (time qualifier) |
| post-repair objective differs from emitted text | possible by design; **0 repairs occurred on S** | objective recomputed from the final solution |

## 2. Solver (`achmd2_bench.py solver`)

| facts | capacity | exact (s) | greedy gap | ranked (CHMD rule) gap |
|---|---|---|---|---|
| 50 | 1,400 | 0.023 | 0.2 % | 31.1 % |
| 100 | 1,400 | 0.042 | 1.1 % | 36.0 % |
| 200 | 1,400 | 0.079 | 0.2 % | 45.8 % |
| 400 | 1,400 | 0.153 | 0.6 % | 53.1 % |
| 400 | 4,000 | 0.478 | 0.1 % | 47.8 % |
| 400 | 16,000 | 2.144 | 0.0 % | 30.8 % |
| 400 | 500 | 0.044 | 8.2 % | 50.7 % |

Gaps are on the surrogate objective (random instances; each row is a different instance). The exact solver is fast
enough for every budget in the grid, so greedy offers no practical advantage for ctxport-sized memories.

## 3. Rendering statistics on S (V15, `achmd2_bench.py contexts`, dev revision 2)

| variant @1,400 | facts selected | characters | candidates rejected (of ~394) | bans in final check | re-optimizations |
|---|---|---|---|---|---|
| A-CHMD-1 `achmd` | 57.6 | 1,399.9 | — | — | — |
| A-CHMD-2 `achmd2` | 56.7 | 1,400.0 | 2.5 | 0 | 0 |
| `achmd2-self` (no header-dependent forms) | 52.5 | 1,399.0 | 2.0 | 0 | 0 |
| `achmd2-v1util` (A-CHMD-1 surrogate) | 57.3 | 1,399.9 | 2.5 | 0 | 0 |

No context exceeded its budget (0 of 30 × 8 variants × 7 budgets). Entity anchors were chosen in 0.03 personas on
average at 1,400: S has few people with several facts *and* a name, so the dependency-aware part rarely applies here.

## 4. Alias availability on development questions (`achmd2_bench.py availability`)

"Available" = share of development value questions whose gold alias occurs in the context; "trap only" = a trap value
(another person's value, an outdated value) occurs and the gold alias does not. Paired persona bootstrap (10,000) of the
difference to A-CHMD-1. **This is a diagnostic, not accuracy.**

| method | 1,400 avail. | trap only | Δ vs achmd [95 % CI] | 4,000 avail. | trap only | Δ vs achmd |
|---|---|---|---|---|---|---|
| achmd (A-CHMD-1) | 34.6 | 6.5 | — | 42.7 | 5.7 | — |
| achmd2 | 34.3 | 8.2 | −0.3 [−1.0, 0.0] | 42.7 | 5.7 | 0.0 |
| achmd2-notemp | 34.6 | 7.1 | 0.0 | 42.7 | 5.7 | 0.0 |
| achmd2-self | 30.7 | 7.9 | −3.9 [−7.3, −1.1] | 42.7 | 5.7 | 0.0 |
| achmd2-abst | 33.3 | 7.1 | −1.3 [−3.5, 0.0] | 42.7 | 5.7 | 0.0 |
| chmd11 | 37.2 | 5.0 | +2.6 [−5.8, +11.0] | 39.8 | 6.0 | −2.9 [−6.9, 0.0] |
| summary | 20.5 | 3.2 | −14.1 [−22.1, −6.0] | 24.2 | 2.8 | −18.6 [−25.8, −11.4] |

By question type (development, value answers; availability / trap only, %):

| type | n | achmd @1,400 | achmd2 @1,400 | achmd @4,000 | achmd2 @4,000 |
|---|---|---|---|---|---|
| update_current | 30 | 20.0 / 16.7 | 20.0 / 20.0 | 36.7 / 13.3 | 36.7 / 13.3 |
| update_previous | 39 | 35.9 / 5.1 | 35.9 / 7.7 | 48.7 / 0.0 | 48.7 / 0.0 |

Reading: A-CHMD-2's renderer does **not** put more answers into the memory than A-CHMD-1 on S; at 1,400 it puts
slightly more outdated values in (the price of keeping superseded facts). The ceiling of ~43 % at 4,000 and 8,000
characters is set by extraction and merging (L1/L2), not by rendering, so renderer changes alone cannot move it; this is
why V16 (A-CHMD-2's own upstream) matters and why its absence is the main gap. Self-contained lines cost 3.9 points of
availability at 1,400 (they are longer); whether they reduce misattribution enough to pay for that is a reader
question.

## 5. Changes made on development evidence

Only one: the temporal rule (dev1 → dev2, see TEMPORAL_MEMORY.md), after inspecting the two development questions whose
availability changed. No test question was looked at.

## 6. Pending (needs the model endpoint)

1. V13 reads + rescue (A-CHMD-1 variants) — queued.
2. V14 (A-CHMD-1 upstream) — queued.
3. V15 reads (A-CHMD-2 renderer ablations) — command in REPRODUCIBILITY.md.
4. V16 (A-CHMD-2 upstream: bounded L0, evidence states, adaptive recall) — command in REPRODUCIBILITY.md; reports
   claims per state, calls, tokens, verified facts per call.
5. Calibration of the outcome model from V15 per-fact outcomes (development only).
