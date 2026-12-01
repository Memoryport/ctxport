# A-CHMD architecture and formal specification (algorithm version achmd-1)

Code: `src/ctxport/achmd/` (schema, utility, represent, optimize, serialize, verify, pipeline).
Tests: `tests/test_achmd.py`. Benchmark hook: `benchmarks/migration/run_synth.py --v13`.
Product: `ctxport distill --renderer achmd` (default stays `legacy`).

## 1. Scope of this version

A-CHMD-1 replaces CHMD's **rendering** (L3/L4: from canonical facts to a budgeted text) with an explicit optimization.
It consumes CHMD's canonical facts unchanged (same L0/L1/L2 as `chmd5`/`chmd11`), so any difference in results is
attributable to rendering. Upstream redesigns in the directive (information-preserving L0, structured LLM extraction,
entity registry, temporal versioning, incremental updates) are not implemented in this version — see LIMITATIONS.md.

```
canonical facts C (L2) ─▶ schema.from_canonical ─▶ structured view (subject, relation, polarity, modality, dates)
                         utility.utilities       ─▶ u_i  (query-independent)
                         utility.base_risk        ─▶ b_i
                         represent.options        ─▶ {(c_ij, ρ_ij, text_ij)}  full | plain | compact | tight
                         optimize.solve_exact     ─▶ choice x
                         serialize.render         ─▶ Z  (whole lines, exact length)
                         verify.check_line/_text  ─▶ repair once, re-check |Z| ≤ B
```

## 2. Problem

Inputs: canonical facts i = 1..n with category g(i); budget B (characters = Unicode code points, `len(str)`);
risk weight λ ≥ 0. Fixed text: header line H (optional) and footer line A (optional).

For each fact, representation options j ∈ J_i with character cost c_ij (line length + 1 for the newline) and risk
increment ρ_ij ≥ 0. The fact's utility u_i ≥ 0 and base risk b_i come from section 3.

Option score: s_ij = u_i · (1 − (1 + λ)(b_i + ρ_ij)).
Reading: with probability p = b_i + ρ_ij the line is misread (counts −λ), otherwise it is used correctly (counts +1);
the expected contribution u_i[(1 − p) − λp] = u_i[1 − (1 + λ)p]. Omitting the fact scores 0.

Group header cost h_g (length of "## Label" + 1) is paid once if any fact of group g is chosen (grouped layout); 0 in
the flat layout.

