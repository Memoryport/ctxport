"""Budgeted selection: grouped multiple-choice knapsack.

Problem (see docs/achmd/ARCHITECTURE.md, section 4). Facts i are partitioned into groups g (categories). Fact i has
options j with integer character cost c_ij and score s_ij = u_i * (1 - (1 + lam) * risk_ij); choosing nothing scores 0.
A group's header (cost h_g) is paid once if at least one of its facts is chosen. Maximise the total score subject to
total cost <= capacity, at most one option per fact.

`solve_exact` solves this exactly by dynamic programming over integer costs, in O(sum_i |options_i| * capacity) time:
facts are processed group by group with two arrays, F (best score for every cost, groups so far) and O (best score
when the current group's header has been paid). A fact can only be taken from O, the header is paid when O is opened
from F, and F is updated with max(F, O) when the group ends. Costs are exact (no rounding), so the result is optimal
for the stated objective; the objective itself is heuristic.

`solve_greedy` takes incremental upgrades in order of score per character (with the header charged on a group's
first fact) — fast, not optimal. `solve_ranked` reproduces CHMD's rule (rank by utility, take the full form while it
fits). `solve_bruteforce` enumerates everything and exists for tests.
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field

NEG = float("-inf")


@dataclass
class Item:
    key: str                # fact id
    group: str
    options: list           # [(cost:int, score:float, tag)]  — tag identifies the representation


@dataclass
class Solution:
    choice: dict = field(default_factory=dict)     # fact id -> tag
    score: float = 0.0
    cost: int = 0
    groups: list = field(default_factory=list)     # groups whose header is paid, in order


def _grouped(items: list, headers: dict) -> list:
    order, by = [], {}
    for it in items:
        if it.group not in by:
            by[it.group] = []
            order.append(it.group)
        by[it.group].append(it)
    return [(g, headers.get(g, 0), by[g]) for g in order]


def solve_exact(items: list, capacity: int, headers: dict) -> Solution:
    cap = max(0, int(capacity))
    F = [0.0] * (cap + 1)                        # best score with cost <= c (monotone by construction)
    trace = []                                   # per group: (g, h, took_open: bytearray, [(item, choice bytearray)])
    for g, h, its in _grouped(items, headers):
        O = [NEG] * (cap + 1)
        for c in range(h, cap + 1):
            O[c] = F[c - h]
        steps = []
        for it in its:
            ch = bytearray(cap + 1)              # 0 = keep, k = option k-1 taken
            new = O[:]
            for k, (cost, score, _tag) in enumerate(it.options, 1):
                if score <= 0 or cost > cap:
                    continue
                for c in range(cost, cap + 1):
                    v = O[c - cost]
                    if v != NEG and v + score > new[c]:
                        new[c] = v + score
                        ch[c] = k
            O = new
            steps.append((it, ch))
        took = bytearray(cap + 1)
        for c in range(cap + 1):
            if O[c] > F[c]:
                F[c] = O[c]
                took[c] = 1
        trace.append((g, h, took, steps))
    # backtrack from the full capacity (F is monotone, so F[cap] is the optimum)
    sol = Solution(score=F[cap])
    c = cap
    for g, h, took, steps in reversed(trace):
        if not took[c]:
            continue
        sol.groups.append(g)
        for it, ch in reversed(steps):
            k = ch[c]
            if k:
                cost, _score, tag = it.options[k - 1]
                sol.choice[it.key] = tag
                c -= cost
        c -= h
    sol.groups.reverse()
    sol.cost = _cost(items, headers, sol)
    return sol


def _cost(items: list, headers: dict, sol: Solution) -> int:
    total = sum(headers.get(g, 0) for g in {it.group for it in items if it.key in sol.choice})
    for it in items:
        if it.key in sol.choice:
            total += next(cost for cost, _s, tag in it.options if tag == sol.choice[it.key])
    return total


def _score(items: list, sol: Solution) -> float:
    return sum(next(s for _c, s, tag in it.options if tag == sol.choice[it.key]) for it in items if it.key in sol.choice)


def solve_greedy(items: list, capacity: int, headers: dict) -> Solution:
    """Upgrade steps along each item's efficient frontier, best score-per-character first."""
    steps = []
    for idx, it in enumerate(items):
        opts = sorted((o for o in it.options if o[1] > 0), key=lambda o: (o[0], -o[1]))
        frontier, best = [], 0.0
        for o in opts:                                   # keep options whose score rises with cost
            if o[1] > best:
                frontier.append(o)
                best = o[1]
        prev_c, prev_s = 0, 0.0
        for rank, (cost, score, tag) in enumerate(frontier):
            steps.append(((score - prev_s) / max(1, cost - prev_c), idx, rank, cost, score, tag))
            prev_c, prev_s = cost, score
    steps.sort(key=lambda s: (-s[0], s[1], s[2]))
    chosen, used, opened = {}, 0, set()
    current = {}                                       # idx -> (rank, cost, score)
    for _eff, idx, rank, cost, score, tag in steps:
        it = items[idx]
        prev = current.get(idx)
        if (prev is None and rank != 0) or (prev is not None and prev[0] != rank - 1):
            continue                                   # take frontier steps in order
        extra = cost - (prev[1] if prev else 0)
        hdr = 0 if it.group in opened else headers.get(it.group, 0)
        if used + extra + hdr > capacity:
            continue
        used += extra + hdr
        opened.add(it.group)
        current[idx] = (rank, cost, score)
        chosen[it.key] = tag
    sol = Solution(choice=chosen)
    sol.score, sol.cost = _score(items, sol), _cost(items, headers, sol)
    sol.groups = [g for g, _h, _its in _grouped(items, headers) if g in opened]
    return sol


def solve_ranked(items: list, capacity: int, headers: dict, rank: dict, tag: str = "full") -> Solution:
    """CHMD's rule: by utility rank, take the given representation while it fits."""
    chosen, used, opened = {}, 0, set()
    for it in sorted(items, key=lambda x: (-rank.get(x.key, 0.0), x.key)):
        opt = next((o for o in it.options if o[2] == tag), None)
        if opt is None:
            continue
        hdr = 0 if it.group in opened else headers.get(it.group, 0)
        if used + opt[0] + hdr > capacity:
            continue
        used += opt[0] + hdr
        opened.add(it.group)
        chosen[it.key] = tag
    sol = Solution(choice=chosen)
    sol.score, sol.cost = _score(items, sol), _cost(items, headers, sol)
    sol.groups = [g for g, _h, _its in _grouped(items, headers) if g in opened]
    return sol


def solve_bruteforce(items: list, capacity: int, headers: dict) -> Solution:
    best = Solution()
    for combo in itertools.product(*[[None] + list(range(len(it.options))) for it in items]):
        sol = Solution(choice={it.key: it.options[k][2] for it, k in zip(items, combo) if k is not None})
        if any(it.options[k][1] <= 0 for it, k in zip(items, combo) if k is not None):
            continue
        cost = _cost(items, headers, sol)
        if cost <= capacity:
            s = _score(items, sol)
            if s > best.score + 1e-12:
                sol.score, sol.cost = s, cost
                best = sol
    return best
