# A-CHMD-1 and A-CHMD-2: implemented, not implemented, blocked

(A-CHMD-1 section first, kept as written for that version; A-CHMD-2 status at the end.)

## A-CHMD-1

## Implemented and tested (deterministic)
- Structured fact view (schema achmd-fact/1): subject / relation / third-party mention / polarity / modality /
  change, observation dates, no inferred validity time; schema validation.
- Four utility estimators with a fixed reference time; heuristic risk model.
- Representation candidates (full, plain, compact, tight) by deterministic rules that keep relation words and negations.
- Grouped multiple-choice knapsack: exact DP (proof sketch + brute-force tests), greedy, legacy ranking.
- Whole-line serialization with an exact budget; verification (attribution, polarity, injection, secrets, privacy,
  budget) and one-shot repair.
- Product integration: `ctxport distill --renderer achmd` (default unchanged).
- Benchmark integration: `run_synth.py --v13` (nine variants × three budgets) and `--v14` (L0 + structured L1). Contexts
  are built on S; reader and rescue runs are pending until the model endpoint recovers.

## Not implemented in this round (directive sections), and why
| item | status | blocker |
|---|---|---|
| Information-preserving L0 (no head/tail truncation) | implemented and unit-tested (`achmd/preprocess.py`); span maps not done | downstream effect not measured yet (model endpoint outage) |
| LLM structured (subject–predicate–object) extraction | implemented and unit-tested (`achmd/extract.py`, `--v14`); adaptive recall not done | downstream effect not measured yet (model endpoint outage) |
| Entity registry, alias resolution | not done | needs structured extraction first |
| Temporal versioning (valid-from/to, corrections) | partial: `changed` flag only | needs extraction of temporal expressions |
| Semantic coverage verification of L2 merges | not done | L2 is reused unchanged so results isolate rendering |
| Learned utility estimator, calibration | not done | needs labelled development data beyond S |
| Incremental updates for A-CHMD | inherits CHMD's per-conversation card cache; rendering is recomputed (≈0.1 s) | — |
| Benchmark redesign (new ontology, paraphrase templates, injection, privacy cases) | not done | generator work; H7 should use it |
| Cross-family evaluation | not done | Llama / Mistral / Phi-4 lanes were unstable in this round |
| Literature review with verified sources | not done | needs a dedicated search pass; no reference was added that was not already cited |
| Public timestamp of the H7 pre-registration | not done on purpose | needs the project owners' explicit go-ahead |

## Known risks of A-CHMD-1
- Compact forms rely on a header line ("each line is about the user unless another person is named"); a reader that
  ignores it may misattribute. Measured by comparing `achmd` (header) with `achmd-flat` (no header) on S.
- Risk constants and utility weights are hand-set; the "optimal" memory is optimal for these weights only.
- Independence assumption: line values do not interact (multi-hop questions need two lines together).
- Development evidence comes from S only (30 personas, already used for every earlier design decision).

---

## A-CHMD-2 status (2026-12-01)

Labels: IMPLEMENTED AND VERIFIED = code + passing tests + development evidence of benefit; IMPLEMENTED BUT NOT
EMPIRICALLY VALIDATED = code + passing tests, no reader evidence; PARTIALLY IMPLEMENTED; BLOCKED; REJECTED AFTER
EXPERIMENTATION.

| component | status | notes |
|---|---|---|
| evidence states, strict claim validation (P0) | IMPLEMENTED BUT NOT EMPIRICALLY VALIDATED | correctness tested; effect on memories needs V16 |
| bounded L0, spans, stable ids, confirmation scope (P0) | IMPLEMENTED BUT NOT EMPIRICALLY VALIDATED | bound property-tested; span maps for code markers cover the whole block |
| verify-before-optimize, re-optimization, consistent report (P0) | IMPLEMENTED AND VERIFIED (as correctness) | 0 bans needed on S; benefit to answers unknown |
| solver validation, tree DP, greedy fix (P0) | IMPLEMENTED AND VERIFIED (as correctness) | exact = brute force; DAG dependencies not supported |
| semantic coverage (lexical) | IMPLEMENTED BUT NOT EMPIRICALLY VALIDATED | false-positive / false-negative rates not measured (needs labelled pairs) |
| entity registry | IMPLEMENTED BUT NOT EMPIRICALLY VALIDATED | anchors almost never chosen on S (0.03 personas at 1,400) |
| temporal status | PARTIALLY IMPLEMENTED | rules + reasons; no interval normalization; dev1 rule REJECTED AFTER EXPERIMENTATION (dropped previous values) |
| adaptive recall | IMPLEMENTED BUT NOT EMPIRICALLY VALIDATED | mocked tests only; V16 blocked |
| expected-utility scoring | IMPLEMENTED BUT NOT EMPIRICALLY VALIDATED | heuristic probabilities; on S equal availability to the v1 surrogate |
| calibration | PARTIALLY IMPLEMENTED / BLOCKED | code tested; no per-fact reader outcomes to fit |
| dependency-aware optimization | PARTIALLY IMPLEMENTED | tree dependencies exact; group rewards and multi-hop bundles not implemented |
| representations | PARTIALLY IMPLEMENTED | self-contained and anchored forms added; tuple / timeline / multilingual forms not implemented |
| final verification and repair | IMPLEMENTED AND VERIFIED (as correctness) | bounded loop, empty output on non-convergence |
| unknown information classes | PARTIALLY IMPLEMENTED | omission reasons per fact in the report; topic-specific unknown lists not implemented |
| evidence-aware loss decomposition | NOT IMPLEMENTED | specified in the manuscript draft; needs V16 stage outputs |
| incremental updates | IMPLEMENTED BUT NOT EMPIRICALLY VALIDATED | equivalence to full rebuild property-tested with a deterministic mock extractor; not wired into `ctxport distill` |
| cost / resource accounting | PARTIALLY IMPLEMENTED | calls, characters, time, limits in L1; peak memory and money not measured |
| benchmark extension (memsynth categories) | NOT IMPLEMENTED | adversarial cases exist only as unit fixtures |
| V13/V14/V15/V16 reader runs | BLOCKED | model endpoint HTTP 500 |
| cross-family evaluation | BLOCKED | same endpoint |
| H7 | draft only | needs development reads, then owner authorization to timestamp |
| literature review | PARTIALLY IMPLEMENTED | candidates found, not yet read (RELATED_WORK.md) |
| web app exposure | NOT IMPLEMENTED | CLI only, by design while experimental |
