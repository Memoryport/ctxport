# One-page research summary (for discussions with faculty)

**Question.** When a person moves from one AI assistant to another, what is the best short text (a few thousand
characters) that lets the new assistant answer questions about them correctly, without inventing or misattributing
facts?

**What we have shown so far (pre-registered, synthetic data).** Facts are lost mainly at extraction and at the final
writing step (CHMD loss decomposition). A structured fact list beats a summary at 4,000 characters on a score that
penalises wrong answers (H6: +5.3 points, 95 % CI [+1.9, +8.7], 100 fresh personas). Slot-based writers did *not* beat
a summary at 1,400 characters (H5: +3.0, not significant) — a negative result we report.

**What A-CHMD-2 adds (implemented and tested; benefit not yet measured).** (1) A fact is trusted only if a user message
states the value in the same sentence (seven evidence states). (2) Every candidate line is checked before selection,
and the exported text is exactly the optimized one. (3) Selection is an exact tree-structured multiple-choice knapsack:
each fact has several representations; category headers and entity anchors are set-up costs (dependencies x_B ≤ x_A).
(4) Facts carry temporal status (current, historical, superseded, conflict) instead of "latest wins".

**Honest status.** 869 deterministic tests pass; the solver equals brute force on random instances; on development
questions the new renderer carries the same share of answers as A-CHMD-1 (42.7 % at 4,000 characters), so any gain has
to come from extraction and from fewer wrong answers — both need reader runs that are blocked by a model-endpoint
outage. A confirmatory experiment (H7) is drafted but deliberately not frozen.

**Open questions where advice would help.** Calibrating outcome probabilities from few development reads; exact or
approximate optimization with multi-anchor (DAG) dependencies; evaluating semantic-preservation checks (precision and
recall against human labels); whether the problem formulation is publishable on its own or needs the empirical win.
