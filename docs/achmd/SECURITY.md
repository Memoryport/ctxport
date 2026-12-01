# Privacy and security review (A-CHMD-2 data path)

| stage | data | protection | test / evidence | gap |
|---|---|---|---|---|
| import | raw histories in the local SQLite store | private dir 0700, files 0600 (`store.ensure_private_dir`, `private_write_text`) | existing store tests | — |
| L0 | chunks sent to the extractor | `redact()` on user prose, code markers, lifted comments, assistant glimpses and confirmed replies before any remote call | `test_preprocess_code_comments_secrets_and_bad_args` (found and fixed: code markers were not redacted in the first A-CHMD-2 draft) | regex redaction only; misses unusual secret formats |
| L1 prompt | conversation text | declared data in the system prompt; reply parsed as JSON, validated field by field, never executed | `test_extract_modes_and_stop_rules` (malformed replies) | prompt injection can still bias *what* the model extracts; evidence anchors limit what becomes trusted |
| L1 output | claims | `is_sensitive` on text, who, object, predicate, change, time → REJECTED; raw reply kept only redacted | `test_claim_not_a_dict_privacy_and_never_raises` | health/sexual/criminal categories rely on the extractor's instruction plus `is_sensitive` patterns |
| caches | per-chunk claims (`incremental.Index`), benchmark caches | content-addressed; deleted conversations purge every derived entry | `test_incremental_deletion_purges_and_reuses`, `test_incremental_equals_full_rebuild` | benchmark caches of *synthetic* data use default permissions |
| render | memory text | injection pattern check and secret check per candidate and on the final text; privacy-excluded and user-excluded facts never selected | `test_pipeline_budget_and_report`, `test_pipeline_anchor_exclusion_and_temporal` | regex injection check is not a complete defense |
| export | profile files, `profile.achmd2-report.json` | private dir; report holds fact ids and reasons | `test_run_with_achmd2_renderer_writes_report` | the report is as sensitive as the profile |
| external services | copies already pasted into other assistants | none possible from ctxport | — | deletion there must be done by the user in that service |

Remote processing: model calls happen only through the user's configured extractor (`ctxport distill` with a model, or
benchmark runs with explicit `--extractor`). No telemetry. No real-user history was processed in this round; all
experiments use synthetic personas. Commits were checked for keys, e-mail addresses and private paths before each
commit (`git diff --cached | grep` for key patterns).
