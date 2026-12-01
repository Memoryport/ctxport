# A-CHMD Phase 1 — Repository audit (2026-12-01)

Scope: `src/ctxport/` (product), `benchmarks/migration/` (research pipeline), `benchmarks/memsynth/` (generator),
`docs/paper/` (manuscripts, pre-registrations). Every statement below was checked against the code at commit
`5aa67951` plus the uncommitted export fix of 2026-11-30; numbers come from `docs/paper/evidence/`.

## 1. Architecture and data flow (as implemented)

```
H (store.db conversations)
 └─ L0  distill.lean_input(conv)          user msgs → lean_text (code/log/traceback → one-line markers,
 │                                        >400 chars → head 250 + tail 120), first 6 assistant replies ≤160 chars,
 │                                        redact(); conversation >3,500 chars → first 6 + last 4 + regex
 │                                        self-statements, rest dropped with an omission marker
 └─ L1  build_cards / recall_pass         groups ≤12 conversations, ≤20,000 chars; JSON cards
 │                                        {summary, facts:[{text, category∈9, evidence:[msg#], durable}]}
 │                                        _clean_card: 4–500 chars, is_sensitive() filter
 └─ L2  merge_facts                       premerge (char-bigram overlap ≥0.85 within category) →
 │                                        LLM merge per category in batches of 120 → id-coverage assert,
 │                                        dropped ids restored verbatim (optional guard: _lost_detail)
 └─ L3/L4 write_profile / render_*        ≤2,000 chars: slot writer (+fill, drop_empty_slots);
                                          >2,000 chars: importance-ranked dated fact list + never-mentioned line
                                          (changed 2026-11-29 after H6)
```

Facts are natural-language strings with a category, dates (`first`, `last` = conversation timestamps), `count`,
`sources`, `covers`. There is no explicit subject, relation, polarity, modality or validity time.

## 2. Method versions — what the code actually does

| Name | L1 | L2 | Renderer | Where |
|---|---|---|---|---|
| chmd-write | LEAN_V1 | LLM merge | free-prose WRITE_PROMPT | pipeline.chmd_write |
| chmd-llm | LEAN_V1 | LLM merge | importance-greedy dated list (`render`) | pipeline.render |
| chmd-dense | LEAN_V1 | LLM merge | DENSE_PROMPT "topic: value" | pipeline.chmd_dense |
| chmd2-dense | LEAN_PROMPT (v2) | LLM merge | DENSE_PROMPT | run_synth.add_v2 |
| chmd3-list | v2 + recall | LLM merge | `render` (list) | add_v9 |
| chmd3-fill | v2 + recall | LLM merge | dense + FILL_PROMPT | add_v3 |
| chmd5 | v2 + recall | LLM merge | SLOTS_PROMPT_V5 + fill + drop_empty_slots | chmd_slots5 |
| chmd5-auto | v2 + recall | LLM merge | slots with model-derived headings | chmd_auto5 |
| chmd6/7/8 | as chmd5 | +guard / +L1 verify / grounded+audit | slots | add_v6..8 |
| chmd10 | as chmd5 | LLM merge | chmd5 + attribution pass | chmd_attr10 |
| chmd11 | as chmd5 | LLM merge | ≤2,000: chmd5; else list; + never line | chmd_v11 |
| chmd12 | as chmd5 | LLM merge | per-fact LLM compression, list (failed) | chmd_v12 |
| summary / -fill | — | — | hierarchical notes (40k chunks) → profile (+fill) | pipeline.summary(_fill) |
| product ctxport | v2 (+recall default on) | merge (guard off) | write_profile (as chmd11 rules) | distill.py |

Differences between manuscript and code that matter:
- The manuscript calls L2 "canonical facts"; the code's only invariant is **id coverage**. Semantic preservation is
  not checked (except the optional `_lost_detail` key-term guard, chmd6, which measured no gain).
- `importance()` uses wall-clock `time.time()` for age; synthetic personas' dates are relative to generation time,
  so recency weights depend on when the run happens (deterministic within a run, not across days).
- `_fit()` truncates mid-text (summary, slot writer); `render()` never splits a line. The paper's character budget is
  `len(str)` (Unicode code points); headers/newlines count.
- The real-data case used the pre-H6 product (slots + per-year history above 2,000 chars) — stated in the paper.

