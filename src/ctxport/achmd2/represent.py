"""Representation candidates for A-CHMD-2.

Every candidate is derived from the fact's own sentence by deleting tokens (never by rewriting), so a later semantic
check (`semantic.check`) can verify it exactly. Kinds and what carries ownership:

  full      "- [2026-03] The user's sister Iris is a pharmacist."      self-contained, with observation month
  plain     "- The user's sister Iris is a pharmacist."                self-contained
  self      "- User's sister Iris is pharmacist"                       self-contained, filler and articles removed
  compact   "- [2026-03] sister Iris is pharmacist"                    needs the global header (A-CHMD-1 style)
  tight     "- sister Iris is pharmacist"                              needs the global header
  anchored  "  - is a pharmacist"   under the node "- The user's sister Iris:"   needs its entity anchor (dependency)

`header=False` removes compact/tight (ownership must not depend on a header line that a reader may ignore).
Facts with status "conflict" or "superseded" keep only full (their months tell the reader which came first).
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Optional

from ..achmd.represent import compress
from ..achmd.schema import RELATIONS_EN, RELATIONS_ZH

_SUBJ_EN = re.compile(r"^\s*(?i:(?:the\s+)?user'?s\s+(?:" + "|".join(RELATIONS_EN) + r"))\b(?:\s+[A-Z][\w'-]+)?\s*,?\s*")
_SUBJ_ZH = re.compile(r"^\s*用户的?(?:" + "|".join(RELATIONS_ZH) + r")[A-Za-z一-鿿]{0,6}?(?=是|叫|在|住|有|喜|做|为|，)")
_FILL = re.compile(r"\b(?:currently|really|actually|basically|also|just|very)\s+", re.I)
_ART = re.compile(r"\b(?:a|an|the)\s+(?=[a-z])")


@dataclass(frozen=True)
class Candidate:
    fact_id: str
    kind: str
    text: str
    risk: float                   # heuristic misuse increment (not a calibrated probability)
    abstain: float                # heuristic extra abstention increment
    anchor: Optional[str] = None  # entity id when the line needs its anchor

    @property
    def id(self) -> str:
        return f"{self.fact_id}:{self.kind}"

    @property
    def cost(self) -> int:
        return len(self.text) + 1


def month(ts) -> str:
    return time.strftime("%Y-%m", time.gmtime(ts)) if ts else ""


def self_contained(text: str) -> str:
    t = text.strip().rstrip("。.")
    t = re.sub(r"^\s*the\s+user", "User", t, count=1, flags=re.I)
    t = _FILL.sub("", t)
    t = _ART.sub("", t)
    return " ".join(t.split())


def anchored_rest(text: str) -> str:
    t = text.strip().rstrip("。.")
    for rx in (_SUBJ_EN, _SUBJ_ZH):
        m = rx.match(t)
        if m and m.end() < len(t):
            return t[m.end():].strip()
    return ""


def candidates(f, header: bool = True, entity_label: Optional[str] = None) -> list:
    m = month(f.observed_last)
    out = [Candidate(f.id, "full", f"- [{m}] {f.text}" if m else f"- {f.text}", 0.0, 0.0)]
    if f.status in ("conflict", "superseded"):
        return out
    dated = f.changed or f.status in ("historical", "plan") or bool(f.time)
    if m:
        out.append(Candidate(f.id, "plain", f"- {f.text}", 0.03 if dated else 0.01, 0.0))
    s = self_contained(f.text)
    if s and s != f.text.rstrip("。."):
        out.append(Candidate(f.id, "self", f"- {s}", 0.01 + (0.02 if dated else 0.0), 0.01))
    if header:
        c = compress(f.text)
        if c and c != f.text and len(c) >= 3:
            extra = 0.02 + (0.04 if f.subject != "user" else 0.0)
            if m:
                out.append(Candidate(f.id, "compact", f"- [{m}] {c}", extra, 0.01))
            out.append(Candidate(f.id, "tight", f"- {c}", extra + (0.03 if dated else 0.01), 0.02))
    if entity_label and f.entity and f.subject == "other":
        rest = anchored_rest(f.text)
        if rest:
            out.append(Candidate(f.id, "anchored", f"  - {rest}", 0.02 + (0.02 if dated else 0.0), 0.01,
                                 anchor=f.entity))
    seen, uniq = set(), []
    for c in out:
        if c.text not in seen:
            seen.add(c.text)
            uniq.append(c)
    return uniq
