# A-CHMD for an undergraduate (Math / CS, basic programming and sets)

## The problem in one paragraph

You have a set of facts about a person (say 80 sentences) and a text box that holds at most B characters (say 1,400).
A new AI assistant will read only that box and then answer questions about the person. Which facts do you put in, and
how do you write each one, so the assistant answers as many questions correctly as possible **without** making things
up? A-CHMD turns this into a precise optimization problem and solves it exactly.

## 1. Score of one line

    s_ij = u_i · (1 − (1 + λ) · p_ij)

- *Variables.* u_i: how useful fact i is (bigger = more likely to be asked about). p_ij = b_i + ρ_ij: a rough chance
  that a reader misuses fact i when it is written in form j. λ: how bad a wrong answer is compared with how good a
  correct one is.
- *In words.* With chance 1 − p the line helps (worth +u), with chance p it misleads (worth −λu). The expected value is
  u(1 − p) − λup = u(1 − (1 + λ)p).
- *Example.* u = 2, p = 0.05, λ = 1 → 2 · (1 − 2 · 0.05) = 1.8. A riskier short form with p = 0.12 scores
  2 · (1 − 0.24) = 1.52: it must save enough characters to be worth it.
- *Why.* It lets the same algorithm favour safety (large λ) or recall (λ = 0).
- *Assumptions.* p is a hand-set weight, not a measured probability; λ is a user preference.
- *Limitation.* If the weights are wrong, the "optimal" memory is optimal for the wrong goal.

## 2. Choosing lines under the budget (multiple-choice knapsack)

- *Variables.* x_ij = 1 if fact i is written in form j; c_ij its length; at most one form per fact; Σ c_ij x_ij ≤ B.
- *In words.* Like packing a suitcase where every item comes in a big safe version and smaller riskier versions, and
  you may take at most one version of each item.
- *Example.* Budget 10. Fact A: full (cost 6, score 3) or short (cost 3, score 2). Fact B: full (cost 6, score 3) or
  short (cost 4, score 2.5). Best: A short + B full = cost 9, score 5 (both full would cost 12).
- *Why.* CHMD simply took facts in order of importance in their full form, which wastes space at tight budgets; the
  knapsack view picks the best mix.
- *Assumption.* The value of a line does not depend on which other lines are present (independence).
- *Limitation.* Real readers combine lines (two facts can answer one question together); this model ignores that.

## 3. Category headers (set-up cost)

Each category heading ("## Work") costs characters, but only once, and only if at least one Work fact is chosen. The
dynamic program keeps two tables: best score so far (F), and best score after paying the current heading (O). A fact can
only be added from O; at the end of a category we keep whichever of F and O is better. This is exact: it considers
every combination without trying them one by one (checked against brute force in the tests).

## 4. Utility of a fact

    u = prior(category) · stability · evidence · specificity · modality

- prior: identity facts (name, city) are asked about more than general remarks (1.0 vs 0.5);
- stability = 0.5 + 0.5 · 2^(−age / half-life): a degree from five years ago keeps most of its value
  (half-life 5 years), a project status from six months ago loses half of the decaying part (half-life 180 days);
- evidence grows slowly with repetition (log), so being mentioned 16 times is not 16 times as important;
- specificity: facts with names or numbers are easier to ask about;
- modality: a plan counts less than a fact, a hypothetical much less.
- *Example.* An identity fact, 30 days old, mentioned twice, with a name: 1.0 · (0.5 + 0.5 · 2^(−30/3650)) ≈ 0.997
  · (1 + 0.35) · 0.87 ≈ 1.17.
- *Limitation.* These are design choices; they are tuned only on development data and never on test questions.

## 5. What is guaranteed and what is not

Guaranteed by construction: the memory never exceeds B characters, no line is cut, every line comes from one fact,
excluded facts never appear, the choice is optimal for the score above. Not guaranteed: that the score matches what
real readers do — that is an experimental question (DEV_RESULTS.md).

## A-CHMD-2 in one paragraph

A-CHMD-2 keeps the same idea but (1) lets a fact into the memory only if its evidence is a user statement that
contains the value in the same sentence (evidence states), (2) checks every candidate line before optimization instead
of repairing afterwards, (3) adds "set-up" lines for entities (a fact can be written under "- The user's sister Iris:")
and solves the resulting tree-shaped knapsack exactly, (4) scores lines by expected utility relative to omitting them,
and (5) marks facts as current, historical, superseded or conflicting. A full Chinese explanation with worked examples
is in EXPLAINER-zh.md.
