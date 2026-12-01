"""L0, information-preserving preprocessing (A-CHMD).

CHMD's `lean_input` keeps a user message's first 250 and last 120 characters when it is longer than 400, and keeps only
the first six and last four messages (plus regex-matched self-statements) when a conversation is longer than 3,500
characters. Whatever is cut there cannot be recovered by any later pass.

This module never drops user text for length. Instead it:
  * splits long messages at sentence / paragraph boundaries and long conversations into bounded chunks with one
    message of overlap, so every user sentence is in some chunk;
  * still compresses code, logs and tracebacks to one-line markers (they rarely carry personal facts), but first lifts
    out comment lines and strings inside code that are self-statements ("# I'm a nurse, this is for my ward");
  * keeps a short glimpse of assistant replies, and the full preceding reply (up to 600 chars) when the user's message
    is a short confirmation ("yes", "对", "exactly"), because the confirmed fact lives in that reply;
  * drops exact duplicate user messages only;
  * redacts secrets (`redact`) before anything leaves the machine;
  * returns an audit record: characters in / out, what was compressed, what was lifted, what was dropped and why.
Messages are numbered with stable ids `[k]` (k = position among user/assistant messages), as in CHMD.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..redact import redact

FENCE = re.compile(r"(?s)```([\w+#.-]*)[^\n]*\n(.*?)(?:```|$)")
TRACEBACK = re.compile(r"Traceback \(most recent call last\):\n(?:[ \t].*\n)+(.*)")
CODEY = re.compile(r"^\s*(?:[{}\[\]();]|import |from \S+ import|def |class |function |const |let |var |public |"
                   r"private |#include|SELECT |INSERT |\$ |>>> |\d{4}-\d\d-\d\d[ T]\d\d:\d\d|at [\w.$]+\(|"
                   r"[A-Za-z_][\w.]*\s*=\s*[^=])")
SELF = re.compile(r"\b(?:I|I'm|I am|I've|my|me|we|our)\b|我|咱", re.I)
COMMENT = re.compile(r"^\s*(?:#|//|--|/\*|\*|<!--)\s*(.+?)\s*(?:\*/|-->)?\s*$")
CONFIRM = re.compile(r"^\s*(?:yes|yeah|yep|right|exactly|correct|that's right|sure|ok|对|是的|没错|对的|嗯|好的)\W*$", re.I)
SENT = re.compile(r"(?<=[。！？!?.;；])\s+|\n{2,}")
ASSISTANT_GLIMPSE = 160
CONFIRMED_REPLY = 600


@dataclass
class Audit:
    chars_in: int = 0
    chars_out: int = 0
    user_messages: int = 0
    duplicates_dropped: int = 0
    code_blocks_compressed: int = 0
    log_runs_compressed: int = 0
    self_statements_lifted: int = 0
    confirmations_with_context: int = 0
    chunks: int = 0
    user_chars_dropped_for_length: int = 0     # always 0 in this module; kept to compare with CHMD's lean_input


@dataclass
class Chunk:
    conversation_id: str
    index: int
    text: str
    message_ids: list = field(default_factory=list)


def _lift(code: str) -> list:
    out = []
    for line in code.splitlines():
        m = COMMENT.match(line)
        if m and SELF.search(m.group(1)) and len(m.group(1)) >= 8:
            out.append(m.group(1))
    return out


def clean_user_text(text: str, audit: Audit) -> str:
    """Code → marker (with lifted self-statements), traceback → marker, runs of ≥4 code/log lines → marker. Prose is
    kept whole, however long."""
    def fence(m):
        lang, body = m.group(1), m.group(2)
        lines = [ln for ln in body.splitlines() if ln.strip()]
        audit.code_blocks_compressed += 1
        lifted = _lift(body)
        audit.self_statements_lifted += len(lifted)
        head = next((ln.strip() for ln in lines if not COMMENT.match(ln)), lines[0].strip() if lines else "")
        note = f"[code {lang or ''} {len(lines)} lines: {head[:80]}]".replace("  ", " ")
        return note + "".join(f"\n(comment in the code) {x}" for x in lifted)
    t = FENCE.sub(fence, text or "")
    t = TRACEBACK.sub(lambda m: f"[error: {m.group(1).strip()[:120]}]", t)
    out, run = [], []
    for line in t.split("\n") + [None]:
        if line is not None and line.strip() and CODEY.search(line) and not line.startswith(("[code", "(comment")):
            run.append(line)
            continue
        if len(run) >= 4:
            audit.log_runs_compressed += 1
            lifted = _lift("\n".join(run))
            audit.self_statements_lifted += len(lifted)
            out.append(f"[{len(run)} lines of code/log: {run[0].strip()[:80]}]")
            out += [f"(comment in the code) {x}" for x in lifted]
        else:
            out += run
        run = []
        if line is not None:
            out.append(line)
    return "\n".join(out).strip()


def _split_long(line: str, limit: int) -> list:
    """Split one long numbered message at sentence boundaries into pieces ≤ limit (a single longer sentence is cut at
    the limit; nothing is dropped)."""
    if len(line) <= limit:
        return [line]
    head = re.match(r"^\[\d+\] \w+: ", line)
    prefix = head.group(0) if head else ""
    parts, cur = [], prefix
    for s in SENT.split(line[len(prefix):]):
        if not s:
            continue
        while len(s) > limit - len(prefix) - 10:
            cut = limit - len(prefix) - 10
            parts.append((cur + s[:cut]).rstrip() + " …")
            cur, s = prefix + "… ", s[cut:]
        if len(cur) + len(s) + 1 > limit:
            parts.append(cur.rstrip())
            cur = prefix + "… "
        cur += s + " "
    if cur.strip() and cur.strip() != prefix.strip():
        parts.append(cur.rstrip())
    return parts


def preprocess(conv, max_chunk: int = 3500, overlap: int = 1) -> tuple:
    """(chunks, audit) for one conversation (a ctxport Conversation)."""
    audit = Audit()
    rows, seen, n = [], set(), 0
    prev_assistant = ""
    for m in conv.messages:
        if getattr(m, "kind", "message") != "message" or m.role not in ("user", "assistant") or not (m.text or "").strip():
            continue
        n += 1
        audit.chars_in += len(m.text)
        if m.role == "user":
            audit.user_messages += 1
            t = clean_user_text(m.text, audit)
            if not t or t in seen:
                audit.duplicates_dropped += 1 if t else 0
                continue
            seen.add(t)
            if CONFIRM.match(t) and prev_assistant:
                audit.confirmations_with_context += 1
                rows.append(f"[{n - 1}] ASSISTANT (the user confirms the next line): "
                            f"{redact(' '.join(prev_assistant.split())[:CONFIRMED_REPLY])}")
            rows.append(f"[{n}] USER: {redact(t)}")
        else:
            prev_assistant = m.text
            g = " ".join(clean_user_text(m.text, Audit()).split())
            if g:
                rows.append(f"[{n}] ASSISTANT: {redact(g[:ASSISTANT_GLIMPSE])}" +
                            (" …" if len(g) > ASSISTANT_GLIMPSE else ""))
    lines = [p for r in rows for p in _split_long(r, max_chunk - 200)]
    chunks, cur, size, ids = [], [], 0, []
    for ln in lines:
        if cur and size + len(ln) + 1 > max_chunk:
            chunks.append(Chunk(str(getattr(conv, "id", "")), len(chunks), "\n".join(cur), ids))
            cur = cur[-overlap:] if overlap else []
            size = sum(len(x) + 1 for x in cur)
            ids = [re.match(r"\[(\d+)\]", x).group(1) for x in cur if re.match(r"\[(\d+)\]", x)]
        cur.append(ln)
        size += len(ln) + 1
        mm = re.match(r"\[(\d+)\]", ln)
        if mm:
            ids.append(mm.group(1))
    if cur:
        chunks.append(Chunk(str(getattr(conv, "id", "")), len(chunks), "\n".join(cur), ids))
    audit.chunks = len(chunks)
    audit.chars_out = sum(len(c.text) for c in chunks)
    return chunks, audit
