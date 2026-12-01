# A-CHMD-2: Evidence-Grounded, Budget-Optimal Portable Personal Memory (working draft)

Ray Tian, Eric Zuo — University of Waterloo

**Status of this draft (2026-12-01).** Method, proofs and development diagnostics only. **It contains no reader
result for A-CHMD-1 or A-CHMD-2**: the model endpoint used for all readers has been unavailable (HTTP 500). Sections
marked [PENDING] will be filled only from runs of the released scripts. The CHMD paper (docs/paper/latex/main.tex) is
not modified; its findings are cited as prior results of this project.

## Abstract (to be rewritten after results)

People who switch AI assistants need a short text that tells the new assistant who they are. Our earlier study (CHMD)
located where personal facts are lost on the way and showed that a structured fact list beats a summary when the budget
is large enough (H6: +5.3 points, 95 % CI [+1.9, +8.7], 100 fresh personas, pre-registered), while slot-based writers
did not beat a summary at 1,400 characters (H5, not significant). A-CHMD-2 treats the construction of that text as an
explicit, auditable problem: facts enter only with grounded evidence, every candidate line is checked before
selection, and selection is an exact tree-structured multiple-choice knapsack with set-up costs for category headers
and entity anchors. [PENDING: whether this improves answers.]

## 1. What is new relative to CHMD and A-CHMD-1

| | CHMD | A-CHMD-1 | A-CHMD-2 |
|---|---|---|---|
| trust in a fact | any extracted fact | assistant-only facts excluded, but facts with no evidence were durable | evidence states; only VERIFIED/SUPPORTED |
| L0 | head/tail truncation | no truncation, but chunks could exceed their bound | bounded chunks, spans, stable ids, scoped confirmations |
| selection | rank, take full lines | grouped MCKP, exact DP, repair afterwards | candidates checked first; tree DP with header and entity set-up costs; final check + re-optimization |
| meaning preservation | none | relation word + negation kept | bidirectional lexical coverage |
| time | changed flag | changed flag | status: current / historical / superseded / conflict / plan / canceled |
| scoring | importance | u(1 − (1+λ)p) | expected utility vs omission, normalized outcome probabilities |

None of the parts is a new algorithm in isolation (knapsack DP, tree knapsack, evidence checking, temporal status are
standard). The candidate contribution is the problem formulation for portable memory (per-fact representation choice
with attribution-preserving constraints and dependency set-up costs), the guarantee that the exported text is exactly
the optimized and verified one, and the evaluation protocol.

## 2. Problem and method

See docs/achmd/OPTIMIZATION.md (formal program, DP, correctness proof, complexity), SEMANTIC_COVERAGE.md (required
entailment direction and its lexical implementation), TEMPORAL_MEMORY.md, and the code in `src/ctxport/achmd2/`.

## 3. Evidence-aware loss decomposition (specification; implementation pending V16)

Stages k = 0 (history), 1 (L0 chunks), 2 (trusted claims), 3 (canonical facts), 4 (rendered memory), 5 (reader). For a
question q with gold evidence messages E(q) and gold answer a(q), let e_k(q) ∈ {0, 1} indicate that stage k still
carries a unit *derived from E(q)* that states a(q) (k = 1: a chunk containing a span of E(q); k = 2: a trusted claim
whose sources intersect E(q) and whose object matches a(q); k = 3: a canonical fact containing such a claim; k = 4: a
rendered line of such a canonical fact; k = 5: the reader answers correctly).

First failure f(q) = min{k : e_k(q) = 0}, or ∞. The events {f = k} for k = 1..5 and {f = ∞} partition the questions, so

    P(not correct) = Σ_{k=1..5} P(f = k)            (exact, because the events are disjoint and exhaustive)

This is an accounting identity of the first-failure attribution, not a causal statement. Non-monotone cases are
reported separately rather than forced into the identity: "recovered" (e_k = 0 but a later stage states a(q) without
deriving it from E(q), e.g. a guess or another fact that happens to contain the value) and "correct without evidence"
(reader correct while f ≤ 4). Multi-fact questions require every gold fact at a stage (logical AND). Attribution
errors (the value is present but attached to another person) count as e_4 = 0 because the rendered unit is not
derived from E(q).

*Counterexample to alias-based diagnostics (used in CHMD and in DEV_RESULTS §4).* Gold: "my sister Iris is a
pharmacist"; the memory contains "The user's colleague is a pharmacist". The alias "pharmacist" occurs, so an alias
diagnostic marks the answer available, but no line derived from E(q) survives; the evidence-aware decomposition marks
f = 4. Conversely, a correct paraphrase ("works in a pharmacy") is unavailable by alias and available by evidence.

## 4. Development diagnostics (deterministic; S development questions only)

From docs/achmd/DEV_RESULTS.md (all numbers produced by `benchmarks/migration/achmd2_bench.py`):

* Frozen A-CHMD-1 defects reproduced: empty-evidence facts durable; unknown subject coerced to the user; L0 chunk of
  1,589 characters for a 1,000 bound; greedy 25.0 vs optimum 55.0 on a three-option instance.
* Alias availability, 194 development value questions, 30 personas: A-CHMD-2 34.3 % vs A-CHMD-1 34.6 % at 1,400
  (difference −0.3 [−1.0, 0.0]); 42.7 % vs 42.7 % at 4,000. Self-contained lines only: 30.7 % at 1,400.
* Negative finding: the first temporal rule (dropping superseded facts) removed the only fact carrying a previous
  value; it was replaced (TEMPORAL_MEMORY.md).

## 5. Results [PENDING]

V15 (renderer ablations on identical facts) and V16 (A-CHMD-2 upstream) reads with the penalised score, outcome
categories (correct, attribution error, outdated value, other wrong, correct and unnecessary abstention), rescue
re-grading by two blinded judges, persona-paired bootstrap; then the frozen H7 (docs/achmd/H7_PREREGISTRATION_DRAFT.md).

## 6. Limitations

Lexical checks are necessary conditions, not entailment; probabilities in the scoring model are heuristic until
calibrated; the exact solver covers tree-shaped dependencies only; all evidence so far is synthetic; the development
set S has informed every design decision since CHMD, so only H7 can test A-CHMD-2.

## Statement on AI assistance

The software, experiment scripts and parts of this draft were developed with the help of AI coding assistants. Every
number comes from the released scripts and cached outputs; the authors are responsible for the content.

## Author contributions

To be confirmed by both authors before submission (the CHMD paper's statement: R.T. and E.Z. developed the research
question and the method together, built the tool and the experiment code, and ran and analysed the experiments; R.T.
wrote the paper).
