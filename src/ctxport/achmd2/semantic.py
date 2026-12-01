"""Semantic coverage checks between a fact and a candidate line (deterministic layer).

Required direction: the line and the fact must say the *same* proposition. A line may drop only form (filler words,
articles, the leading "The user" when ownership is carried by a header or an entity anchor, the month tag); it must
not drop or change content (subject, relation, name, predicate words, object, numbers, units, list members, negation,
modality and time qualifiers), and it must not add content (a value, name or number that the fact does not contain).

So the check is a bidirectional *lexical* equivalence test over content tokens, plus targeted checks for negation,
modality and time words. It is complete for the deterministic rewrites in `represent.py` (which only delete tokens),
and it catches substitutions such as "pharmacist" -> "doctor". It is not natural-language inference: it can reject a
correct paraphrase, and it cannot detect a meaning change that keeps every token (e.g. reordered names). An optional
`entail(fact_text, line) -> bool | None` hook can add a model-based judgement; a model's "yes" is evidence, not a
guarantee.

Two coverage levels are reported separately: source -> canonical (`coverage_source`, merged claims must keep the
object and subject of every source claim) and canonical -> line (`check`).
"""
from __future__ import annotations

import re
import unicodedata
from typing import Callable, Optional

from ..achmd.represent import _relations
from ..achmd.schema import _NEG

FORM_WORDS = {"the", "a", "an", "user", "user's", "users", "currently", "really", "actually", "basically", "also",
              "just", "very", "用户", "目前", "现在", "正在", "一直", "的"}
_TOK = re.compile(r"\d+(?:[.,:/-]\d+)*|[A-Za-z][A-Za-z'-]*|[一-鿿]")
_MODAL = re.compile(r"\b(?:plans? to|planning|wants? to|would like|intends?|going to|hopes? to|aims? to|goal|will)\b|"
                    r"打算|计划|想要|想|准备|希望|目标", re.I)
_TIME = re.compile(r"\b(?:used to|previously|formerly|before|since|until|ago|no longer|former|ex-|now|current(?:ly)?|"
                   r"(?:19|20)\d\d|january|february|march|april|may|june|july|august|september|october|november|"
                   r"december)\b|以前|之前|曾经|原来|自从|直到|现在|目前|\d{4}年", re.I)
_MONTH_TAG = re.compile(r"^\s*-\s*\[\d{4}-\d\d\]\s*")


def _norm(s: str) -> str:
    return unicodedata.normalize("NFKC", s).casefold()


_ZH_FORM = re.compile(r"用户的?|目前|正在|一直|的")


def tokens(s: str) -> list:
    out = []
    for t in _TOK.findall(_ZH_FORM.sub(" ", _norm(_MONTH_TAG.sub("", s).lstrip("- ")))):
        t = t.strip("'")
        if t.endswith("'s"):
            t = t[:-2]
        if t and t not in FORM_WORDS:
            out.append(t)
    return out


def check(fact_text: str, line: str, anchor: str = "", polarity: Optional[str] = None,
          entail: Optional[Callable] = None) -> list:
    """Violations (empty = the line keeps the fact's proposition). `anchor` is the entity anchor line the candidate
    sits under (its tokens count as present)."""
    issues = []
    f = tokens(fact_text)
    have = tokens(line) + tokens(anchor)
    hs = {}
    for t in have:
        hs[t] = hs.get(t, 0) + 1
    missing = []
    for t in f:
        if hs.get(t, 0) > 0:
            hs[t] -= 1
        else:
            missing.append(t)
    if missing:
        issues.append("content dropped: " + " ".join(missing[:6]))
    fs = set(f)
    added = [t for t in tokens(line) if t not in fs]
    if added:
        issues.append("content added: " + " ".join(added[:6]))
    neg_f = len(_NEG.findall(fact_text))
    neg_l = len(_NEG.findall(line)) + len(_NEG.findall(anchor))
    if (neg_f > 0) != (neg_l > 0) or (polarity == "negative" and neg_l == 0):
        issues.append("polarity")
    if _MODAL.search(fact_text) and not _MODAL.search(line):
        issues.append("modality qualifier dropped")
    if len(_TIME.findall(fact_text)) > len(_TIME.findall(line)) + len(_TIME.findall(anchor)):
        issues.append("time qualifier dropped")
    if not _relations(fact_text) <= (_relations(line) | _relations(anchor)):
        issues.append("relation dropped")
    if not issues and entail is not None:
        try:
            v = entail(fact_text, (anchor + " " + line).strip())
        except Exception:  # noqa: BLE001
            v = None
        if v is False:
            issues.append("entailment rejected")
    return issues


def coverage_source(sources: list, canonical: dict) -> list:
    """Source claims (dicts with subject/who/relation/object/polarity) not covered by a merged canonical fact."""
    bad = []
    for s in sources:
        if s.get("polarity") != canonical.get("polarity") or s.get("subject") != canonical.get("subject"):
            bad.append(s.get("id"))
            continue
        if _norm(s.get("object") or "") not in _norm(canonical.get("text") or ""):
            if not set(tokens(s.get("object") or "")) <= set(tokens(canonical.get("text") or "")):
                bad.append(s.get("id"))
                continue
        if s.get("subject") == "other" and s.get("who") and \
                not set(tokens(s["who"])) <= set(tokens(canonical.get("text") or "")):
            bad.append(s.get("id"))
    return bad