Maximise  Σ_i Σ_j s_ij x_ij
subject to Σ_i Σ_j c_ij x_ij + Σ_g h_g y_g ≤ B − |H| − |A| − (#fixed lines) + 1
           Σ_j x_ij ≤ 1 for every i;   x_ij ≤ y_g(i);   x, y ∈ {0,1}.

This is a multiple-choice knapsack with group set-up costs. Options with s_ij ≤ 0 are never chosen.

## 3. Utility and risk (heuristic, query-independent)

| estimator | u_i |
|---|---|
| legacy | √count · (2 if user-confirmed) / (1 + age/180 d) — CHMD's `importance` |
| uniform | 1 |
| multi (default) | prior(category) · stability · evidence · specificity · modality |

stability = 0.5 + 0.5 · 2^(−age / half_life(category)) (identity 10 y … project 180 d; never below 0.5);
evidence = min(2, 1 + 0.35 log₂ count), ×1.5 if confirmed; specificity = 0.6 + 0.4 · min(1, #specific tokens / 3);
modality factor: asserted 1, plan 0.8, hypothetical 0.3. Age is measured from a fixed reference time (the newest
observation by default), so results do not change from day to day.

Base risk b_i = 0.02 + 0.05·[subject unknown] + 0.06·[user-subject sentence that mentions another person]
+ 0.04·[plan or hypothetical] + 0.02·[states a change]. Representation increments ρ: full 0; plain (no month)
0.01 (0.03 if the fact states a change); compact 0.02 (+0.04 if the subject is another person, +0.03 if another
person is mentioned); tight = compact + plain's increment.

None of these constants were fitted to test data; they are design choices, not estimated probabilities. They are
the main free parameters of the method and are tuned only on the S development split.

## 4. Algorithms (`optimize.py`)

**solve_exact** — dynamic programming over integer costs. Process groups in order; F[c] = best score with cost ≤ c
using finished groups. On entering group g, O[c] = F[c − h_g] (header paid). For each fact i of g and option j:
O'[c] = max(O[c], O[c − c_ij] + s_ij). On leaving g: F[c] = max(F[c], O[c]). Backtracking stores, per fact, the option
taken at each c, and per group whether F[c] came from O.

*Correctness (proof sketch).* Invariant: after group g, F[c] is the optimum over facts of groups 1..g with total cost
≤ c including paid headers. Base: F ≡ 0 (choose nothing). Step: any feasible choice either takes nothing from g (value
≤ F_prev[c]) or pays h_g and chooses at most one option per fact of g on top of an optimal prefix with cost
≤ c − h_g − Σ chosen costs; the inner recursion is the standard multiple-choice knapsack DP over O, which enumerates
exactly these choices; taking the max of both cases gives the optimum. ∎ Exactness is checked against brute force on
60 random instances (`test_exact_solver_matches_brute_force`).

Complexity: time O(Σ_i |J_i| · B), memory O(n · B) bytes for backtracking (B ≤ 20,000 in the product: 78 facts ×
4,000 chars ≈ 0.03 s in CPython).

**solve_greedy** — upgrade steps along each fact's efficient frontier by score per character, header charged with a
group's first fact. Feasible, not optimal. **solve_ranked** — CHMD's rule (rank by utility, take the full form while it
fits), the control condition. **solve_bruteforce** — tests only.

## 5. Serialization and verification

Lines are never cut; every cost includes the newline, the last newline is not emitted, so |Z| = Σ costs − 1 ≤ B
(deterministic guarantee, tested for 11 budgets × 3 solvers × 2 layouts).

`verify.check_line` (deterministic): attribution (relation words of the source sentence present in the line),
polarity (negation kept), injection patterns, secrets (`redact` unchanged), privacy class. Repair, once: attribution
or polarity failure → full form if it passes, else drop; anything else → drop; overflow after repair → drop the lowest-
utility line until |Z| ≤ B. Repair never introduces new content.

## 6. What is guaranteed, measured, assumed

| property | status |
|---|---|
| \|Z\| ≤ B, no line cut | deterministic guarantee (construction + tests) |
| optimal for the stated objective | proven (DP) and tested against brute force |
| every line comes from one canonical fact; excluded ids never appear | deterministic guarantee (tested) |
| relation words / negations kept by compact forms | deterministic for the listed word sets only |
| compression preserves meaning | heuristic (rule-based; not verified semantically) |
| u_i, b_i, ρ_ij reflect query likelihood and misreading | heuristic assumptions, not calibrated |
| better downstream utility than CHMD11 / summaries | **hypothesis** — development results in DEV_RESULTS.md |

## 7. Pseudocode

```
A-CHMD(C, B, cfg):
  F ← [from_canonical(c) for c in C if c not excluded and valid]
  u ← utility[cfg.utility](F, ref_time)
  for f in F: J_f ← options(f) filtered by cfg.reps;  s_fj ← u_f (1 − (1+λ)(b_f + ρ_fj))
  cap ← B − fixed(header, footer) + 1
  x ← solve[cfg.solver](items, cap, headers if grouped)
  lines ← text of chosen options;  repair(lines)
  Z ← render(header, groups in fixed order, oldest-first within group, footer)
  while |Z| > B: drop lowest-utility line; re-render
  return Z, report(config hash, counts, representations, chars, objective, repairs, issues)
```

---

# A-CHMD-2 (algorithm version `achmd-2.dev2`, package `src/ctxport/achmd2/`)

A-CHMD-1 above is frozen as a baseline. A-CHMD-2 changes the architecture as follows; details and proofs are in the
linked documents.

```
conversations
  └─ L0 preprocess   bounded chunks (len ≤ max_chunk), stable message ids, code-point spans, scoped confirmations
       └─ L1 extract     structured claims; single / two-pass / adaptive recall; usage accounting
            └─ claims       strict validation; evidence states VERIFIED … REJECTED; only VERIFIED/SUPPORTED are trusted
                 └─ L2 canon     merge of durable claims by structured key; provenance; source-coverage check
                      └─ entities  registry (relation + normalized name), unresolved entities kept apart
                      └─ temporal  current / historical / superseded / conflict / plan / canceled, with reasons
                           └─ L3 utility   expected utility, normalized outcome probabilities, omission baseline
                                └─ L4 represent  candidates by token deletion (full, plain, self, compact, tight, anchored)
                                     └─ semantic  candidate checks (bidirectional lexical coverage) BEFORE optimization
                                          └─ optimize  exact tree DP: headers and entity anchors as set-up nodes
                                               └─ L5 pipeline serialize → verify full text → ban + re-optimize
incremental: content-addressed per-chunk claim cache, deletion purges derived claims
```

Legacy CHMD canonical facts (sentences) are also accepted, so the renderer can be compared with A-CHMD-1 on identical
facts (V15). See OPTIMIZATION.md, SEMANTIC_COVERAGE.md, TEMPORAL_MEMORY.md, SECURITY.md, CORRECTNESS.md,
DEV_RESULTS.md. Guarantee table:

| property | A-CHMD-1 | A-CHMD-2 |
|---|---|---|
| exported length ≤ B | yes | yes |
| reported objective = objective of the exported text | no (pre-repair value) | yes |
| invalid candidates excluded before optimization | no (repaired afterwards) | yes |
| optimal for the surrogate over the allowed candidates | yes before repair | yes, after re-optimization |
| untrusted claims excluded | no (`not ev` made them durable) | yes |
| chunks within the size bound | no (up to 1,589 for 1,000) | yes |
| value substitution in a compressed line caught | no | yes (lexical) |
| answer quality improved | unknown | unknown (no reader results) |
