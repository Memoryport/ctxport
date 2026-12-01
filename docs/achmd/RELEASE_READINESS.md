# Release readiness: A-CHMD-2

Recommendation: **not ready for production default; ready for a research pull request into `research/migration-loss`
(after owner authorization) and for opt-in use as `ctxport distill --renderer achmd2` labelled experimental.**

| criterion | state | evidence |
|---|---|---|
| correctness of the stated algorithms | met | CORRECTNESS.md; `tests/test_achmd2.py` (exact = brute force; bounds; report consistency) |
| full test suite | met locally | see "Test record" below; CI on other OS / Python versions not run in this round |
| backward compatibility | met | default renderer unchanged (`legacy`); A-CHMD-1 code unchanged; store, importers, exporters, MCP untouched; web app does not expose the new renderer |
| privacy and security | partly met | SECURITY.md (code-marker redaction defect found and fixed); regex-based protections only |
| computational overhead | met for rendering | exact solver ≤ 0.5 s for 400 facts at 4,000 characters; upstream cost (V16) not measured |
| empirical evidence of benefit | **not met** | no reader results (endpoint outage); alias availability equal to A-CHMD-1 on S development questions |
| documentation | met | docs/achmd/*.md; Chinese explanation EXPLAINER-zh.md |

## Production plan (later, separate PR into `main`)

Include: `src/ctxport/achmd2/` (stdlib only), the CLI/distill flag, `tests/test_achmd2.py`, user-facing docs
(EXPLAINER, LIMITATIONS, SECURITY). Exclude: `benchmarks/migration/*` research scripts, manuscripts, data. No schema
migration is needed (A-CHMD-2 reads canonical facts and writes profile files). Keep `legacy` as default until a
confirmatory experiment (H7) supports a change. No release is published without the owners' authorization.

## Test record

* Before changes (commit 14ecd15): 450 passed.
* After changes (branch `research/achmd-v2`): **869 passed**, ruff clean (Python 3.12.13, macOS 26, Apple M1 Pro).
  `tests/test_achmd2.py`: 419 of them. Not run: other operating systems and Python 3.10/3.11 (no CI run in this round).
