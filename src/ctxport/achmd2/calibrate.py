"""Calibration of outcome probabilities from development reader outcomes (simple, interpretable).

Input rows: {"category", "kind", "outcome"} with outcome in {"correct", "wrong", "abstain"}, one per (question, fact,
representation) observed on *development* data. The estimate for each (category, kind) cell is the posterior mean
under a symmetric Dirichlet prior centred on the pooled rate of that representation kind (empirical-Bayes shrinkage),
so sparse cells fall back towards the kind's average instead of over-fitting. Also: multi-class Brier score, expected
calibration error and reliability bins for P(correct).

Status: implemented and unit-tested. Not yet fitted: it needs per-fact reader outcomes (which fact was used to answer
which question in which representation); those come from the V13 reads, which are blocked by the model outage.
Never fit on H7 (confirmatory) data.
"""
from __future__ import annotations

OUTCOMES = ("correct", "wrong", "abstain")


def fit_table(rows: list, strength: float = 10.0) -> dict:
    by_kind, by_cell = {}, {}
    for r in rows:
        if r.get("outcome") not in OUTCOMES:
            raise ValueError(f"bad outcome {r.get('outcome')!r}")
        k = r["kind"]
        cell = (r["category"], k)
        by_kind.setdefault(k, [0, 0, 0])[OUTCOMES.index(r["outcome"])] += 1
        by_cell.setdefault(cell, [0, 0, 0])[OUTCOMES.index(r["outcome"])] += 1
    out = {}
    for (cat, k), n in by_cell.items():
        pool = by_kind[k]
        tot = sum(pool)
        prior = [(x + 1) / (tot + 3) for x in pool]
        m = sum(n)
        out[(cat, k)] = tuple((n[i] + strength * prior[i]) / (m + strength) for i in range(3))
    return out


def brier(preds: list, outcomes: list) -> float:
    """Mean multi-class Brier score; preds are (pC, pW, pA) tuples."""
    if len(preds) != len(outcomes) or not preds:
        raise ValueError("need equal, non-empty lists")
    s = 0.0
    for p, o in zip(preds, outcomes):
        y = [1.0 if OUTCOMES[i] == o else 0.0 for i in range(3)]
        s += sum((p[i] - y[i]) ** 2 for i in range(3))
    return s / len(preds)


def reliability(p_correct: list, correct: list, bins: int = 10) -> list:
    """[(bin_low, bin_high, n, mean_predicted, observed_rate)] for non-empty bins."""
    out = []
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        idx = [i for i, p in enumerate(p_correct) if (lo <= p < hi) or (b == bins - 1 and p == 1.0)]
        if idx:
            out.append((lo, hi, len(idx), sum(p_correct[i] for i in idx) / len(idx),
                        sum(1.0 for i in idx if correct[i]) / len(idx)))
    return out


def ece(p_correct: list, correct: list, bins: int = 10) -> float:
    n = len(p_correct)
    return sum(k / n * abs(m - o) for _lo, _hi, k, m, o in reliability(p_correct, correct, bins)) if n else 0.0
