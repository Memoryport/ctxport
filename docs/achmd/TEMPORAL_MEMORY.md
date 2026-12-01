# Temporal memory in A-CHMD-2

Code: `src/ctxport/achmd2/temporal.py`; fields on `achmd2.facts.Fact` and `achmd2.claims.Claim`.

## Fields

| field | meaning | source |
|---|---|---|
| observed_first / observed_last | first / last message time that states the fact | message timestamps |
| tense | current / past / future / unspecified | extractor (claims), else wording |
| time | explicit time expression ("since 2023", "last May") | extractor only; never inferred |
| status | current, historical, superseded, conflict, plan, canceled | `temporal.resolve` |
| status_reason | the rule that set the status | `temporal.resolve` |

`valid_from` / `valid_to` are **not** filled from observation times: a message on 2026-11-02 saying "I moved to Toronto"
does not say the move happened on that day. An explicit `time` expression is kept as text; normalizing it to dates is
future work. `temporal_confidence` is not a number in this version: the status reason is the explanation.

## Rules

1. Historical: tense "past", or past wording (used to, when I lived, formerly, years ago, 以前, 曾经 …) without a present
   or change marker. A historical fact never replaces a current value.
2. Plans are "plan"; with a cancellation cue (canceled, decided not to, 取消) "canceled".
3. Single-valued slots (lives_in, works_as, works_at, studied_at, name, age) per entity: if two current facts disagree,
   the newest supersedes the others only if it carries a change or correction cue (moved, now, switched, actually, 搬到,
   其实 …); otherwise all are "conflict". Multi-valued predicates never supersede.
4. Superseded and conflicting facts stay in the memory (questions about a previous value need them), but only in their
   dated full form and with a lower weight (0.4 and 0.8).

Example (the directive's): September "I live in Waterloo", November "When I lived in Shanghai…" → Waterloo current,
Shanghai historical (`test_temporal`).

## Development history (S development questions only)

* dev1 (commit b299184) dropped superseded facts and treated "previously" as past. On the 194 S development value
  questions this lowered alias availability at 4,000 characters from 42.7 % (no temporal step) to 41.8 %: the dropped
  "moved from Wellington to Dublin" fact was the only one carrying the previous city, and "likes croissants…, previously
  also liked…" was down-weighted as historical.
* dev2 (commit 18adbfb) keeps superseded facts in dated form and treats "previously"/change markers as change
  statements: availability at 4,000 equals the no-temporal ablation (42.7 %). At 1,400 the temporal step still costs
  0.3 points and raises the trap-only rate from 7.1 % to 8.2 % (older values now kept). Whether readers answer current
  versus previous questions better with the status rules is not measured (reader runs blocked).

## Not implemented

Normalization of time expressions to intervals; bi-temporal storage (Zep-style) of valid time versus transaction time;
evaluation of current-value versus historical-value accuracy with readers (question types `update_current` /
`update_previous` exist in memsynth and are the planned measure).
