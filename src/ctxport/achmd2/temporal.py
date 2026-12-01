"""Temporal status of facts: current, historical, superseded, plan, canceled, or an unresolved conflict.

Facts are grouped into *slots* (entity, predicate). For structured facts the predicate is the extracted one; for
legacy sentences a coarse predicate and object are detected with the patterns in `LEGACY_CUES`
(lives_in, works_as ...); a sentence without a detectable single-valued predicate is its own slot.

Rules (each decision is stored in `fact.status_reason`):

1. A fact whose tense is past, or whose wording is past ("used to", "when I lived in") without a present or change
   marker, is *historical*. It never replaces a current value: "When I lived in Shanghai ..." in November does not
   overwrite "I live in Waterloo" from September. "X, previously Y" and "moved from A to B" are change statements.
2. Plans are *plan*; a plan with a cancellation cue ("canceled", "decided not to", "取消") is *canceled*.
3. Among the remaining facts of a single-valued slot with different objects, a newer fact *supersedes* an older one
   only if it carries a change or correction cue ("moved", "now", "switched", "actually", "其实", "搬到"). Otherwise
   both are kept as *conflict*. Superseded and conflicting facts are not deleted (questions about a previous value
   need them): they are rendered only in their full, dated form, with a lower utility weight.
4. Observation time is never used as validity time: `valid_from` is filled only from an explicit time expression in
   the fact (the extractor's `time` field), never from the message timestamp.

Multi-valued predicates (likes, language, pet, plays ...) never supersede each other.
"""
from __future__ import annotations

import re


SINGLE_VALUED = {"lives_in", "works_as", "works_at", "studied_at", "name", "age"}
_PAST = re.compile(r"\b(?:used to|when I (?:lived|was|worked)|back when|formerly|years ago|as a kid|in the past)\b|"
                   r"以前|曾经|过去|小时候|那时候|当年", re.I)
_CHANGE = re.compile(r"\b(?:moved|now|switched|changed|new job|started (?:at|working)|joined|transferred|"
                     r"currently|recently)\b|搬到|现在|换了|换到|转到|入职|目前", re.I)
_CORRECT = re.compile(r"\b(?:actually|correction|I meant|to clarify|not .{1,30} but)\b|其实|更正|纠正|我是说", re.I)
_CANCEL = re.compile(r"\b(?:cancel(?:l?ed)?|called off|decided not to|no longer plan|gave up on)\b|取消|放弃了|不去了",
                     re.I)


LEGACY_CUES = {
    "lives_in": re.compile(r"\b(?:lives?|living|resides?|is based|moved) (?:in|to) ([A-Z][\w .'-]{1,40})|住在([一-鿿]{2,10})|"
                           r"搬到(?:了)?([一-鿿]{2,10})"),
    "works_at": re.compile(r"\bworks? (?:at|for) ([A-Z][\w .&'-]{1,40})|\bjoined ([A-Z][\w .&'-]{1,40})|"
                           r"在([一-鿿A-Za-z]{2,15})(?:工作|上班)"),
    "studied_at": re.compile(r"\b(?:stud(?:ies|ied|ying)|enrolled) at ([A-Z][\w .'-]{1,40})|\battends ([A-Z][\w .'-]{1,40})|"
                             r"在([一-鿿A-Za-z]{2,15})(?:读|就读|上学)"),
}


def predicate_of(f) -> tuple:
    """(predicate, object) — structured fields when present, else a cue match on the sentence, else ("", "")."""
    if f.predicate:
        return f.predicate.lower(), (f.object or f.text)
    for name, rx in LEGACY_CUES.items():
        m = rx.search(f.text)
        if m:
            obj = next(g for g in m.groups() if g)
            return name, re.split(r"[,.;，。]| and | with | since | for ", obj)[0].strip()
    return "", ""


def _past(f) -> bool:
    """Past wording without a present or change marker. "X, previously Y" and "moved from A to B" describe a change
    (the current value plus an earlier one), so they are not historical."""
    if f.tense == "past":
        return True
    return bool(_PAST.search(f.text)) and not _CHANGE.search(f.text) and not re.search(r"\bpreviously\b|之前", f.text)


def resolve(facts: list) -> dict:
    """Set `status` / `status_reason` on every fact; return {status: count}."""
    slots = {}
    for f in facts:
        if f.modality == "plan":
            f.status, f.status_reason = (("canceled", "cancellation cue") if _CANCEL.search(f.text)
                                         else ("plan", "plan or goal"))
            continue
        if _past(f):
            f.status, f.status_reason = "historical", "past wording or tense"
            continue
        f.status, f.status_reason = "current", "no competing value"
        p, obj = predicate_of(f)
        if p in SINGLE_VALUED and f.entity and f.polarity == "positive":
            slots.setdefault((f.entity, p), []).append((f, obj.casefold()))
    for (_e, p), group in slots.items():
        objs = {o for _g, o in group}
        if len(group) < 2 or len(objs) < 2:
            continue
        group.sort(key=lambda go: (go[0].observed_last or 0, go[0].id))
        newest, nobj = group[-1]
        if _CHANGE.search(newest.text) or _CORRECT.search(newest.text) or newest.changed:
            for g, o in group[:-1]:
                if o != nobj:
                    g.status, g.status_reason = "superseded", f"newer {p} with a change/correction cue ({newest.id})"
            newest.status_reason = "newest value with a change/correction cue"
        else:
            for g, _o in group:
                g.status, g.status_reason = "conflict", f"{len(objs)} values for {p} and no change cue"
    out = {}
    for f in facts:
        out[f.status] = out.get(f.status, 0) + 1
    return out
