"""Strict claim validation and evidence states (schema achmd-claim/2).

Fixes two P0 defects of A-CHMD-1's `achmd/extract.validate_fact` (kept frozen for its experiments):

1. ``durable = ... (by_user or not ev)`` let a fact with *no valid evidence* become durable. Here a claim is trusted
   only in state VERIFIED or SUPPORTED, and an empty or invalid evidence list gives MISSING / INVALID.
2. Unknown enum values were coerced (an unknown subject became "user", an unknown polarity became "positive", an
   unknown modality became "uncertain"). Here every structured field is validated and an invalid value makes the claim
   INVALID; nothing is coerced and nothing is silently truncated (an over-long field is an error).

Evidence states (exactly one per claim):

  VERIFIED     SUPPORTED and an optional entailment verifier (a model) also accepted it
  SUPPORTED    valid user evidence in this chunk, and deterministic anchors pass: object (and, for another person,
               the name or relation) occur in one evidence sentence; known predicates have a lexical cue; polarity,
               modality and tense cues of that sentence agree with the claim
  UNVERIFIED   evidence exists but is only assistant text, only an ambiguous confirmation, or anchors are missing
  MISSING      no evidence ids
  INVALID      malformed claim: bad field type or value, unknown evidence ids only, fields that contradict the text
  CONFLICTING  the evidence sentence contradicts the claim (negation, hypothetical/fiction, past vs current, the value
               belongs to another person)
  REJECTED     privacy policy, or the verifier rejected it

A valid id proves only that the message exists. The anchors are a *lexical* support test: necessary-condition checks
that catch moved values, flipped polarity and wrong subjects; they are not proof of entailment. A claim that passes
them is SUPPORTED, not VERIFIED.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from typing import Callable, Optional

from ..achmd.schema import RELATIONS_EN, RELATIONS_ZH
from ..redact import is_sensitive, redact

SCHEMA = "achmd-claim/2"
VERIFIED, SUPPORTED, UNVERIFIED, MISSING, INVALID, CONFLICTING, REJECTED = (
    "VERIFIED", "SUPPORTED", "UNVERIFIED", "MISSING", "INVALID", "CONFLICTING", "REJECTED")
STATES = (VERIFIED, SUPPORTED, UNVERIFIED, MISSING, INVALID, CONFLICTING, REJECTED)
TRUSTED = (VERIFIED, SUPPORTED)

SUBJECTS = ("user", "other")
POLARITIES = ("positive", "negative")
MODALITIES = ("fact", "preference", "plan", "goal", "hypothetical", "fiction", "quoted_other", "uncertain")
NON_DURABLE = ("hypothetical", "fiction", "quoted_other", "uncertain")
TENSES = ("current", "past", "future", "unspecified")
CATEGORIES = ("identity", "work", "study", "preference", "project", "tooling", "goal", "constraint", "general")
LIMITS = {"text": 400, "who": 60, "relation": 40, "predicate": 40, "object": 160, "change": 120, "time": 60}

# lexical cues for common predicates (EN + ZH); a predicate not listed here is "unchecked", not failed
PREDICATE_CUES = {
    "lives_in": r"\blive|\bliving|\bmoved|\bbased in|\bhome\b|\bapartment|住|搬|定居",
    "works_as": r"\bwork|\bjob\b|\bas an?\b|\bI'?m an?\b|\bis an?\b|\bam an?\b|\bemployed|职业|工作|是一?名?个?|当|做",
    "works_at": r"\bwork|\bjob\b|\bjoined|\bemployed|\bat\b|在|工作|上班|入职",
    "name": r"\bname|\bcalled|\bnamed|\bI'?m\b|\bI am\b|叫|名字|是",
    "allergy": r"allerg|过敏",
    "pet": r"\bpet|\bdog|\bcat|\bparrot|\bfish|\bhamster|\brabbit|养|宠物|狗|猫",
    "studied_at": r"\bstud|\bschool|\buniversity|\bcollege|\bgraduat|\bdegree|\bmajor|读|学|毕业|专业",
    "language": r"\bspeak|\blanguage|\bnative|\bfluent|说|讲|母语|语",
    "likes": r"\blike|\blove|\benjoy|\bprefer|\bfan of|\bfavou?rite|喜欢|爱|偏好|最爱",
    "dislikes": r"\bhate|\bdislike|\bcan'?t stand|\bdon'?t like|讨厌|不喜欢",
    "plans": r"\bplan|\bgoing to|\bwill\b|\bwant to|\bhope|\bintend|打算|计划|准备|想",
    "age": r"\bage\b|\byears? old|\bborn|岁|出生",
    "plays": r"\bplay|弹|拉|打|吹",
}
_NEG = re.compile(r"\b(?:not|never|no longer|doesn't|don't|isn't|hasn't|won't|didn't|can't|cannot|no)\b|n't\b|"
                  r"不|没|从未|从不|并非|不再", re.I)
_HYPO = re.compile(r"\b(?:if|would|imagine|suppose|pretend|hypothetically)\b|如果|假如|假设|要是|想象", re.I)
_FICTION = re.compile(r"\b(?:story|novel|character|fiction|screenplay|roleplay|role-play|my character)\b|小说|故事|角色|剧本",
                      re.I)
_PAST = re.compile(r"\b(?:used to|when I lived|back when|formerly|previously|years ago|as a kid|in the past|"
                   r"no longer)\b|以前|曾经|过去|小时候|那时", re.I)
_FIRST = re.compile(r"\b(?:I|I'm|I've|I'd|my|me|mine)\b|我", re.I)
_POSSESSED = re.compile(r"\b(?:my|our)\s+(" + "|".join(RELATIONS_EN) + r")\b|我(?:的)?(" + "|".join(RELATIONS_ZH) + ")",
                        re.I)
_SENT = re.compile(r"(?<=[。！？!?.;；])\s*|\n+")
_TOKEN = re.compile(r"[A-Za-z][A-Za-z'-]+|\d+(?:[.,]\d+)?|[一-鿿]+")
_STOP = {"the", "a", "an", "of", "in", "at", "to", "and", "or", "for", "on", "is", "are", "was", "with", "user",
         "user's", "their", "his", "her", "its"}


@dataclass
class Claim:
    id: str
    conversation_id: str
    chunk_index: int
    subject: str = ""
    who: str = ""
    relation: str = ""
    predicate: str = ""
    object: str = ""
    polarity: str = ""
    modality: str = ""
    tense: str = "unspecified"
    time: str = ""                  # explicit time expression from the text, never inferred
    change: str = ""
    category: str = ""
    text: str = ""
    evidence: list = field(default_factory=list)       # local line numbers that exist in the chunk
    sources: list = field(default_factory=list)        # [{message_id, role, start, end, created_at}]
    state: str = INVALID
    reasons: list = field(default_factory=list)
    raw: dict = field(default_factory=dict)            # redacted copy of the model output, for diagnostics
    schema: str = SCHEMA

    @property
    def trusted(self) -> bool:
        return self.state in TRUSTED

    @property
    def durable(self) -> bool:
        return self.trusted and self.modality not in NON_DURABLE

    def to_dict(self) -> dict:
        d = asdict(self)
        d["durable"] = self.durable
        return d


def _norm(s: str) -> str:
    return unicodedata.normalize("NFKC", s).casefold()


def _content_tokens(s: str) -> list:
    return [t for t in (_norm(x) for x in _TOKEN.findall(s)) if t not in _STOP and len(t) >= 2 or t.isdigit()]


def anchor_in(value: str, text: str, ratio: float = 0.6) -> bool:
    """Does `value` occur in `text`? Numbers must all appear; for other tokens at least `ratio` must (CJK by bigram)."""
    v, t = _norm(value), _norm(text)
    if not v.strip():
        return False
    if v.replace(" ", "") in t.replace(" ", ""):
        return True
    toks = _content_tokens(value)
    if not toks:
        return False
    nums = [x for x in toks if x[0].isdigit()]
    if any(not re.search(r"(?<![\d.])" + re.escape(n) + r"(?![\d])", t) for n in nums):
        return False
    hits, total = 0, 0
    for x in toks:
        if re.match(r"[一-鿿]", x):
            grams = [x[i:i + 2] for i in range(max(1, len(x) - 1))]
            total += len(grams)
            hits += sum(1 for g in grams if g in t)
        else:
            total += 1
            hits += 1 if re.search(r"(?<![a-z])" + re.escape(x[:max(4, len(x) - 2)]), t) else 0
    return total > 0 and hits / total >= ratio


def _sentences(text: str) -> list:
    return [s for s in _SENT.split(text) if s and s.strip()]


def _str_field(raw: dict, key: str, errors: list, required: bool = False, enum: Optional[tuple] = None) -> str:
    v = raw.get(key)
    if v is None or v == "":
        if required:
            errors.append(f"{key}: missing")
        return ""
    if not isinstance(v, str):
        errors.append(f"{key}: not a string")
        return ""
    v = " ".join(v.split())
    if enum is not None:
        if v.lower() not in enum:
            errors.append(f"{key}: invalid value")
            return ""
        return v.lower()
    if len(v) > LIMITS.get(key, 400):
        errors.append(f"{key}: longer than {LIMITS.get(key, 400)}")
        return ""
    return v


def validate_claim(raw, chunk, verifier: Optional[Callable] = None) -> Claim:
    """Validate one model-produced claim against its chunk (an `achmd2.preprocess.Chunk`). Never raises."""
    cid = getattr(chunk, "conversation_id", "")
    idx = getattr(chunk, "index", 0)
    c = Claim(id="", conversation_id=cid, chunk_index=idx)
    if not isinstance(raw, dict):
        c.reasons = ["claim is not an object"]
        return c
    c.raw = {k: (redact(v) if isinstance(v, str) else v) for k, v in raw.items() if isinstance(k, str)}
    err = []
    c.subject = _str_field(raw, "subject", err, True, SUBJECTS)
    c.polarity = _str_field(raw, "polarity", err, True, POLARITIES)
    c.modality = _str_field(raw, "modality", err, True, MODALITIES)
    c.category = _str_field(raw, "category", err, True, CATEGORIES)
    c.tense = _str_field(raw, "tense", err, False, TENSES) or "unspecified"
    c.predicate = _str_field(raw, "predicate", err, True)
    c.object = _str_field(raw, "object", err, True)
    c.text = _str_field(raw, "text", err, True)
    c.who = _str_field(raw, "who", err)
    c.relation = _str_field(raw, "relation", err)
    c.change = _str_field(raw, "change", err)
    c.time = _str_field(raw, "time", err)
    if c.text and len(c.text) < 4:
        err.append("text: too short")
    if c.subject == "other" and not (c.who or c.relation):
        err.append("subject other without who or relation")
    if c.subject == "user" and (c.who or c.relation):
        err.append("subject user with who/relation filled")
    c.id = hashlib.sha256(f"{cid}|{idx}|{c.subject}|{c.who}|{c.predicate}|{c.object}|{c.polarity}".encode())\
        .hexdigest()[:16]
    if err:
        c.reasons = err
        return c
    # text and structured fields must agree
    mism = []
    if not anchor_in(c.object, c.text):
        mism.append("object not in text")
    if c.subject == "other" and not (anchor_in(c.who, c.text) if c.who else False) and \
            not (c.relation and anchor_in(c.relation, c.text)):
        mism.append("other subject not named in text")
    if (c.polarity == "negative") != bool(_NEG.search(c.text)):
        mism.append("polarity disagrees with text")
    if mism:
        c.state, c.reasons = INVALID, ["text_fields_mismatch: " + "; ".join(mism)]
        return c
    if any(is_sensitive(x) for x in (c.text, c.who, c.object, c.predicate, c.change, c.time) if x):
        c.state, c.reasons = REJECTED, ["privacy"]
        return c
    # evidence ids
    ev_raw = raw.get("evidence")
    if ev_raw is None or ev_raw == []:
        c.state, c.reasons = MISSING, ["no evidence ids"]
        return c
    if not isinstance(ev_raw, list):
        c.state, c.reasons = INVALID, ["evidence is not a list"]
        return c
    lines = getattr(chunk, "lines", {}) or {}
    ev, bad = [], 0
    for x in ev_raw:
        if isinstance(x, bool) or not isinstance(x, (int, str)):
            bad += 1
            continue
        s = str(x).strip().strip("[]").strip()
        if not s.isdigit() or int(s) not in lines:
            bad += 1
            continue
        if int(s) not in ev:
            ev.append(int(s))
    if not ev:
        c.state, c.reasons = INVALID, ["no evidence id exists in the chunk"]
        return c
    c.evidence = ev
    if bad:
        c.reasons.append(f"{bad} evidence ids ignored (not in chunk or wrong type)")
    segs = [lines[n] for n in ev]
    c.sources = [{"message_id": s.message_id, "role": s.role, "start": s.start, "end": s.end,
                  "created_at": s.created_at} for s in segs]
    if any(s.conversation_id != cid for s in segs):
        c.state = INVALID
        c.reasons.append("evidence from another conversation")
        return c
    confirmed_ids = {s.confirms for s in lines.values() if s.role == "user" and s.confirms}
    usable = []
    for s in segs:
        if s.role == "user" and s.kind in ("prose", "comment"):
            usable.append(s)
        elif s.role == "confirmed" and s.message_id in confirmed_ids:
            if s.scope == "single":
                usable.append(s)
            else:
                c.reasons.append("ambiguous confirmation")
    if not usable:
        c.state = UNVERIFIED
        c.reasons.append("no user evidence (assistant text only)" if all(s.role != "user" for s in segs)
                         else "no usable user evidence")
        return c
    # sentence-level anchors
    sents = [x for s in usable for x in _sentences(s.text)]
    hit = [x for x in sents if anchor_in(c.object, x)]
    if not hit:
        c.state = UNVERIFIED
        c.reasons.append("object not found in evidence")
        return c
    if c.subject == "other":
        hit = [x for x in hit if (c.who and anchor_in(c.who, x)) or (c.relation and anchor_in(c.relation, x))]
        if not hit:
            c.state = UNVERIFIED
            c.reasons.append("other person not named in the evidence")
            return c
    else:
        own = [x for x in hit if not _attached_to_other(x, c.object)]
        if not own:
            c.state = CONFLICTING
            c.reasons.append("value is stated about another person")
            return c
        hit = own
    best = hit[0]
    if (c.polarity == "negative") != bool(_NEG.search(best)) and \
            all((c.polarity == "negative") != bool(_NEG.search(x)) for x in hit):
        c.state = CONFLICTING
        c.reasons.append("polarity contradicts the evidence")
        return c
    if c.modality in ("fact", "preference") and all(_HYPO.search(x) or _FICTION.search(x) for x in hit):
        c.state = CONFLICTING
        c.reasons.append("evidence is hypothetical or fiction")
        return c
    if c.tense == "current" and all(_PAST.search(x) for x in hit):
        c.state = CONFLICTING
        c.reasons.append("evidence describes the past")
        return c
    cue = PREDICATE_CUES.get(c.predicate.lower())
    if cue is not None and not any(re.search(cue, x, re.I) for x in hit):
        c.state = UNVERIFIED
        c.reasons.append("predicate not supported by the evidence")
        return c
    if cue is None:
        c.reasons.append("predicate unchecked")
    c.state = SUPPORTED
    if verifier is not None:
        try:
            v = verifier(c, "\n".join(hit))
        except Exception:  # noqa: BLE001 - verifier failure leaves the deterministic state
            v = None
            c.reasons.append("verifier error")
        if v is True:
            c.state = VERIFIED
        elif v is False:
            c.state = REJECTED
            c.reasons.append("verifier rejected")
    return c


def _attached_to_other(sentence: str, value: str) -> bool:
    """True when the value follows 'my <relation>' in the sentence and no first-person statement precedes it, e.g.
    'my sister is a pharmacist' supports nothing about the user's own job."""
    m = _POSSESSED.search(sentence)
    if not m:
        return False
    low = _norm(sentence)
    pos = low.find(_norm(value).split()[0]) if _norm(value).split() else -1
    if pos < 0 or pos < m.start():
        return False
    before = sentence[:m.start()]
    between = sentence[m.end():pos]
    own_clause = re.search(r"\b(?:and|but|while)\s+I\b|，?我(?!的)", between)
    return not own_clause and not re.search(r"\bI (?:am|work|live)\b", before + between, re.I)
