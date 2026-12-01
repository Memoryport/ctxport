"""Query-independent utility and risk estimates for facts.

No test question, gold answer or evaluation result is used here: every feature is computed from the fact itself
(category, mention count, observation dates, confirmation, wording). The numbers are heuristic weights, not calibrated
probabilities.

Estimators (Config.utility):
  legacy   CHMD's importance: sqrt(count) * (2 if confirmed) / (1 + age_days/180)
  uniform  1 for every fact
  multi    category prior * stability-aware recency * evidence * specificity * modality factor
  risk     multi, with the risk model used by the optimizer (same values; the optimizer applies lambda)

All age computations use Config.reference_time (default: the newest observation among the facts), so a re-run on
another day gives the same selection (CHMD's importance used wall-clock time).
"""
from __future__ import annotations

import math
from typing import Optional

from .schema import Fact, specificity

# prior chance that a fact of this category is asked about later (heuristic, from the category's role in a profile)
CATEGORY_PRIOR = {"identity": 1.0, "work": 0.9, "study": 0.9, "preference": 0.85, "project": 0.8, "tooling": 0.7,
                  "goal": 0.6, "constraint": 0.7, "general": 0.5}
# half-life of usefulness in days: stable personal facts decay slowly, project status quickly
HALF_LIFE_DAYS = {"identity": 3650.0, "study": 1825.0, "work": 730.0, "preference": 730.0, "constraint": 730.0,
                  "tooling": 365.0, "project": 180.0, "goal": 180.0, "general": 365.0}


def reference_time(facts: list) -> float:
    ts = [f.observed_last for f in facts if f.observed_last]
    return max(ts) if ts else 0.0


def legacy(f: Fact, ref: float) -> float:
    age = (ref - f.observed_last) / 86400 if f.observed_last else 3650.0
    return math.sqrt(max(1, f.count)) * (2.0 if f.confirmed else 1.0) / (1 + max(0.0, age) / 180)


def multi(f: Fact, ref: float) -> float:
    prior = CATEGORY_PRIOR.get(f.category, 0.5)
    age = (ref - f.observed_last) / 86400 if f.observed_last else 3650.0
    half = HALF_LIFE_DAYS.get(f.category, 365.0)
    stability = 0.5 + 0.5 * 0.5 ** (max(0.0, age) / half)          # never below 0.5: old facts still matter
    evidence = min(2.0, 1.0 + 0.35 * math.log2(max(1, f.count)))     # diminishing returns on repetition
    if f.confirmed:
        evidence *= 1.5
    spec = 0.6 + 0.4 * min(1.0, specificity(f.text) / 3)             # names, numbers, places make a fact answerable
    modal = {"asserted": 1.0, "plan": 0.8, "hypothetical": 0.3}[f.modality]
    return prior * stability * evidence * spec * modal


def uniform(f: Fact, ref: float) -> float:
    return 1.0


ESTIMATORS = {"legacy": legacy, "uniform": uniform, "multi": multi, "risk": multi}


def utilities(facts: list, name: str = "multi", ref: Optional[float] = None) -> dict:
    est = ESTIMATORS[name]
    r = reference_time(facts) if ref is None else ref
    return {f.id: est(f, r) for f in facts}


def base_risk(f: Fact) -> float:
    """Probability-like weight that a reader misuses this fact even in its full form (heuristic)."""
    r = 0.02
    if f.subject == "unknown":
        r += 0.05
    if f.third_party_mention and f.subject == "user":
        r += 0.06            # "the user's neighbour has a parrot" parsed as user-subject sentence about someone else
    if f.modality != "asserted":
        r += 0.04
    if f.changed:
        r += 0.02
    return min(r, 0.5)
