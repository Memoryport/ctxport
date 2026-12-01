"""Budgeted selection with nested set-up costs (tree-structured dependencies), A-CHMD-2.

Problem. A forest of *nodes* (category headers, entity anchors such as "The user's sister Iris:"); node v has set-up
cost h_v >= 0 and set-up score a_v (0 for a header, the anchor fact's value for an anchor). Items (facts) hang under
exactly one node and have options j with integer cost c_ij >= 1 and score s_ij. Choose at most one option per item and
a set of active nodes so that

    an item can be chosen only if its node is active,       x_ij <= y_v           (dependency  x_B <= x_A)
    a node can be active only if its parent is active,      y_v  <= y_parent(v)
    sum_v h_v y_v + sum_ij c_ij x_ij <= C,

maximising sum_v a_v y_v + sum_ij s_ij x_ij. With one level of nodes (category headers, a_v = 0) this is A-CHMD-1's
grouped multiple-choice knapsack.

Exact algorithm (`solve_exact`). Depth-first over the forest with one array per open node: entering v shifts the
incoming array by h_v and adds a_v (O_v[c] = A[c - h_v] + a_v), every item of v is a multiple-choice knapsack step on
O_v, every child is processed recursively starting from O_v, and leaving v returns max(A, O_v) elementwise. Each
array entry is the best objective over the processed part with total cost <= c, so the result is optimal for the
stated objective (proof in docs/achmd/OPTIMIZATION.md). Time O((sum_i |options_i| + #nodes) * C), memory O(same) for
backtracking. Arbitrary DAG dependencies (a fact needing two anchors) are *not* supported by this recurrence and are
rejected by validation.

Ties: strict improvement is required to change a cell, items and children are processed in input order, so the
solution is deterministic and prefers not taking an option when scores tie.

`solve_greedy` is an approximation (no guarantee): it walks each item's upper concave frontier with a priority
queue, so a later, more efficient step is never skipped forever because an earlier step had not been taken yet (the
A-CHMD-1 greedy skipped such steps permanently).
"""
from __future__ import annotations

import heapq
import itertools
import math
from dataclasses import dataclass, field
from typing import Optional

NEG = float("-inf")
ROOT = ""
SOLVERS = ("exact", "greedy", "ranked")


@dataclass(frozen=True)
class Option:
    tag: str
    cost: int
    score: float
    needs_node: bool = True     # False: the option is also allowed when the item's node is inactive (it then needs
                                # only the node's parent), e.g. a self-contained line of a fact that could also be
                                # written under its entity anchor


@dataclass
class Item:
    key: str
    node: str                  # "" = root (no set-up cost)
    options: list              # [Option]


@dataclass
class Node:
    id: str
    parent: str = ROOT
    cost: int = 0
    score: float = 0.0


@dataclass
class Solution:
    choice: dict = field(default_factory=dict)      # item key -> option tag
    nodes: list = field(default_factory=list)       # active node ids
    score: float = 0.0
    cost: int = 0


class InputError(ValueError):
    pass


def validate(items: list, nodes: list, capacity) -> None:
    if isinstance(capacity, bool) or not isinstance(capacity, int):
        raise InputError("capacity must be an int")
    if capacity < 0:
        raise InputError("capacity must be >= 0")
    ids = set()
    for n in nodes:
        if not n.id or n.id in ids:
            raise InputError(f"node id empty or repeated: {n.id!r}")
        ids.add(n.id)
        if isinstance(n.cost, bool) or not isinstance(n.cost, int) or n.cost < 0:
            raise InputError(f"node {n.id}: cost must be an int >= 0")
        if not math.isfinite(n.score):
            raise InputError(f"node {n.id}: score must be finite")
    for n in nodes:
        if n.parent != ROOT and n.parent not in ids:
            raise InputError(f"node {n.id}: unknown parent {n.parent!r}")
        seen, p = {n.id}, n.parent
        while p != ROOT:
            if p in seen:
                raise InputError(f"node {n.id}: cycle")
            seen.add(p)
            p = next(x.parent for x in nodes if x.id == p)
    keys = set()
    for it in items:
        if not it.key or it.key in keys:
            raise InputError(f"item key empty or repeated: {it.key!r}")
        keys.add(it.key)
        if it.node != ROOT and it.node not in ids:
            raise InputError(f"item {it.key}: unknown node {it.node!r}")
        if len(it.options) > 254:
            raise InputError(f"item {it.key}: more than 254 options")
        tags = set()
        for o in it.options:
            if isinstance(o.cost, bool) or not isinstance(o.cost, int) or o.cost < 1:
                raise InputError(f"item {it.key}: option cost must be an int >= 1")
            if not math.isfinite(o.score):
                raise InputError(f"item {it.key}: option score must be finite")
            if o.tag in tags:
                raise InputError(f"item {it.key}: repeated option tag {o.tag!r}")
            tags.add(o.tag)


