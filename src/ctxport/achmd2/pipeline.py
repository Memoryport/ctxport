"""A-CHMD-2 renderer: validate candidates, optimize, serialize, verify the final text, re-optimize on failure.

    facts -> eligibility (privacy, evidence state, temporal status) -> entities -> candidates
    -> candidate checks (semantic + attribution/polarity/injection/secret)   [invalid candidates never reach the solver]
    -> exact costs -> option scores -> solver (tree DP with header and entity-anchor set-up costs)
    -> serialization -> final verification of the complete text
    -> on failure: ban the failing candidates, re-optimize (at most `max_reopt` rounds), else omit the facts

The reported objective is recomputed from the final solution, and every reported line cost is the length of the line
actually emitted, so the report always describes the exported text (tests check this). "Optimal" means optimal for
the stated surrogate objective over the candidates that passed the checks; it says nothing about real answer quality.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Optional

from ..achmd.serialize import ABSTAIN_LINE, GROUP_LABELS, HEADER
from ..achmd.verify import _INJECTION
from ..redact import redact
from . import optimize as O
from .claims import TRUSTED
from .entities import USER, Registry
from .facts import from_canon, from_legacy
from .represent import candidates
from .semantic import check as semantic_check
from .temporal import resolve
from .utility import OutcomeModel, query_weight, reference_time, score

ALGORITHM_VERSION = "achmd-2.dev2"   # dev1 = commit b299184 (temporal rule revised on S dev questions)
CATEGORY_ORDER = ("identity", "work", "study", "preference", "project", "tooling", "goal", "constraint", "general")
HEADER_SELF = "About the user:"


@dataclass
class Config:
    estimator: str = "eu"            # eu (expected utility) | v1 (A-CHMD-1 surrogate)
    lam: float = 1.0
    solver: str = "exact"            # exact | greedy | ranked
    header: bool = True              # True: A-CHMD-1 header and header-dependent forms allowed
    layout: str = "grouped"          # grouped | flat
    entities: bool = True            # entity anchors as set-up nodes
    temporal: bool = True            # temporal status resolution
    semantic: bool = True            # semantic candidate checks before optimization
    kinds: tuple = ("full", "plain", "self", "compact", "tight", "anchored")
    unknown: str = "none"            # none | abstain
    include_history: bool = True     # render historical and superseded facts (full, dated form only)
    max_reopt: int = 5
    reference_time: Optional[float] = None
    exclude_ids: tuple = ()

    def validate(self):
        if self.lam < 0:
            raise ValueError("lam must be >= 0")
        if self.solver not in O.SOLVERS:
            raise ValueError(f"unknown solver {self.solver!r}")
        if self.estimator not in ("eu", "v1"):
            raise ValueError(f"unknown estimator {self.estimator!r}")
        if self.layout not in ("grouped", "flat") or self.unknown not in ("none", "abstain"):
            raise ValueError("bad layout or unknown policy")
        if self.max_reopt < 0:
            raise ValueError("max_reopt must be >= 0")

    def digest(self) -> str:
        return hashlib.sha256(json.dumps(asdict(self), sort_keys=True, default=str).encode()).hexdigest()[:12]


@dataclass
class Report:
    algorithm: str = ALGORITHM_VERSION
    config_hash: str = ""
    budget: int = 0
    chars: int = 0
    facts_in: int = 0
    facts_eligible: int = 0
    omitted: dict = field(default_factory=dict)          # fact id -> reason
    temporal: dict = field(default_factory=dict)
    entities: dict = field(default_factory=dict)
    candidates: int = 0
    rejected: dict = field(default_factory=dict)          # candidate id -> issues (before optimization)
    banned: dict = field(default_factory=dict)            # candidate id -> issues (final verification)
    reoptimizations: int = 0
    initial_objective: Optional[float] = None
    objective: float = 0.0
    selected: list = field(default_factory=list)          # [{"candidate", "cost", "score", "p_wrong"}]
    anchors: list = field(default_factory=list)
    expected_utility: float = 0.0
    expected_wrong: float = 0.0
    budget_used: float = 0.0
    issues: list = field(default_factory=list)


def _to_facts(rows: list) -> list:
    out = []
    for r in rows:
        f = from_canon(r) if ("predicate" in r and "state" in r) else from_legacy(r)
        out.append((r, f))
    return out


def build(rows: list, budget: int, cfg: Optional[Config] = None, entail=None) -> tuple:
    cfg = cfg or Config()
    cfg.validate()
    if isinstance(budget, bool) or not isinstance(budget, int) or budget < 0:
        raise ValueError("budget must be an int >= 0")
    rep = Report(config_hash=cfg.digest(), budget=budget, facts_in=len(rows))
    facts = []
    excluded = set(cfg.exclude_ids)
    for r, f in _to_facts(rows):
        fid = str(r.get("id") or "")
        if f is None:
            rep.omitted[fid] = "not renderable (invalid, hypothetical or untrusted modality)"
        elif f.id in excluded:
            rep.omitted[fid] = "excluded by user"
        elif f.privacy != "ok":
            rep.omitted[fid] = "privacy"
        elif f.origin == "claim" and f.evidence_state not in TRUSTED:
            rep.omitted[fid] = f"evidence {f.evidence_state}"
        else:
            facts.append(f)
    reg = Registry().build(facts)
    rep.entities = reg.summary()
    if cfg.temporal:
        rep.temporal = resolve(facts)
    kept = []
    for f in facts:
        if f.status in ("historical", "superseded") and not cfg.include_history:
            rep.omitted[f.id] = f"temporal: {f.status} ({f.status_reason})"
        else:
            kept.append(f)
    facts = kept
    rep.facts_eligible = len(facts)
    by_id = {f.id: f for f in facts}

    header = (HEADER if cfg.header else HEADER_SELF)
    footer = ABSTAIN_LINE if cfg.unknown == "abstain" else ""
    fixed = len(header) + 1 + (len(footer) + 1 if footer else 0)
    capacity = budget - fixed + 1
    if capacity <= 0 or not facts:
        text = "\n".join(x for x in (header, footer) if x) if fixed - 1 <= budget else ""
        rep.chars = len(text)
        for f in facts:
            rep.omitted.setdefault(f.id, "no capacity")
        return text, rep

    # entities with >= 2 eligible facts about another person get an anchor node
    ent_count = Counter(f.entity for f in facts if f.entity and f.entity != USER and f.subject == "other")
    anchor_ent = {e for e, n in ent_count.items() if n >= 2} if cfg.entities else set()
    ref = reference_time(facts) if cfg.reference_time is None else cfg.reference_time
    model = OutcomeModel()
    cands, scores = {}, {}
    for f in facts:
        label = reg.label(f.entity) if f.entity in anchor_ent else None
        cs = [c for c in candidates(f, cfg.header, label) if c.kind in cfg.kinds]
        good = []
        for c in cs:
            issues = _candidate_issues(f, c, label, cfg, entail)
            if issues:
                rep.rejected[c.id] = issues
            else:
                good.append(c)
        cands[f.id] = good
        q = query_weight(f, ref)
        scores[f.id] = {c.kind: score(f, c, q, cfg.lam, cfg.estimator, model) for c in good}
        rep.candidates += len(cs)

    def group_of(f) -> str:
        return f.category if (cfg.layout == "grouped" and f.category in CATEGORY_ORDER) else "all"

    def anchor_line(e: str) -> str:
        return f"- {reg.label(e)}:"

    banned = set()

    def solve() -> tuple:
        nodes, items = [], []
        groups_used = []
        for f in sorted(facts, key=lambda x: (CATEGORY_ORDER.index(x.category) if x.category in CATEGORY_ORDER
                                              else 99, x.id)):
            g = group_of(f)
            if cfg.layout == "grouped" and g not in groups_used:
                groups_used.append(g)
                nodes.append(O.Node("g:" + g, O.ROOT, len(_group_header(g)) + 1, 0.0))
        anchors_in = {}
        for f in facts:
            if f.entity in anchor_ent:
                g = group_of(f)
                key = f"a:{g}:{f.entity}"
                if key not in anchors_in:
                    anchors_in[key] = O.Node(key, ("g:" + g) if cfg.layout == "grouped" else O.ROOT,
                                             len(anchor_line(f.entity)) + 1, 0.0)
        nodes += list(anchors_in.values())
        for f in sorted(facts, key=lambda x: x.id):
            g = group_of(f)
            base = ("g:" + g) if cfg.layout == "grouped" else O.ROOT
            ok = [c for c in cands[f.id] if c.id not in banned]
            if not ok:
                continue
            if f.entity in anchor_ent:
                # one item under the entity anchor: anchored forms need the anchor, the others only the group
                items.append(O.Item(f.id, f"a:{g}:{f.entity}",
                                    [O.Option(c.kind, c.cost, scores[f.id][c.kind][0], c.anchor is not None)
                                     for c in ok]))
            else:
                items.append(O.Item(f.id, base, [O.Option(c.kind, c.cost, scores[f.id][c.kind][0])
                                                 for c in ok if c.anchor is None]))
        sol = O.solve(cfg.solver, items, capacity, nodes, {f.id: query_weight(f, ref) for f in facts})
        return sol, items, nodes

    sol, items, nodes = solve()
    rep.initial_objective = sol.score
    for _round in range(cfg.max_reopt + 1):
        text, lines = _serialize(sol, by_id, reg, cfg, header, footer, group_of, anchor_line, cands)
        failing = _verify(text, lines, budget, by_id, cfg, entail)
        if not failing:
            break
        banned.update(failing)
        rep.banned.update(failing)
        rep.reoptimizations += 1
        sol, items, nodes = solve()
    else:
        text, lines = _serialize(O.Solution(), by_id, reg, cfg, header, footer, group_of, anchor_line, cands)
        rep.issues.append("verification did not converge; emitted an empty memory")
        sol = O.Solution()
        lines = []

    rep.objective = O.score_of(items, nodes, sol) if sol.choice else 0.0
    chosen = dict(sol.choice)
    for fid, tag in sorted(chosen.items()):
        line = next(c for c in cands[fid] if c.kind == tag)
        s, pw = scores[fid][tag]
        rep.selected.append({"candidate": line.id, "cost": line.cost, "score": s, "p_wrong": pw})
        rep.expected_utility += s
        rep.expected_wrong += query_weight(by_id[fid], ref) * pw
    rep.anchors = [n for n in sol.nodes if n.startswith("a:")]
    for f in facts:
        if f.id not in chosen:
            rep.omitted.setdefault(f.id, "not selected under the budget")
    rep.chars = len(text)
    rep.budget_used = len(text) / budget if budget else 0.0
    rep.issues += [i for i in _text_issues(text, budget)]
    return text, rep


def _group_header(g: str) -> str:
    return f"## {GROUP_LABELS.get(g, g.title())}"


def _candidate_issues(f, c, anchor_label, cfg, entail) -> list:
    issues = []
    if _INJECTION.search(c.text):
        issues.append("injection")
    if redact(c.text) != c.text:
        issues.append("secret")
    if cfg.semantic:
        anchor = f"- {anchor_label}:" if c.anchor else ""
        issues += semantic_check(f.text, c.text, anchor, f.polarity, entail)
    if c.kind in ("compact", "tight") and not cfg.header:
        issues.append("needs header")
    return issues


def _serialize(sol, by_id, reg, cfg, header, footer, group_of, anchor_line, cands) -> tuple:
    """(text, [(fact id or None, candidate id or None, line)]) in output order."""
    chosen = {fid: next(c for c in cands[fid] if c.kind == tag) for fid, tag in sol.choice.items()}
    out = [(None, None, header)]
    groups = CATEGORY_ORDER + ("all",) if cfg.layout == "grouped" else ("all",)
    for g in groups:
        ids = [i for i in chosen if group_of(by_id[i]) == g]
        if not ids:
            continue
        if cfg.layout == "grouped":
            out.append((None, None, _group_header(g)))
        ids.sort(key=lambda i: (by_id[i].observed_last or 0, i))
        for i in ids:
            if chosen[i].anchor is None:
                out.append((i, chosen[i].id, chosen[i].text))
        ents = []
        for i in ids:
            e = chosen[i].anchor
            if e is not None and e not in ents:
                ents.append(e)
        for e in ents:
            out.append((None, "anchor:" + e, anchor_line(e)))
            for i in ids:
                if chosen[i].anchor == e:
                    out.append((i, chosen[i].id, chosen[i].text))
    if footer:
        out.append((None, None, footer))
    return "\n".join(x[2] for x in out), out


def _verify(text: str, lines: list, budget: int, by_id: dict, cfg, entail) -> dict:
    """Final checks on the complete output; returns {candidate id: issues} to ban."""
    bad = {}
    current_anchor = ""
    for fid, cid, line in lines:
        if cid and cid.startswith("anchor:"):
            current_anchor = line
            continue
        if fid is None:
            if not line.startswith("  - "):
                current_anchor = "" if line.startswith("## ") else current_anchor
            continue
        f = by_id[fid]
        anchored = cid.endswith(":anchored")
        if anchored and not current_anchor:
            bad[cid] = ["anchored line without its anchor"]
            continue
        if not anchored:
            current_anchor = ""
        issues = []
        if _INJECTION.search(line) or redact(line) != line:
            issues.append("injection or secret")
        if cfg.semantic:
            issues += semantic_check(f.text, line, current_anchor if anchored else "", f.polarity, entail)
        if issues:
            bad[cid] = issues
    if len(text) > budget and not bad:
        # cannot happen when costs are exact; ban the lowest-scoring line so the loop still terminates
        last = [cid for fid, cid, _l in lines if fid is not None]
        if last:
            bad[last[-1]] = ["budget overflow"]
    return bad


def _text_issues(text: str, budget: int) -> list:
    out = []
    if len(text) > budget:
        out.append(f"budget: {len(text)} > {budget}")
    if _INJECTION.search(text):
        out.append("injection in rendered text")
    return out