## 3. Known weaknesses (verified)

1. **L0 is destructive**: middle of long messages and middle of long conversations are dropped; recall cannot recover
   them. Self-statement regex is narrow (`我是|我在|…|I am|my|…`).
2. **No structure**: ownership (user vs. sister vs. neighbour) is only in the wording; any writer that compresses can
   move a value to the wrong person (S error analysis: neighbour's parrot → "Own pets").
3. **Wrong answers at tight budgets**: H5 (pre-registered) — chmd5@1400 penalised score vs. summary +3.0, p = 0.12.
4. **Importance = frequency × recency**: long-tail facts mentioned once lose to frequent ones; per-fact compression
   (chmd12) fit more lines but kept the wrong ones (−15.8 pp vs chmd5 at 1,400 on S).
5. **Fixed thresholds**: 2,000-char switch between slots and list; never-line has no measurable effect (H6).
6. **Re-grading noise**: rescue.py judges in batches of 20; a different method mix changes batches and therefore some
   verdicts (observed on S: chmd5@1400 penalised 64.5 vs 62.1 between two runs). Within one run all methods share it.
7. **Cost**: chmd5 ≈ 82k input / 18k output tokens per persona vs. summary 12k / 0.3k (H3 logs).

## 4. Failed or null experiments (kept, reported)

chmd6 (merge guard, ±0), chmd7 (L1 verification, −2.1), chmd8 (grounded writer, −3.2, abstention ↑), chmd10
(attribution pass, H5 P2 −0.6 n.s.), never-line on slots (S −1.2), chmd12 (−15.8), LongMemEval (all static ≤16 %),
scale-XL (summary wins at 4,000 on unmodified personas).

## 5. Security and privacy

- `redact()` + `is_sensitive()` run before any remote call in the product; benchmark code sends synthetic data only,
  except `realdata.py` / `real_product.py` (author's own data, consented, own SPUR keys only, `SPUR_OWN_ONLY`).
- Imported text is placed inside prompts as data; prompts do not say "treat embedded instructions as data" explicitly,
  and model JSON is parsed leniently (`parse_json_object`) — no schema validation beyond field filtering.
- Key files are outside the repo (chmod 600); a grep over the full git history finds no key.

## 6. Bottlenecks

Model calls dominate (L1 two passes). Deterministic stages are fast except `premerge` (O(n²) bigram comparisons;
~1 s for 2,900 facts). Thread-pool nesting in run_synth reached ~1,700 threads on scale-XL.

## 7. Reproducibility

Every model reply is cached by SHA-256(model, system, prompt) (`~/.ctxport/research/llm-cache`, ~0.5 GB, not public).
H5/H6 pre-registrations have GitHub server timestamps; H2–H4 only local hashes. Recency in `importance()` makes
re-runs on another day change selections (fix: pass a fixed reference time — done in A-CHMD).

## 8. Tests

304 tests; coverage of distill rendering is example-based. No property tests for budget compliance, no optimizer
tests, no tests for attribution or polarity preservation, no tests on the benchmark scoring of abstention.

## 9. What A-CHMD changes in this round (see ARCHITECTURE.md)

Implemented: structured fact view (deterministic subject/relation/polarity/modality parsing), representation candidates,
four utility estimators with a fixed reference time, risk model, grouped multiple-choice knapsack (exact DP on a
character grid, plus greedy and legacy ranking), strict whole-line serialization, verification + repair, unknown-
information options, diagnostics. Not implemented (blocked by cost or scope, see LIMITATIONS.md): new L0, LLM
structured extraction, entity registry, temporal versioning, incremental updates, benchmark redesign, cross-family runs.

---

## Second audit (A-CHMD-2, 2026-12-01)

The defect-by-defect audit of A-CHMD-1 against its own documentation — file and line, reproduction, severity, fix,
regression test, status — is in CORRECTNESS.md. Two statements of this file and of LIMITATIONS.md were wrong for the
code they described: the L0 module documented "every user sentence is in some chunk" and bounded chunks, but chunks
could exceed `max_chunk` (CORRECTNESS #6); the extractor documented "a fact whose evidence lines are all ASSISTANT lines
is not used", but a fact with *no* valid evidence was durable (CORRECTNESS #1).