def _tree(items: list, nodes: list):
    kids = {ROOT: []}
    for n in nodes:
        kids.setdefault(n.id, [])
    for n in nodes:
        kids[n.parent].append(n)
    its = {ROOT: []}
    for n in nodes:
        its[n.id] = []
    for it in items:
        its[it.node].append(it)
    return kids, its


def solve_exact(items: list, capacity: int, nodes: Optional[list] = None) -> Solution:
    nodes = nodes or []
    validate(items, nodes, capacity)
    cap = capacity
    kids, its = _tree(items, nodes)
    trace = {}                                   # node id -> (took bytearray, [(item, choice bytearray)])

    def items_step(arr: list, node_items: list) -> tuple:
        steps = []
        for it in node_items:
            ch = bytearray(cap + 1)
            new = arr[:]
            for k, o in enumerate(it.options, 1):
                if o.score <= 0 or o.cost > cap:
                    continue
                for c in range(o.cost, cap + 1):
                    v = arr[c - o.cost]
                    if v != NEG and v + o.score > new[c]:
                        new[c] = v + o.score
                        ch[c] = k
            arr = new
            steps.append((it, ch))
        return arr, steps

    def run(node: Node, inc: list) -> list:
        free_items = [Item(it.key, it.node, [o for o in it.options if not o.needs_node]) for it in its[node.id]]
        if any(it.options for it in free_items):
            off, off_steps = items_step(inc, free_items)
        else:
            off, off_steps = inc, []
        O = [NEG] * (cap + 1)
        for c in range(node.cost, cap + 1):
            if inc[c - node.cost] != NEG:
                O[c] = inc[c - node.cost] + node.score
        O, steps = items_step(O, its[node.id])
        child_marks = []
        for ch in kids[node.id]:
            O = run(ch, O)
            child_marks.append(ch.id)
        took = bytearray(cap + 1)
        out = off[:]
        for c in range(cap + 1):
            if O[c] > out[c]:
                out[c] = O[c]
                took[c] = 1
        trace[node.id] = (took, steps, child_marks, off_steps)
        return out

    F = [0.0] * (cap + 1)
    F, root_steps = items_step(F, its[ROOT])
    root_children = []
    for ch in kids[ROOT]:
        F = run(ch, F)
        root_children.append(ch.id)
    sol = Solution(score=F[cap])
    by_id = {n.id: n for n in nodes}

    def back(steps: list, child_ids: list, c: int) -> int:
        for cid in reversed(child_ids):
            took, csteps, cchildren, off_steps = trace[cid]
            if took[c]:
                sol.nodes.append(cid)
                c = back(csteps, cchildren, c)
                c -= by_id[cid].cost
            else:
                c = back(off_steps, [], c)
        for it, ch in reversed(steps):
            k = ch[c]
            if k:
                o = it.options[k - 1]
                sol.choice[it.key] = o.tag
                c -= o.cost
        return c

    back(root_steps, root_children, cap)
    sol.nodes.reverse()
    sol.cost = cost_of(items, nodes, sol)
    return sol


def cost_of(items: list, nodes: list, sol: Solution) -> int:
    by = {n.id: n for n in nodes}
    total = sum(by[v].cost for v in sol.nodes)
    for it in items:
        if it.key in sol.choice:
            total += next(o.cost for o in it.options if o.tag == sol.choice[it.key])
    return total


def score_of(items: list, nodes: list, sol: Solution) -> float:
    by = {n.id: n for n in nodes}
    s = sum(by[v].score for v in sol.nodes)
    for it in items:
        if it.key in sol.choice:
            s += next(o.score for o in it.options if o.tag == sol.choice[it.key])
    return s


def feasible(items: list, nodes: list, sol: Solution, capacity: int) -> bool:
    by = {n.id: n for n in nodes}
    active = set(sol.nodes)
    if any(by[v].parent != ROOT and by[v].parent not in active for v in active):
        return False
    for it in items:
        if it.key not in sol.choice or it.node == ROOT:
            continue
        o = next(o for o in it.options if o.tag == sol.choice[it.key])
        need = it.node if o.needs_node else by[it.node].parent
        if need != ROOT and need not in active:
            return False
    return cost_of(items, nodes, sol) <= capacity


def _chain(node_id: str, by: dict, active: set) -> list:
    out = []
    while node_id != ROOT and node_id not in active:
        out.append(node_id)
        node_id = by[node_id].parent
    return out


