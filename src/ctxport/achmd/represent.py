"""Representation candidates for one fact.

Each fact can be rendered in several ways that keep its meaning but cost different numbers of characters. Every
candidate is produced deterministically from the sentence (no model rewriting), so no value can be moved to another
person by a paraphrase:

  full     "- [2026-03] The user's sister Iris is a pharmacist."
  plain    "- The user's sister Iris is a pharmacist."                (no month)
  compact  "- [2026-03] sister Iris is a pharmacist"                  (user prefix and filler removed)
  tight    "- sister Iris is a pharmacist"                            (compact, no month)

Compact forms drop only a leading "The user"/"用户" (the memory header says lines are about the user unless another
person is named) and a small list of filler words; relation words, names, numbers and negations are kept, and a
candidate that would lose a negation or relation word is not produced. Each candidate carries a risk increment.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass

from .schema import RELATIONS_EN, RELATIONS_ZH, Fact, _NEG

_LEAD_EN = re.compile(r"^\s*(?:the\s+)?user(?:'s)?\s+", re.I)
_LEAD_ZH = re.compile(r"^\s*用户的?")
_FILLER_EN = re.compile(r"\b(?:currently|really|actually|basically|also|just|very)\s+", re.I)
_ARTICLE_EN = re.compile(r"\b(?:a|an|the)\s+(?=[a-z])")
_ZH_FILLER = re.compile(r"(?:目前|现在|正在|一直)(?=[一-鿿])")


@dataclass(frozen=True)
class Option:
    kind: str          # full | plain | compact | tight
    text: str          # one line, without trailing newline
    risk: float        # risk increment over the fact's base risk

    @property
    def cost(self) -> int:
        return len(self.text) + 1     # + newline; characters = Unicode code points, as len() in the paper


def month(ts) -> str:
    return time.strftime("%Y-%m", time.localtime(ts)) if ts else ""


def _relations(text: str) -> set:
    low = text.lower()
    return {r for r in RELATIONS_EN if re.search(r"\b" + re.escape(r) + r"\b", low)} | \
           {r for r in RELATIONS_ZH if r in text}


def compress(text: str) -> str:
    """Deterministic compression that keeps names, numbers, relations and negations."""
    t = text.strip().rstrip("。.")
    if _LEAD_ZH.match(t):
        rest = _LEAD_ZH.sub("", t, count=1)
        t = rest if rest else t
        t = _ZH_FILLER.sub("", t)
    elif _LEAD_EN.match(t):
        keep_rel = re.match(r"^\s*(?:the\s+)?user'?s\s+", t, re.I)
        t = _LEAD_EN.sub("", t, count=1) if not keep_rel else re.sub(r"^\s*(?:the\s+)?user'?s\s+", "", t, count=1,
                                                                    flags=re.I)
        t = _FILLER_EN.sub("", t)
        t = _ARTICLE_EN.sub("", t)
    return " ".join(t.split())


def options(f: Fact) -> list:
    m = month(f.observed_last)
    full = f"- [{m}] {f.text}" if m else f"- {f.text}"
    out = [Option("full", full, 0.0)]
    if m:
        out.append(Option("plain", f"- {f.text}", 0.03 if f.changed else 0.01))
    c = compress(f.text)
    safe = (bool(_NEG.search(c)) == bool(_NEG.search(f.text))) and _relations(f.text) <= _relations(c) and len(c) >= 3
    if safe and c != f.text:
        extra = 0.02 + (0.04 if f.subject not in ("user",) else 0.0) + (0.03 if f.third_party_mention else 0.0)
        out.append(Option("compact", f"- [{m}] {c}" if m else f"- {c}", extra))
        if m:
            out.append(Option("tight", f"- {c}", extra + (0.03 if f.changed else 0.01)))
    # keep only options that are strictly shorter than every safer one (dominated options cannot be chosen anyway)
    out.sort(key=lambda o: (o.risk, o.cost))
    kept, best = [], None
    for o in out:
        if best is None or o.cost < best:
            kept.append(o)
            best = o.cost
    return kept
