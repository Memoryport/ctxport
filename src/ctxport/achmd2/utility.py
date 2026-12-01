"""Utility and risk for A-CHMD-2: an expected-utility form with normalized outcome probabilities.

For fact i written in representation j, a reader that is asked about i answers correctly (C), wrongly (W) or abstains
(A); P(C|i,j) + P(W|i,j) + P(A|i,j) = 1. With q_i the chance that i is asked about and lambda the cost of a wrong
answer relative to a correct one, the expected contribution is

    E[U | i, j]    = q_i * (P(C|i,j) - lambda * P(W|i,j))
    E[U | i, omit] = q_i * (g_C - lambda * g_W)        (an omitted fact is not worth 0: readers guess)
    s_ij           = E[U | i, j] - E[U | i, omit]       (the optimizer's option score)

Because sum_i E[U | i, omit] is a constant, maximizing sum of s_ij over chosen options maximizes total expected
utility under the model. The model's assumptions: questions are about one fact; outcome probabilities depend only on
the fact and its own representation (independence); q_i is a heuristic weight. The probabilities below are
*heuristic defaults*, not calibrated; `calibrate.py` can replace them with development estimates when per-fact reader
outcomes exist. The A-CHMD-1 surrogate s = u (1 - (1 + lambda) p) is kept as estimator "v1" for comparison.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from ..achmd.utility import CATEGORY_PRIOR, HALF_LIFE_DAYS

_SPEC = re.compile(r"\d|[A-Z][a-z]+|[一-鿿]{2,}")
STATUS_WEIGHT = {"current": 1.0, "historical": 0.5, "conflict": 0.8, "plan": 0.8, "canceled": 0.3, "superseded": 0.0}


@dataclass
class OutcomeModel:
    """Heuristic outcome probabilities. `wrong_base` / `abstain_base` apply to a full line; candidates add their
    `risk` / `abstain` increments. guess_* are the outcomes when a fact is omitted."""
    wrong_base: float = 0.02
    abstain_base: float = 0.05
    guess_correct: float = 0.02
    guess_wrong: float = 0.05
    table: dict = field(default_factory=dict)     # optional calibrated {(category, kind): (pC, pW, pA)}

    def probs(self, f, cand) -> tuple:
        if (f.category, cand.kind) in self.table:
            return self.table[(f.category, cand.kind)]
        w = self.wrong_base + base_risk(f) + cand.risk
        a = self.abstain_base + cand.abstain
        w, a = min(max(w, 0.0), 1.0), min(max(a, 0.0), 1.0)
        if w + a > 1:
            s = w + a
            w, a = w / s, a / s
        return 1.0 - w - a, w, a


def base_risk(f) -> float:
    r = 0.0
    if f.subject == "unknown":
        r += 0.05
    if f.third_party_mention and f.subject == "user":
        r += 0.06
    if f.modality != "asserted":
        r += 0.04
    if f.changed:
        r += 0.02
    if f.status == "conflict":
        r += 0.10
    return r


def query_weight(f, ref: float) -> float:
    prior = CATEGORY_PRIOR.get(f.category, 0.5)
    age = (ref - f.observed_last) / 86400 if f.observed_last else 3650.0
    half = HALF_LIFE_DAYS.get(f.category, 365.0)
    stability = 0.5 + 0.5 * 0.5 ** (max(0.0, age) / half)
    evidence = min(2.0, 1.0 + 0.35 * math.log2(max(1, f.count))) * (1.5 if f.confirmed else 1.0)
    spec = 0.6 + 0.4 * min(1.0, len(_SPEC.findall(f.text)) / 3)
    modal = 0.8 if f.modality == "plan" else 1.0
    return prior * stability * evidence * spec * modal * STATUS_WEIGHT.get(f.status, 1.0)


def reference_time(facts: list) -> float:
    ts = [f.observed_last for f in facts if f.observed_last]
    return max(ts) if ts else 0.0


def score(f, cand, q: float, lam: float, estimator: str = "eu", model: OutcomeModel = None) -> tuple:
    """(option score, P(wrong)) for one candidate."""
    model = model or OutcomeModel()
    if estimator == "v1":
        p = 0.02 + base_risk(f) + cand.risk
        return q * (1 - (1 + lam) * p), p
    if estimator != "eu":
        raise ValueError(f"unknown estimator {estimator!r}")
    pc, pw, _pa = model.probs(f, cand)
    omit = model.guess_correct - lam * model.guess_wrong
    return q * ((pc - lam * pw) - omit), pw
