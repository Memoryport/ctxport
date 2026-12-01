# Semantic coverage in A-CHMD-2

Two links can lose or change meaning: source claims → canonical fact (L2 merge) and canonical fact → rendered line
(L4). A-CHMD-1 checked only that a relation word and a negation survived compression.

## Required direction

A line must keep the fact's proposition and add nothing: **bidirectional** equivalence up to form words. Formally, with
T(x) the multiset of content tokens of x (NFKC, casefold, numbers and dates kept whole, Chinese per character, form
words removed: articles, "user", 用户/的/目前/正在/一直, filler adverbs), a line ℓ under anchor α is accepted for fact f iff

1. T(f) ⊆ T(ℓ) + T(α)            (nothing dropped — includes subject, relation, name, predicate words, object, numbers)
2. set(T(ℓ)) ⊆ set(T(f))          (nothing added)
3. negation present in ℓ ∪ α iff present in f (and present when the fact's polarity is negative)
4. a plan/goal marker in f is present in ℓ; time qualifiers in f (used to, previously, since, now, currently, years,
   month names, 以前, 现在 …) are at least as many in ℓ ∪ α
5. relation words of f ⊆ relation words of ℓ ∪ α
6. optionally `entail(f, α + ℓ)` (a model) does not answer False

Source → canonical (`semantic.coverage_source`): every merged claim's subject and polarity equal the canonical fact's,
and its object and (for another person) name tokens occur in the canonical text. A-CHMD-2 merges only claims with the
same structured key, so this check should never fail; it exists to catch future merge strategies.

## What this establishes

* Complete for the candidate generators in `represent.py`, which only delete tokens: any deletion of content is caught.
* Catches substitutions ("pharmacist" → "doctor"), added numbers, dropped negations, dropped plan/time qualifiers.
* It is **lexical**, not inference: a correct paraphrase is rejected (conservative), and a change that keeps all
  tokens (swapped names, moved negation scope) is not detected. An LLM entailment answer is evidence, not a guarantee.

## Metrics (kept separate)

| metric | where | value on S (30 personas, recall-pass canonical facts, 1,400 chars) |
|---|---|---|
| structural id coverage (every L1 id in some L2 fact) | CHMD invariant, unchanged | 100 % by construction |
| evidence coverage (claims with trusted state) | `canon.merge` diagnostics | not measured: needs V16 (model outage) |
| candidates rejected by semantic checks | `Report.rejected` | 2.5 per persona of ~400 candidates (dev revision 2) |
| final-verification bans | `Report.banned` | 0 on S |
| false-positive / false-negative rate of the checks | needs human-labelled pairs | **not measured**; planned: 200 sampled (fact, line) pairs labelled blind |
