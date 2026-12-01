# A-CHMD-1: implemented, not implemented, blocked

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
