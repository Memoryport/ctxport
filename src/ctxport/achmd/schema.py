"""Structured view of a canonical fact (schema achmd-fact/1).

CHMD's canonical facts are sentences. A-CHMD needs to know, for every fact, *who* it is about, whether it is negated,
and whether it is a plan or a hypothesis, because a compressed representation must not move a value to the wrong
person or flip its polarity. This module derives those fields deterministically from the sentence (English and
Chinese patterns). It never invents a validity time: `observed_first` / `observed_last` are conversation timestamps,
and `valid_from` stays None unless a future extractor supplies it.

Limitations: pattern-based parsing; unknown subjects default to "user" only when the sentence starts with a user
marker, otherwise to "unknown" (treated as risky by the optimizer).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

SCHEMA_VERSION = "achmd-fact/1"

RELATIONS_EN = ("sister", "brother", "mother", "father", "mom", "dad", "parents", "parent", "wife", "husband",
                "partner", "girlfriend", "boyfriend", "fiancee", "fiance", "son", "daughter", "child", "children",
                "kids", "friend", "colleague", "coworker", "co-worker", "roommate", "flatmate", "neighbour", "neighbor",
                "boss", "manager", "teacher", "professor", "classmate", "cousin", "aunt", "uncle", "grandmother",
                "grandfather", "grandma", "grandpa", "niece", "nephew", "team", "company", "employer")
RELATIONS_ZH = ("姐姐", "妹妹", "哥哥", "弟弟", "妈妈", "母亲", "爸爸", "父亲", "父母", "妻子", "丈夫", "老婆", "老公",
                "女朋友", "男朋友", "未婚妻", "未婚夫", "伴侣", "儿子", "女儿", "孩子", "朋友", "同事", "室友", "邻居",
                "老板", "上司", "经理", "老师", "导师", "同学", "表哥", "表姐", "表妹", "表弟", "堂哥", "堂姐", "叔叔",
                "阿姨", "舅舅", "姑姑", "爷爷", "奶奶", "外公", "外婆", "侄子", "侄女", "公司", "团队")

_USER_EN = re.compile(r"^\s*(?:the\s+)?user\b(?!'s)", re.I)
_USERS_EN = re.compile(r"^\s*(?i:(?:the\s+)?user'?s\s+(" + "|".join(RELATIONS_EN) + r"))\b(?:\s+([A-Z][\w'-]+))?")
_USER_ZH = re.compile(r"^\s*用户(?!的(?:" + "|".join(RELATIONS_ZH) + "))")
_USERS_ZH = re.compile(r"^\s*用户的?(" + "|".join(RELATIONS_ZH) + r")([A-Za-z一-鿿]{0,12}?)(?=[，,。是叫在住有喜从现目做为\s]|$)")
_OTHER_ANY = re.compile(r"\b(?:" + "|".join(RELATIONS_EN) + r")(?:'s)?\b|" + "|".join(RELATIONS_ZH), re.I)
_NEG = re.compile(r"\b(?:not|never|no longer|doesn't|does not|don't|do not|isn't|is not|hasn't|has not|won't|"
                  r"didn't|did not|cannot|can't|no)\b|不|没|从未|从不|并非|不再|别", re.I)
_PLAN = re.compile(r"\b(?:plans? to|planning to|wants? to|would like to|intends? to|is going to|hopes? to|aims? to|"
                   r"goal is|will)\b|打算|计划|想要|想去|准备|希望|目标是", re.I)
_HYPO = re.compile(r"\b(?:if|would|might|could|imagine|suppose)\b|如果|假如|假设|要是", re.I)
_CHANGE = re.compile(r"\b(?:previously|before|formerly|used to|moved|switched|changed|no longer|since)\b|之前|以前|"
                     r"原来|曾经|从.{1,20}?(?:换|搬|转)|改为|搬到|换成", re.I)
_MOD_MAP = {"fact": "asserted", "preference": "asserted", "uncertain": "asserted", "plan": "plan", "goal": "plan",
            "hypothetical": "hypothetical", "fiction": "hypothetical", "quoted_other": "hypothetical"}
_DIGIT_NAME = re.compile(r"\d|[A-Z][a-z]+|[一-鿿]{2,}")


@dataclass
class Fact:
    id: str
    text: str
    category: str = "general"
    subject: str = "user"                 # "user", "<relation>[ <Name>]", or "unknown"
    relation: Optional[str] = None        # relation word when the subject is another person / organization
    third_party_mention: bool = False     # a relation word appears somewhere (e.g. "neighbour's parrot")
    polarity: str = "positive"            # "positive" | "negative"
    modality: str = "asserted"            # "asserted" | "plan" | "hypothetical"
    changed: bool = False                 # the sentence states a change or a previous value
    observed_first: Optional[float] = None
    observed_last: Optional[float] = None
    valid_from: Optional[float] = None    # never inferred from observation time
    count: int = 1
    sources: list = field(default_factory=list)
    covers: list = field(default_factory=list)
    confirmed: bool = False
    privacy: str = "ok"                   # "ok" | "excluded"
    schema: str = SCHEMA_VERSION


def parse_subject(text: str) -> tuple:
    """(subject, relation, third_party_mention) from the sentence's opening words."""
    t = text.strip()
    m = _USERS_EN.match(t)
    if m:
        rel = m.group(1).lower()
        return (f"{rel} {m.group(2)}" if m.group(2) else rel), rel, True
    m = _USERS_ZH.match(t)
    if m:
        name = (m.group(2) or "").strip()
        return (f"{m.group(1)}{name}" if name else m.group(1)), m.group(1), True
    other = bool(_OTHER_ANY.search(t))
    if _USER_EN.match(t) or _USER_ZH.match(t):
        return "user", None, other
    return "unknown", None, other


