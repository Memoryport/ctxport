"""L0 for A-CHMD-2: bounded packing with stable message ids and source spans.

Changes against A-CHMD-1 (`achmd/preprocess.py`, kept frozen for its experiments):

* Every emitted chunk satisfies ``len(chunk.text) <= max_chunk``. Overlap lines are carried into the next chunk only
  when they fit together with at least one new line; a single over-long segment is split at sentence boundaries and,
  if one sentence is still too long, at a code-point boundary that never separates a combining mark, a zero-width
  joiner, a variation selector or an emoji modifier from its base character.
* Lines are numbered locally ``[n]`` inside each chunk (what the model cites), and ``Chunk.lines[n]`` maps the number
  back to a ``Segment``: conversation id, the message's stable id (its own id, else ``<conversation>#<position>``
  among *all* messages of the conversation), role, and the code-point span in the original message text. The
  preceding assistant message is found by its real position, never by ``n - 1``.
* A short confirmation ("yes", "对") is linked only to the immediately preceding assistant message. Its scope is
  "single" when that reply is one sentence, otherwise "ambiguous"; facts supported only by an ambiguous confirmation
  are not trusted downstream (see ``claims.py``).
* Repeated identical user text inside one conversation is emitted once, and the other occurrences (message ids and
  timestamps) are kept on the segment. Short confirmations are never merged, and identical text in different
  conversations is never merged.
* Retention is measured per class (user prose, confirmation context, code comments, compressed technical content,
  redacted content); prose is never dropped for length. Code, logs and tracebacks are still compressed to markers,
  so the module is *not* lossless for them, and the audit says how many characters were compressed.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Optional

from ..achmd.preprocess import CODEY, COMMENT, CONFIRM, SELF, TRACEBACK
from ..redact import redact

FENCE = re.compile(r"(?s)```([\w+#.-]*)[^\n]*\n(.*?)(?:```|$)")
_BOUND = re.compile(r"(?<=[。！？!?.;；])\s*|\n+")
ASSISTANT_GLIMPSE = 160
CONFIRMED_REPLY = 600
MIN_CHUNK = 64
ROLES = {"user": "USER", "assistant": "ASSISTANT", "confirmed": "ASSISTANT-CONFIRMED"}


@dataclass
class Segment:
    conversation_id: str
    message_id: str
    role: str                     # user | assistant | confirmed
    kind: str                     # prose | comment | code | glimpse | confirmation
    text: str                     # text as sent to the model (redacted)
    start: int                    # code-point span in the original message text
    end: int
    created_at: Optional[float] = None
    confirms: Optional[str] = None          # for a user confirmation: the assistant message id it confirms
    scope: Optional[str] = None             # for role "confirmed": single | ambiguous
    occurrences: list = field(default_factory=list)   # [(message_id, created_at)] of merged identical messages


@dataclass
class Chunk:
    conversation_id: str
    index: int
    text: str
    lines: dict = field(default_factory=dict)        # local line number -> Segment


@dataclass
class Audit:
    user_prose_in: int = 0
    user_prose_out: int = 0            # characters of user prose emitted (before redaction)
    confirmation_context: int = 0
    comments_lifted: int = 0
    technical_compressed: int = 0      # characters of code / logs / tracebacks replaced by markers
    redacted_chars: int = 0            # characters changed by secret redaction (policy exclusion)
    duplicates_merged: int = 0
    chunks: int = 0
    max_chunk_len: int = 0
    overlap_dropped: int = 0           # overlap lines not carried because they would break the bound


def _is_glue(ch: str) -> bool:
    o = ord(ch)
    return (unicodedata.combining(ch) > 0 or ch in "‍︎️" or 0x1F3FB <= o <= 0x1F3FF
            or 0xE0020 <= o <= 0xE007F or unicodedata.category(ch) == "Mn")


def safe_cut(text: str, limit: int) -> int:
    """Largest cut <= limit that does not separate a base character from a following mark / joiner."""
    if len(text) <= limit:
        return len(text)
    cut = max(1, limit)
    while cut > 1 and (_is_glue(text[cut]) or text[cut - 1] == "‍"):
        cut -= 1
    return cut


def _pieces(text: str, start: int, limit: int) -> list:
    """Split text (at offset `start` in the message) into [(s, e)] spans of length <= limit, preferring sentence
    and line boundaries. Spans cover all non-whitespace content."""
    spans, s = [], 0
    for m in _BOUND.finditer(text):
        if m.end() > s and m.start() >= s:
            if text[s:m.start()].strip():
                spans.append((s, m.start()))
            s = m.end()
    if text[s:].strip():
        spans.append((s, len(text)))
    out, cur = [], None
    for a, b in spans:
        while b - a > limit:                                    # one sentence longer than the limit
            if cur:
                out.append(cur)
                cur = None
            cut = safe_cut(text[a:b], limit)
            out.append((a, a + cut))
            a += cut
        if cur and b - cur[0] <= limit:
            cur = (cur[0], b)
        else:
            if cur:
                out.append(cur)
            cur = (a, b)
    if cur:
        out.append(cur)
    return [(start + a, start + b) for a, b in out]


def _regions(text: str) -> list:
    """[(kind, s, e, extra)] covering the message: prose, code (fenced / log runs / traceback)."""
    marks = []
    for m in FENCE.finditer(text):
        marks.append((m.start(), m.end(), "code", m.group(1) or ""))
    for m in TRACEBACK.finditer(text):
        if not any(a <= m.start() < b for a, b, _k, _x in marks):
            marks.append((m.start(), m.end(), "trace", m.group(1).strip()))
    marks.sort()
    out, pos = [], 0
    for a, b, k, x in marks:
        if a < pos:
            continue
        if a > pos:
            out.extend(_log_runs(text, pos, a))
        out.append((k, a, b, x))
        pos = b
    if pos < len(text):
        out.extend(_log_runs(text, pos, len(text)))
    return out


def _log_runs(text: str, a: int, b: int) -> list:
    """Within prose [a, b): runs of >= 4 code/log lines become code regions."""
    out, run, pos = [], [], a
    for m in re.finditer(r"[^\n]*\n?", text[a:b]):
        if not m.group(0):
            break
        s, e = a + m.start(), a + m.end()
        line = m.group(0).rstrip("\n")
        if line.strip() and CODEY.search(line):
            run.append((s, e))
            continue
        if len(run) >= 4:
            if run[0][0] > pos:
                out.append(("prose", pos, run[0][0], ""))
            out.append(("code", run[0][0], run[-1][1], "log"))
            pos = run[-1][1]
        run = []
    if len(run) >= 4:
        if run[0][0] > pos:
            out.append(("prose", pos, run[0][0], ""))
        out.append(("code", run[0][0], run[-1][1], "log"))
        pos = run[-1][1]
    if pos < b:
        out.append(("prose", pos, b, ""))
    return out


def _comments(text: str, a: int, b: int) -> list:
    out, off = [], a
    for line in text[a:b].split("\n"):
        m = COMMENT.match(line)
        if m and SELF.search(m.group(1)) and len(m.group(1)) >= 8:
            s = off + m.start(1)
            out.append((s, s + len(m.group(1))))
        off += len(line) + 1
    return out


def _segments(conv, audit: Audit) -> list:
    cid = str(getattr(conv, "id", "") or "")
    msgs = list(conv.messages)
    segs, seen = [], {}
    prev_assistant = None                    # (message_id, text) of the immediately preceding non-empty message
    for pos, m in enumerate(msgs):
        if getattr(m, "kind", "message") != "message" or m.role not in ("user", "assistant"):
            continue
        text = m.text or ""
        if not text.strip():
            continue
        mid = str(m.id) if m.id else f"{cid}#{pos}"
        ts = m.created_at
        if m.role == "assistant":
            g = " ".join(text.split())
            if g:
                glimpse = g[:ASSISTANT_GLIMPSE] + (" …" if len(g) > ASSISTANT_GLIMPSE else "")
                segs.append(Segment(cid, mid, "assistant", "glimpse", redact(glimpse), 0, len(text), ts))
            prev_assistant = (mid, text)
            continue
        stripped = text.strip()
        if CONFIRM.match(stripped):
            if prev_assistant is not None:
                body = " ".join(prev_assistant[1].split())[:CONFIRMED_REPLY]
                n_sent = len([s for s in re.split(r"(?<=[。！？!?.])\s*", body) if s.strip()])
                audit.confirmation_context += len(body)
                segs.append(Segment(cid, prev_assistant[0], "confirmed", "confirmation", redact(body), 0,
                                    len(prev_assistant[1]), ts, scope="single" if n_sent <= 1 else "ambiguous"))
                segs.append(Segment(cid, mid, "user", "confirmation", redact(stripped), 0, len(text), ts,
                                    confirms=prev_assistant[0]))
            else:
                segs.append(Segment(cid, mid, "user", "prose", redact(stripped), 0, len(text), ts))
            prev_assistant = None
            continue
        prev_assistant = None
        key = stripped
        if key in seen:
            seen[key].occurrences.append((mid, ts))
            audit.duplicates_merged += 1
            continue
        first = None
        for kind, a, b, extra in _regions(text):
            if kind == "prose":
                body = text[a:b]
                if not body.strip():
                    continue
                audit.user_prose_in += len(body.strip())
                audit.user_prose_out += len(body.strip())
                lead = len(body) - len(body.lstrip())
                seg = Segment(cid, mid, "user", "prose", body.strip(), a + lead, a + lead + len(body.strip()), ts)
            else:
                audit.technical_compressed += b - a
                head = next((ln.strip() for ln in text[a:b].splitlines()
                             if ln.strip() and not ln.strip().startswith("```") and not COMMENT.match(ln)), "")
                label = {"code": f"code {extra}".strip(), "trace": "error"}[kind]
                n_lines = len([ln for ln in text[a:b].splitlines() if ln.strip()])
                seg = Segment(cid, mid, "user", "code", f"[{label}, {n_lines} lines: {head[:80]}]", a, b, ts)
                segs.append(seg)
                first = first or seg
                for s, e in _comments(text, a, b):
                    audit.comments_lifted += 1
                    segs.append(Segment(cid, mid, "user", "comment", "(comment in the code) " + text[s:e], s, e, ts))
                continue
            segs.append(seg)
            first = first or seg
        if first is not None:
            seen[key] = first
    for s in segs:
        if s.role == "user" and s.kind in ("prose", "comment", "code"):
            r = redact(s.text)
            audit.redacted_chars += sum(1 for x, y in zip(r, s.text) if x != y) + abs(len(r) - len(s.text))
            s.text = r
    return segs


def preprocess(conv, max_chunk: int = 3500, overlap: int = 1) -> tuple:
    """(chunks, audit). Every chunk has len(text) <= max_chunk."""
    if max_chunk < MIN_CHUNK:
        raise ValueError(f"max_chunk must be >= {MIN_CHUNK}")
    if overlap < 0:
        raise ValueError("overlap must be >= 0")
    audit = Audit()
    segs = _segments(conv, audit)
    cid = str(getattr(conv, "id", "") or "")
    chunks = []
    cur: list = []                             # [(segment, text)]
    carried = 0                                # how many lines at the start of `cur` are overlap from the last chunk
    room = max_chunk - len(f"[{max_chunk}] {ROLES['confirmed']}: ")

    def render(items: list) -> str:
        return "\n".join(f"[{n}] {ROLES[s.role]}: {t}" for n, (s, t) in enumerate(items, 1))

    def flush():
        nonlocal cur, carried
        txt = render(cur)
        chunks.append(Chunk(cid, len(chunks), txt, {n: s for n, (s, _t) in enumerate(cur, 1)}))
        carry = cur[len(cur) - overlap:] if overlap else []
        while carry and len(render(carry)) > max_chunk // 2:   # leave room for new content
            carry = carry[1:]
            audit.overlap_dropped += 1
        cur, carried = list(carry), len(carry)

    def split(seg) -> list:
        t = seg.text
        if len(t) <= room:
            return [t]
        if seg.kind in ("prose", "confirmation", "comment"):
            return [t[a:b].strip() for a, b in _pieces(t, 0, room) if t[a:b].strip()]
        out = []
        while t:
            c = safe_cut(t, room)
            out.append(t[:c])
            t = t[c:]
        return out

    for seg in segs:
        for piece in split(seg):
            if len(render(cur + [(seg, piece)])) > max_chunk:
                if len(cur) > carried:
                    flush()
                if len(render(cur + [(seg, piece)])) > max_chunk:
                    audit.overlap_dropped += len(cur)
                    cur, carried = [], 0
            cur.append((seg, piece))
    if len(cur) > carried:
        flush()
    audit.chunks = len(chunks)
    audit.max_chunk_len = max((len(c.text) for c in chunks), default=0)
    if audit.max_chunk_len > max_chunk:                  # invariant; a failure here is a bug, not bad input
        raise AssertionError("chunk bound violated")
    return chunks, audit
