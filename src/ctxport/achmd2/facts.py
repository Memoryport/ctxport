"""Renderable fact record for A-CHMD-2 (schema achmd-fact/2) and conversion from both upstream formats.

Two inputs are supported, and the record says which one produced it (`origin`):

* ``legacy`` — CHMD canonical fact dicts (sentences, from the L2 merge). Subject, polarity, modality and change are
  derived by A-CHMD-1's deterministic parser; structured fields supplied in the dict are used only if they are valid
  enum values (never coerced).
* ``claim`` — canonical facts merged from validated `claims.Claim` objects (see `canon.py`); only trusted claims
  (VERIFIED / SUPPORTED) are ever turned into facts.

Raw claims, validated claims, canonical facts and renderable facts are separate types; every renderable fact keeps
its sources (message ids) so provenance survives every step.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from ..achmd.schema import _HYPO, _PLAN, parse_subject
from ..achmd.schema import from_canonical as _v1
from .claims import CATEGORIES, POLARITIES, TENSES

SCHEMA = "achmd-fact/2"
_MOD = {"fact": "asserted", "preference": "asserted", "plan": "plan", "goal": "plan"}


@dataclass
class Fact:
    id: str
    text: str
    category: str = "general"
    subject: str = "unknown"          # user | other | unknown
    who: str = ""
    relation: str = ""
    predicate: str = ""
    object: str = ""
    polarity: str = "positive"
    modality: str = "asserted"        # asserted | plan
    tense: str = "unspecified"
    time: str = ""
    changed: bool = False
    third_party_mention: bool = False
    observed_first: Optional[float] = None
    observed_last: Optional[float] = None
    count: int = 1
    sources: list = field(default_factory=list)
    confirmed: bool = False
    privacy: str = "ok"
    origin: str = "legacy"            # legacy | claim
    evidence_state: str = "legacy"    # claim origin: the merged claims' best state
    entity: Optional[str] = None      # entity id (entities.py)
    status: str = "current"           # current | historical | superseded | conflict | plan | canceled (temporal.py)
    status_reason: str = ""
    schema: str = SCHEMA


def from_legacy(c: dict) -> Optional[Fact]:
    """A CHMD canonical dict -> Fact, or None when it is not renderable (bad id/text, hypothetical)."""
    v = _v1(c)
    if not v.id or not (2 <= len(v.text) <= 2000):
        return None
    if v.modality == "hypothetical":
        return None
    subject = "user" if v.subject == "user" else ("other" if v.relation else "unknown")
    who = ""
    if subject == "other" and " " in v.subject:
        who = v.subject.split(" ", 1)[1]
    cat = c.get("category") if c.get("category") in CATEGORIES else "general"
    return Fact(id=v.id, text=v.text, category=cat, subject=subject, who=who, relation=v.relation or "",
                polarity=v.polarity, modality=v.modality, changed=v.changed,
                third_party_mention=v.third_party_mention, observed_first=v.observed_first,
                observed_last=v.observed_last, count=v.count, sources=v.sources, confirmed=v.confirmed,
                privacy="excluded" if c.get("privacy") == "excluded" else "ok")


def from_canon(c: dict) -> Optional[Fact]:
    """A canonical fact produced by `canon.merge` (structured, trusted claims only)."""
    if c.get("subject") not in ("user", "other") or c.get("polarity") not in POLARITIES:
        return None
    mod = _MOD.get(c.get("modality"))
    if mod is None:                                   # hypothetical / fiction / quoted / uncertain never render
        return None
    text = " ".join(str(c.get("text") or "").split())
    if not (4 <= len(text) <= 400):
        return None
    _s, _r, other = parse_subject(text)
    return Fact(id=str(c["id"]), text=text, category=c.get("category") if c.get("category") in CATEGORIES
                else "general", subject=c["subject"], who=c.get("who") or "", relation=c.get("relation") or "",
                predicate=c.get("predicate") or "", object=c.get("object") or "", polarity=c["polarity"],
                modality=mod, tense=c.get("tense") if c.get("tense") in TENSES else "unspecified",
                time=c.get("time") or "", changed=bool(c.get("change")), third_party_mention=other,
                observed_first=c.get("first"), observed_last=c.get("last"), count=int(c.get("count") or 1),
                sources=list(c.get("sources") or []), confirmed=bool(c.get("confirmed")), origin="claim",
                evidence_state=c.get("state") or "SUPPORTED")


def plan_like(text: str) -> bool:
    return bool(_PLAN.search(text)) and not _HYPO.search(text)
