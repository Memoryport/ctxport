"""A-CHMD end to end: canonical facts + budget -> memory text + diagnostics (deterministic, no model calls)."""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Optional

from . import optimize as O
from .represent import options
from .schema import from_canonical, validate
from .serialize import ABSTAIN_LINE, HEADER, header_cost, render
from .utility import base_risk, utilities
from .verify import check_line, check_text

ALGORITHM_VERSION = "achmd-1"
CATEGORY_ORDER = ("identity", "work", "study", "preference", "project", "tooling", "goal", "constraint", "general")


@dataclass
class Config:
    utility: str = "multi"          # legacy | uniform | multi | risk
    solver: str = "exact"           # exact | greedy | ranked
    lam: float = 1.0                # penalty weight on risk (U = correct - lam * wrong)
    reps: str = "all"               # all | full | no-compact
    layout: str = "grouped"         # grouped (category headers) | flat (CHMD list order, no headers)
    header: bool = True             # "About the user (each line is about the user unless another person is named):"
    unknown: str = "none"           # none | abstain ("If something is not stated here, it is unknown.")
    reference_time: Optional[float] = None
    exclude_ids: tuple = ()         # facts removed by user or privacy policy

    def digest(self) -> str:
        return hashlib.sha256(json.dumps(asdict(self), sort_keys=True, default=str).encode()).hexdigest()[:12]


@dataclass
class Report:
    algorithm: str = ALGORITHM_VERSION
    config: dict = field(default_factory=dict)
    config_hash: str = ""
    facts_in: int = 0
    facts_eligible: int = 0
    facts_chosen: int = 0
    representations: dict = field(default_factory=dict)
    groups: list = field(default_factory=list)
    chars: int = 0
    budget: int = 0
    objective: float = 0.0
    repaired: dict = field(default_factory=dict)
    issues: list = field(default_factory=list)
    chosen_ids: list = field(default_factory=list)


def _allowed(kind: str, reps: str) -> bool:
    return reps == "all" or (reps == "full" and kind == "full") or (reps == "no-compact" and kind in ("full", "plain"))


def build(canon: list, budget: int, cfg: Optional[Config] = None) -> tuple:
    cfg = cfg or Config()
    rep = Report(config=asdict(cfg), config_hash=cfg.digest(), budget=int(budget), facts_in=len(canon))
    facts = [from_canonical(c) for c in canon]
    excluded = set(cfg.exclude_ids)
    facts = [f for f in facts if f.id not in excluded and f.privacy == "ok" and not validate(f)]
    rep.facts_eligible = len(facts)
    header = HEADER if cfg.header else ""
    footer = ABSTAIN_LINE if cfg.unknown == "abstain" else ""
    fixed = (len(header) + 1 if header else 0) + (len(footer) + 1 if footer else 0)
    capacity = int(budget) - fixed + 1          # the last line has no trailing newline
    if capacity <= 0 or not facts:
        text = "\n".join(x for x in (header, footer) if x) if fixed - 1 <= budget else ""
        rep.chars = len(text)
        return text, rep
    u = utilities(facts, cfg.utility, cfg.reference_time)
    by_id = {f.id: f for f in facts}
    opts = {f.id: [o for o in options(f) if _allowed(o.kind, cfg.reps)] for f in facts}
    items = []
    for f in sorted(facts, key=lambda x: (CATEGORY_ORDER.index(x.category) if x.category in CATEGORY_ORDER else 99,
                                          x.id)):
        b = base_risk(f)
        group = f.category if cfg.layout == "grouped" else "all"
        cand = [(o.cost, u[f.id] * (1 - (1 + cfg.lam) * (b + o.risk)), o.kind) for o in opts[f.id]]
        items.append(O.Item(f.id, group, cand))
    headers = {g: header_cost(g) for g in CATEGORY_ORDER} if cfg.layout == "grouped" else {}
    if cfg.solver == "exact":
        sol = O.solve_exact(items, capacity, headers)
    elif cfg.solver == "greedy":
        sol = O.solve_greedy(items, capacity, headers)
    else:
        sol = O.solve_ranked(items, capacity, headers, u, tag="full")
    rep.objective = sol.score

    # assemble, verify, repair (once)
    line_of = {fid: next(o for o in opts[fid] if o.kind == kind).text for fid, kind in sol.choice.items()}
    repaired = Counter()
    for fid in list(line_of):
        problems = check_line(by_id[fid], line_of[fid])
        if not problems:
            continue
        if set(problems) <= {"attribution", "polarity"}:
            full = opts[fid][0].text if opts[fid] and opts[fid][0].kind == "full" else None
            if full and not check_line(by_id[fid], full):
                line_of[fid] = full
                repaired["to_full"] += 1
                continue
        del line_of[fid]
        repaired["dropped:" + ",".join(problems)] += 1

    def text_for(lines: dict) -> str:
        if cfg.layout == "grouped":
            blocks = []
            for g in CATEGORY_ORDER:
                ids = [fid for fid in lines if by_id[fid].category == g]
                ids.sort(key=lambda i: (by_id[i].observed_last or 0, i))
                blocks.append((g, [lines[i] for i in ids]))
            body = render(blocks)
        else:
            ids = sorted(lines, key=lambda i: (CATEGORY_ORDER.index(by_id[i].category)
                                               if by_id[i].category in CATEGORY_ORDER else 99,
                                               by_id[i].observed_last or 0, i))
            body = "\n".join(lines[i] for i in ids)
        return "\n".join(x for x in (header, body, footer) if x)

    text = text_for(line_of)
    while len(text) > budget and line_of:            # repair to a longer form can overflow: drop the weakest line
        weakest = min(line_of, key=lambda i: (u[i], i))
        del line_of[weakest]
        repaired["dropped:overflow"] += 1
        text = text_for(line_of)
    rep.issues = check_text(text, budget)
    rep.repaired = dict(repaired)
    rep.facts_chosen = len(line_of)
    rep.chosen_ids = sorted(line_of)
    rep.representations = dict(Counter(sol.choice[i] if line_of[i] != opts[i][0].text else "full" for i in line_of))
    rep.groups = [g for g in CATEGORY_ORDER if any(by_id[i].category == g for i in line_of)]
    rep.chars = len(text)
    return text, rep