def solve_greedy(items: list, capacity: int, nodes: Optional[list] = None) -> Solution:
    """Approximation: best (score gain + inactive ancestors' scores) per (cost + ancestors' costs) first."""
    nodes = nodes or []
    validate(items, nodes, capacity)
    by = {n.id: n for n in nodes}
    hull = []
    for it in items:
        pts = [(0, 0.0, None)]
        for o in sorted((o for o in it.options if o.score > 0), key=lambda o: (o.cost, -o.score, o.tag)):
            if o.score <= pts[-1][1]:
                continue
            while len(pts) >= 2:              # upper concave hull: drop points below the chord
                (c1, s1, _), (c2, s2, _) = pts[-2], pts[-1]
                if (s2 - s1) * (o.cost - c1) <= (o.score - s1) * (c2 - c1):
                    pts.pop()
                else:
                    break
            pts.append((o.cost, o.score, o))
        hull.append(pts)
    active, used, pos = set(), 0, [0] * len(items)
    choice = {}
    heap, tick = [], itertools.count()

    def push(i: int):
        p = pos[i]
        if p + 1 < len(hull[i]):
            c0, s0, _ = hull[i][p]
            c1, s1, _ = hull[i][p + 1]
            heapq.heappush(heap, (-(s1 - s0) / (c1 - c0), i, next(tick)))

    for i in range(len(items)):
        push(i)
    while heap:
        _e, i, _t = heapq.heappop(heap)
        it = items[i]
        c0, s0, prev = hull[i][pos[i]]
        c1, s1, opt = hull[i][pos[i] + 1]
        tag = opt.tag
        need = it.node if opt.needs_node else (by[it.node].parent if it.node != ROOT else ROOT)
        chain = _chain(need, by, active)
        extra = c1 - c0 + sum(by[v].cost for v in chain)
        if used + extra > capacity:
            continue                                  # this item stops here; others continue
        used += extra
        active.update(chain)
        pos[i] += 1
        choice[it.key] = tag
        push(i)
    sol = Solution(choice=choice, nodes=[n.id for n in nodes if n.id in active])
    sol.score, sol.cost = score_of(items, nodes, sol), cost_of(items, nodes, sol)
    return sol


def solve_ranked(items: list, capacity: int, nodes: Optional[list] = None, rank: Optional[dict] = None,
                 tag: str = "full") -> Solution:
    """CHMD's rule, kept as a baseline: by rank, take the `tag` option while it fits."""
    nodes = nodes or []
    validate(items, nodes, capacity)
    rank = rank or {}
    by = {n.id: n for n in nodes}
    active, used, choice = set(), 0, {}
    for it in sorted(items, key=lambda x: (-rank.get(x.key, 0.0), x.key)):
        o = next((o for o in it.options if o.tag == tag), None)
        if o is None:
            continue
        need = it.node if o.needs_node else (by[it.node].parent if it.node != ROOT else ROOT)
        chain = _chain(need, by, active)
        extra = o.cost + sum(by[v].cost for v in chain)
        if used + extra > capacity:
            continue
        used += extra
        active.update(chain)
        choice[it.key] = tag
    sol = Solution(choice=choice, nodes=[n.id for n in nodes if n.id in active])
    sol.score, sol.cost = score_of(items, nodes, sol), cost_of(items, nodes, sol)
    return sol


def solve(name: str, items: list, capacity: int, nodes: Optional[list] = None, rank: Optional[dict] = None):
    if name == "exact":
        return solve_exact(items, capacity, nodes)
    if name == "greedy":
        return solve_greedy(items, capacity, nodes)
    if name == "ranked":
        return solve_ranked(items, capacity, nodes, rank)
    raise InputError(f"unknown solver {name!r}; expected one of {SOLVERS}")


def solve_bruteforce(items: list, capacity: int, nodes: Optional[list] = None) -> Solution:
    """Enumerates every option choice and node activation (tests only)."""
    nodes = nodes or []
    validate(items, nodes, capacity)
    best = Solution()
    for acts in itertools.product((0, 1), repeat=len(nodes)):
        act = [n.id for n, a in zip(nodes, acts) if a]
        for combo in itertools.product(*[[None] + list(range(len(it.options))) for it in items]):
            sol = Solution(choice={it.key: it.options[k].tag for it, k in zip(items, combo) if k is not None},
                           nodes=act)
            if not feasible(items, nodes, sol, capacity):
                continue
            s = score_of(items, nodes, sol)
            if s > best.score + 1e-9:
                sol.score, sol.cost = s, cost_of(items, nodes, sol)
                best = sol
    return best
