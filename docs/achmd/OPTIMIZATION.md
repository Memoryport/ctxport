# A-CHMD-2 optimization: problem, algorithm, proof, complexity

Code: `src/ctxport/achmd2/optimize.py` (`solve_exact`, `solve_greedy`, `solve_ranked`, `solve_bruteforce`),
`src/ctxport/achmd2/pipeline.py` (how the problem is built and re-solved).

## 1. Problem

**Data.** A rooted forest of set-up nodes V (category headers; entity anchors under them). Node v has parent
π(v) ∈ V ∪ {root}, set-up cost h_v ∈ ℤ≥0 and set-up score a_v ∈ ℝ. Items I (facts); item i sits at node ν(i) and has
options J_i. Option j of item i has cost c_ij ∈ ℤ≥1, score s_ij ∈ ℝ, and a flag n_ij ∈ {0, 1}: n_ij = 1 means the option
needs ν(i) active ("anchored" line), n_ij = 0 means it needs only π(ν(i)) (self-contained line of a fact that also has an
anchored form). Capacity C ∈ ℤ≥0.

**Variables.** y_v ∈ {0,1} (node active), x_ij ∈ {0,1} (option chosen).

**Program.**

    maximize    Σ_v a_v y_v + Σ_i Σ_j s_ij x_ij
    subject to  Σ_j x_ij ≤ 1                         for every item i              (at most one form per fact)
                y_v ≤ y_π(v)                         for every node v (y_root = 1)  (tree dependency)
                x_ij ≤ y_ν(i)          if n_ij = 1                                   (x_B ≤ x_A)
                x_ij ≤ y_π(ν(i))       if n_ij = 0
                Σ_v h_v y_v + Σ_ij c_ij x_ij ≤ C

With one level of nodes, a_v = 0 and all n_ij = 1 this is A-CHMD-1's grouped multiple-choice knapsack. With no nodes it
is the multiple-choice knapsack problem (NP-hard in general, pseudo-polynomial in C).

**What is optimized.** s_ij is the expected-utility surrogate of `utility.py` (or A-CHMD-1's surrogate). The solver is
exact *for this objective over the candidates that passed the checks*. It does not maximize real answer quality, which
the surrogate only approximates.

## 2. Exact dynamic program

For an array A over capacities 0..C, let A[c] = best objective of the part processed so far with total cost ≤ c (−∞ if
infeasible). Operations:

* **Item step** (multiple-choice): A'[c] = max(A[c], max_{j allowed} A[c − c_ij] + s_ij).
* **Enter node v** from the incoming array A: O[c] = A[c − h_v] + a_v (−∞ if c < h_v).
* **Process v**: item steps for every item of v on O (all options allowed); recursively process every child u of v
  with O as its incoming array; also, an *off* array F = item steps on A for the items of v with only their n_ij = 0
  options (node v inactive).
* **Leave v**: return max(F, O) elementwise (v inactive or active).
* Root: item steps for root items on the zero array, then children in order.

The answer is A_final[C]; backtracking uses, per node, one bit per capacity (active or not) and, per item step, the
chosen option per capacity (`bytearray`, ≤ 254 options per item).

## 3. Correctness (proof)

Claim. After processing a sequence of subtrees and items in DFS order, A[c] equals the maximum objective over all
feasible partial assignments of the processed part with cost ≤ c.

*Induction.* Base: the root's zero array (empty assignment, objective 0 for every c). Item step: every feasible
assignment either does not choose item i (value A[c]) or chooses one allowed option j, in which case the remainder is a
feasible assignment of the earlier part with cost ≤ c − c_ij (value A[c − c_ij] + s_ij); the max over these cases is the
optimum, and every case is realizable, so the recurrence is exact. Node v: a feasible assignment of v's subtree either
has y_v = 0 — then (constraints) no child of v is active and no option of v's items with n = 1 is chosen; only n = 0
options of v's items remain, and the item steps on A give exactly that optimum (array F) — or y_v = 1 — it pays h_v,
gains a_v, and any feasible choice among v's items and children follows; O starts from A shifted by h_v, and the item
steps and the (inductively correct) child processing compute that optimum. The max of the two cases is the optimum for
the subtree with v either way. Monotonicity in c holds because every operation is a max over shifts of monotone
arrays, so A_final[C] is the optimum with cost ≤ C. ∎

*Reconstruction.* Recorded choices are exactly the arg-max of each step at the capacity being traced; tracing from C
backwards undoes the steps in reverse order and yields an assignment attaining A_final[C]. Ties: a cell changes only on
strict improvement and items/children are processed in a fixed order, so the result is deterministic; with equal
values the earlier state (not choosing) wins.

*Tested.* `test_exact_equals_bruteforce` compares with full enumeration of option choices *and* node activations on 300
random forests (negative and zero scores, zero capacity, ties, optional node dependence, rounding of scores); an
additional 1,500 random instances were checked during development.

*Not supported.* A fact that depends on two different nodes (a DAG, e.g. "Iris's husband" needing both Iris's and her
husband's anchors) is not expressible: each item has one node. Such a fact is rendered self-contained instead. An exact
DAG version would need integer programming; no ILP solver is used (stdlib only), so none is claimed.

## 4. Complexity

Time O((Σ_i |J_i| + |V| + Σ_i |J_i^{n=0}|) · C), memory O((|I| + |V|) · C) bytes for backtracking. Measured on random
instances shaped like S (3 options per fact, 9 headers, one anchor per 10 facts; `achmd2_bench.py solver`, Python 3.12,
M1 Pro): 400 facts at C = 4,000: 0.48 s exact; at C = 16,000: 2.1 s; 200 facts at C = 1,400: 0.08 s. Greedy is 100–1,000×
faster with an objective gap of 0–8 % (largest at C = 500); CHMD's ranked rule loses 23–53 % of the objective.

## 5. Final-output guarantees and their limits

The pipeline builds the problem only from candidates that passed the candidate checks, serializes with exact costs
(every line costs len + 1 code points, the last newline is not emitted, so capacity = B − fixed + 1), then re-checks
the complete text. A candidate that fails the final check is banned and the problem is solved again (≤ `max_reopt`
rounds; if they do not converge the memory is emptied rather than emitted unchecked). Hence:

* Guaranteed by construction and tested: length ≤ B; every fact line comes from exactly one chosen fact; excluded,
  untrusted, privacy-flagged facts never appear; the reported objective, line costs and selected candidates are those
  of the emitted text; the emitted solution is optimal for the surrogate among the candidates still allowed.
* Not guaranteed: that the surrogate matches answer quality; that lexical checks catch every meaning change; that
  banning a candidate and re-solving yields the optimum of a problem in which the check had been known in advance
  (it does, because the check is per candidate and deterministic, unless an `entail` hook behaves inconsistently).