def from_canonical(c: dict, confirmed_prefix: str = "memory:") -> Fact:
    """Structured view of one CHMD canonical fact dict (keys id, text, category, first, last, count, sources, covers)."""
    text = " ".join(str(c.get("text") or "").split())
    subject, relation, other = parse_subject(text)
    if c.get("subject") in ("user", "other"):        # structured extraction (achmd.extract), validated upstream
        if c["subject"] == "other":
            relation = (c.get("relation") or "").strip() or relation or "other"
            subject = " ".join(x for x in (relation, (c.get("who") or "").strip()) if x)
            other = True
        else:
            subject, relation = "user", None
    return Fact(
        id=str(c.get("id") or ""), text=text, category=str(c.get("category") or "general"),
        subject=subject, relation=relation, third_party_mention=other,
        polarity=(c["polarity"] if c.get("polarity") in ("positive", "negative")
                  else ("negative" if _NEG.search(text) else "positive")),
        modality=(_MOD_MAP.get(c["modality"], "asserted") if c.get("modality")
                  else ("hypothetical" if _HYPO.search(text) else ("plan" if _PLAN.search(text) else "asserted"))),
        changed=bool(c.get("change")) or bool(_CHANGE.search(text)),
        observed_first=c.get("first"), observed_last=c.get("last"), count=int(c.get("count") or 1),
        sources=list(c.get("sources") or []), covers=list(c.get("covers") or []),
        confirmed=any(str(s).startswith(confirmed_prefix) for s in (c.get("sources") or [])))


def validate(f: Fact) -> list:
    """Schema errors (empty list when valid)."""
    errs = []
    if not f.id:
        errs.append("missing id")
    if not (2 <= len(f.text) <= 2000):
        errs.append("text length outside 2..2000")
    if f.polarity not in ("positive", "negative"):
        errs.append("bad polarity")
    if f.modality not in ("asserted", "plan", "hypothetical"):
        errs.append("bad modality")
    if f.privacy not in ("ok", "excluded"):
        errs.append("bad privacy class")
    if f.valid_from is not None and f.observed_first is not None and f.valid_from > (f.observed_last or 0) + 86400:
        errs.append("valid_from after the last observation")
    if f.subject != "user" and f.relation is None and f.subject != "unknown":
        errs.append("non-user subject without relation")
    return errs


def specificity(text: str) -> int:
    """Number of specific tokens (digits, capitalised words, CJK runs): a proxy for how answerable a fact is."""
    return len(_DIGIT_NAME.findall(text))
