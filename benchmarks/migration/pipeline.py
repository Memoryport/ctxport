"""Migration-loss experiment pipeline: build each method's context Z for a persona, ask a reader, score.

Works on memsynth personas (<dir>/home/ctxport.db + questions.jsonl). All model calls go through llm.call, so they
are isolated and cached; everything else is deterministic.

Methods (B = character budget):
  none            empty context (floor)
  recent@B        newest user messages that fit
  bm25@B          per question: BM25 over dated user sentences, filled to B (needs query-time retrieval)
  summary@B       one model call over all user text (chunked hierarchically above SUMMARY_CHUNK chars)
  rolling@B       summary updated slice by slice (old summary + new slice -> new summary), as an assistant's
                  memory would be maintained over time
  chmd-det@B      L1 cards by the extractor, deterministic L2, budget render without dates
  chmd-detT@B     same, every line dated [YYYY-MM]
  chmd-llm@B      L2 merged by the extractor model, dated budget render
  full            all user text (ceiling; infeasible at real scale)
"""
from __future__ import annotations

import json
import os
import math
import re
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "memsynth"))

import llm  # noqa: E402
import score as MS  # noqa: E402  (memsynth scorer)
from ctxport import distill as D  # noqa: E402
from ctxport.extract import user_texts  # noqa: E402
from ctxport.store import Store  # noqa: E402

SUMMARY_CHUNK = int(os.environ.get("MIGRATION_SUMMARY_CHUNK", "120000"))
PARALLEL = int(os.environ.get("MIGRATION_PARALLEL", "6"))


# ------------------------------------------------------------------ persona data

class Persona:
    def __init__(self, d: Path):
        self.dir = Path(d)
        self.id = self.dir.name
        self.questions = [json.loads(x) for x in open(self.dir / "questions.jsonl", encoding="utf-8")]
        st = Store(self.dir / "home" / "ctxport.db")
        rows = st.conversation_rows(order="created_at ASC")
        self.convs = [c for c in (st.get_conversation(r["id"]) for r in rows) if c is not None]
        st.close()
        self._msgs = None

    def user_messages(self) -> list:
        """[(ts, platform, lean text)] oldest first; code and long pastes shortened as for the L1 input."""
        if self._msgs is None:
            out = []
            for c in self.convs:
                mine = set(user_texts(c))
                for m in c.messages:
                    if m.role == "user" and m.kind == "message" and m.text in mine:
                        t = " ".join(D.lean_text(m.text).split())
                        if t:
                            out.append((m.created_at or c.created_at or 0, c.platform, t))
            out.sort(key=lambda x: x[0])
            self._msgs = out
        return self._msgs


def _day(ts) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(ts)) if ts else "?"


def dated_text(msgs: list) -> str:
    return "\n".join(f"[{_day(ts)}] {t}" for ts, _, t in msgs)


# ------------------------------------------------------------------ L1 cards (grouped, cached per extractor)

def _tag(backend: str) -> str:
    return re.sub(r"[^A-Za-z0-9.-]+", "_", backend)


# The extraction prompt the first rounds used (before facts mentioned in passing were asked for). Kept so the
# baseline CHMD numbers stay reproducible; version "v2" uses the current distill.LEAN_PROMPT.
LEAN_V1 = D.LEAN_PROMPT.split("- Facts the user mentions IN PASSING")[0] + (
    '- "durable": false for one-off task details that will not matter in a month.\n- Never include passwords'
    + D.LEAN_PROMPT.split("- Never include passwords", 1)[1])


def build_cards(p: Persona, extractor: str, convs=None, log=None, version: str = "v1") -> dict:
    convs = p.convs if convs is None else convs
    path = p.dir / (f"cards-{_tag(extractor)}.json" if version == "v1" else f"cards-{_tag(extractor)}-{version}.json")
    template = LEAN_V1 if version == "v1" else D.LEAN_PROMPT
    cards = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    todo = [(c, D.lean_input(c)) for c in convs if c.id not in cards]
    todo = [(c, t) for c, t in todo if "USER:" in t]
    groups = D.lean_groups(todo)
    system = llm.STRICT + " " + D.LEAN_SYSTEM

    def one(group):
        try:
            r = llm.call(extractor, D.lean_prompt(group, template), system=system)
            raw = llm.parse_json(r["text"])
        except Exception as e:  # noqa: BLE001
            return group, {}, {"error": str(e)[:200]}
        by = {str(c.get("id")).strip().upper(): c for c in raw.get("cards") or [] if isinstance(c, dict)}
        return group, by, r

    for attempt in range(2):
        with ThreadPoolExecutor(PARALLEL) as ex:
            results = list(ex.map(one, groups))
        missing = []
        for group, by, r in results:
            if log is not None and isinstance(r, dict) and "usage" in r and not r.get("cached"):
                log["input"] += r["usage"]["input"]
                log["output"] += r["usage"]["output"]
                log["calls"] += 1
            for k, (conv, text) in enumerate(group, 1):
                c = by.get(f"C{k}")
                if c is None:
                    missing.append((conv, text))
                    continue
                card = D._clean_card(c)
                card.update({"title": conv.title, "platform": conv.platform,
                             "date": conv.updated_at or conv.created_at})
                cards[conv.id] = card
        path.write_text(json.dumps(cards, ensure_ascii=False), encoding="utf-8")
        if not missing:
            break
        groups = [[x] for x in missing]   # retry one conversation per call
    return cards


RECALL_PROMPT = """Below are several conversations between the USER and an AI assistant, each starting with
"=== C<k> ===", and after each one the facts about the user ALREADY extracted from it. Find facts about the USER
that the conversation states but the list MISSES: things mentioned in passing (relatives and friends with their
jobs, places lived or visited, pets, allergies, instruments, languages, devices, schools, employers), every item of a
list ("I've been to X and Y"), previous values that changed ("I used to live in Z"), and stated preferences about
how the assistant should answer. Skip hypotheticals, wishes, other people's plans and negated statements. Do not
repeat facts already listed. Return ONLY JSON:
{"cards": [{"id": "C1", "facts": [{"text": "...", "category": "identity|work|study|preference|project|tooling|goal|constraint|general", "durable": true}]}]}
(an empty "facts" list when nothing is missing)."""


def recall_cards(p: Persona, extractor: str, log=None) -> dict:
    """v3 = v2 cards plus a second 'what did the first pass miss' call per group of conversations."""
    path = p.dir / f"cards-{_tag(extractor)}-v3.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    base = build_cards(p, extractor, log=log, version="v2")
    items = [(c, D.lean_input(c)) for c in p.convs if c.id in base]
    groups = D.lean_groups(items)
    system = llm.STRICT + " " + D.LEAN_SYSTEM

    def one(group):
        parts = [RECALL_PROMPT]
        for k, (conv, text) in enumerate(group, 1):
            have = "\n".join(f"  - {f['text']}" for f in base[conv.id].get("facts", [])) or "  (none)"
            parts.append(f"\n=== C{k} ===\n{D.card_prompt(conv, text, 1, 1)}\nALREADY EXTRACTED:\n{have}")
        try:
            r = llm.call(extractor, "\n".join(parts), system=system)
            raw = llm.parse_json(r["text"])
        except Exception:  # noqa: BLE001
            return group, {}
        if log is not None and not r.get("cached"):
            log["input"] += r["usage"]["input"]
            log["output"] += r["usage"]["output"]
            log["calls"] += 1
        return group, {str(c.get("id")).strip().upper(): c for c in raw.get("cards") or [] if isinstance(c, dict)}

    cards = {k: dict(v, facts=list(v.get("facts", []))) for k, v in base.items()}
    with ThreadPoolExecutor(PARALLEL) as ex:
        for group, by in ex.map(one, groups):
            for k, (conv, _) in enumerate(group, 1):
                extra = D._clean_card({"summary": "", "facts": (by.get(f"C{k}") or {}).get("facts") or []})["facts"]
                cards[conv.id]["facts"] += extra
    path.write_text(json.dumps(cards, ensure_ascii=False), encoding="utf-8")
    return cards


VERIFY_PROMPT = """Below are several conversations between the USER and an AI assistant, each starting with
"=== C<k> ===", and after each one numbered facts that were extracted about the USER. Check every fact against its
conversation. A fact is KEEP only if the conversation shows it is true of the user themself, as the user said or
confirmed it. Mark DROP when the fact is really about someone else (a friend's pet, a sister's job, a colleague's
city), is hypothetical or a wish ("if I moved to...", "I'd love to learn..."), is negated ("I'm not allergic to..."),
is only something the assistant suggested, or is not in the conversation at all. When a fact is about another person,
KEEP it only if it says so (e.g. "The user's sister is a pharmacist"). Return ONLY JSON:
{"verdicts": {"C1": {"1": "KEEP", "2": "DROP"}, "C2": {...}}}"""


def verify_cards(p: Persona, extractor: str, log=None, base: str = "v3") -> dict:
    """v7: v3 facts, each checked against its conversation; facts judged not to be true of the user are removed."""
    path = p.dir / f"cards-{_tag(extractor)}-v7.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    cards = recall_cards(p, extractor, log=log) if base == "v3" else build_cards(p, extractor, log=log, version=base)
    items = [(c, D.lean_input(c)) for c in p.convs if c.id in cards and cards[c.id].get("facts")]
    groups = D.lean_groups(items)
    system = llm.STRICT + " " + D.LEAN_SYSTEM

    def one(group):
        parts = [VERIFY_PROMPT]
        for k, (conv, text) in enumerate(group, 1):
            facts = "\n".join(f"  {i}. {f['text']}" for i, f in enumerate(cards[conv.id]["facts"], 1))
            parts.append(f"\n=== C{k} ===\n{D.card_prompt(conv, text, 1, 1)}\nFACTS:\n{facts}")
        try:
            r = llm.call(extractor, "\n".join(parts), system=system)
            v = llm.parse_json(r["text"]).get("verdicts") or {}
        except Exception:  # noqa: BLE001 - keep everything when the check fails
            return group, {}
        if log is not None and not r.get("cached"):
            log["input"] += r["usage"]["input"]
            log["output"] += r["usage"]["output"]
            log["calls"] += 1
        return group, v

    out = {k: dict(v, facts=list(v.get("facts", []))) for k, v in cards.items()}
    dropped = 0
    with ThreadPoolExecutor(PARALLEL) as ex:
        for group, v in ex.map(one, groups):
            for k, (conv, _) in enumerate(group, 1):
                verdict = v.get(f"C{k}") or {}
                keep = []
                for i, f in enumerate(out[conv.id]["facts"], 1):
                    if str(verdict.get(str(i), "KEEP")).upper().startswith("DROP"):
                        dropped += 1
                    else:
                        keep.append(f)
                out[conv.id]["facts"] = keep
    path.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


def canonical(cards: dict, merger: str = None, log=None, guard: bool = False) -> list:
    facts = D.collect_facts(None, cards, include_memories=False)
    chat = None
    if merger:
        def chat(system, user):
            r = llm.call(merger, user, system=llm.STRICT + "\n\n" + system)
            if log is not None and not r.get("cached"):
                log["input"] += r["usage"]["input"]
                log["output"] += r["usage"]["output"]
                log["calls"] += 1
            return r["text"]
    return D.merge_facts(facts, chat, D.RunLog(), guard=guard)


def render(canon: list, budget, dated: bool = True) -> tuple:
    """Importance-greedy selection (as distill.render_budget) with optional date tags. Returns (text, ids)."""
    def line(c):
        return (f"- [{D._d(c['last'])}] {c['text']}" if dated and c.get("last") else f"- {c['text']}") + "\n"
    ranked = sorted(canon, key=lambda c: -D.importance(c))
    chosen, used = [], 0
    for c in ranked:
        n = len(line(c))
        if budget is not None and used + n > budget:
            continue
        chosen.append(c)
        used += n
    order = {k: i for i, k in enumerate(D.CATEGORIES)}
    chosen.sort(key=lambda c: (order.get(c["category"], 99), c.get("last") or 0))
    return "".join(line(c) for c in chosen), [c["id"] for c in chosen]


# ------------------------------------------------------------------ baselines

def recent(p: Persona, budget: int) -> str:
    out, used = [], 0
    for ts, _, t in reversed(p.user_messages()):
        s = f"[{_day(ts)}] {t}\n"
        if used + len(s) > budget:
            if used:
                break
            continue
        out.append(s)
        used += len(s)
    return "".join(reversed(out))


def _tokens(s: str) -> list:
    s = s.lower()
    words = re.findall(r"[a-z0-9+#.]+", s)
    han = re.findall(r"[一-鿿]+", s)
    return words + [h[i:i + 2] for h in han for i in range(max(1, len(h) - 1))]


class BM25:
    def __init__(self, docs: list, k1: float = 1.2, b: float = 0.75):
        self.docs = docs
        self.toks = [Counter(_tokens(d)) for d in docs]
        self.len = [sum(t.values()) for t in self.toks]
        self.avg = sum(self.len) / max(1, len(self.len))
        df = Counter(w for t in self.toks for w in t)
        n = len(docs)
        self.idf = {w: math.log(1 + (n - f + 0.5) / (f + 0.5)) for w, f in df.items()}
        self.k1, self.b = k1, b

    def rank(self, query: str) -> list:
        q = set(_tokens(query))
        scores = []
        for i, t in enumerate(self.toks):
            s = 0.0
            for w in q:
                f = t.get(w)
                if f:
                    s += self.idf[w] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * self.len[i] / self.avg))
            if s > 0:
                scores.append((s, i))
        return [i for _, i in sorted(scores, reverse=True)]


def bm25_contexts(p: Persona, budget: int, questions: list) -> dict:
    sents = []
    for ts, _, t in p.user_messages():
        for s in re.split(r"(?<=[。！？!?.])\s*", t):
            if len(s.strip()) > 3:
                sents.append(f"[{_day(ts)}] {s.strip()}")
    idx = BM25(sents)
    out = {}
    for q in questions:
        text, used = [], 0
        for i in idx.rank(q["question"]["en"] + " " + q["question"]["zh"]):
            s = sents[i] + "\n"
            if used + len(s) > budget:
                continue
            text.append(s)
            used += len(s)
        out[q["id"]] = "".join(text)
    return out


SUMMARY_PROMPT = """Below is everything a user wrote to AI assistants over a long period, one message per line with
its date. Write a profile of this user that a NEW assistant will receive as its only memory of them. Hard limit:
{budget} characters (count them; stay under). Keep concrete, specific facts (names, places, tools, projects,
preferences, plans). When something changed over time, give the current value and the previous one with dates
("now X (since 2025-03); before: Y"). Do not invent anything. Output only the profile text."""

CHUNK_PROMPT = """Below is one part of everything a user wrote to AI assistants, one message per line with its date.
Write dense notes of every fact about the user in it (identity, work, study, places, people, tools, projects,
preferences, plans), with the date each was stated; when a fact changes, keep both values with dates. At most
{budget} characters. Do not invent anything. Output only the notes."""

UPDATE_PROMPT = """You maintain a short memory profile of a user for an AI assistant. Below is the CURRENT PROFILE
and then NEW MESSAGES the user wrote since (one per line, dated). Write the updated profile: add new facts, update
values that changed (keep the previous value with dates), keep what is still true. Hard limit: {budget} characters.
Do not invent anything. Output only the profile text."""


def _fit(text: str, budget: int) -> str:
    return text if len(text) <= budget else text[:budget]


def summary(p: Persona, budget: int, backend: str, log=None, msgs=None) -> str:
    text = dated_text(p.user_messages() if msgs is None else msgs)

    def ask(prompt, body):
        r = llm.call(backend, body, system=llm.STRICT + "\n\n" + prompt)
        if log is not None and not r.get("cached"):
            log["input"] += r["usage"]["input"]
            log["output"] += r["usage"]["output"]
            log["calls"] += 1
        return r["text"].strip()

    while len(text) > SUMMARY_CHUNK:   # hierarchical: notes per chunk, again on the notes until they fit
        lines, parts, cur = text.split("\n"), [], []
        size = 0
        for ln in lines:
            if size + len(ln) > SUMMARY_CHUNK and cur:
                parts.append("\n".join(cur))
                cur, size = [], 0
            cur.append(ln)
            size += len(ln) + 1
        if cur:
            parts.append("\n".join(cur))
        per = max(2000, min(8000, 4 * budget // max(1, len(parts)) * 2))
        with ThreadPoolExecutor(PARALLEL) as ex:
            notes = list(ex.map(lambda b: ask(CHUNK_PROMPT.format(budget=per), b), parts))
        new = "\n\n".join(f"(notes, part {i + 1})\n{n}" for i, n in enumerate(notes))
        if len(new) > 0.8 * len(text):
            # notes did not shrink (the model wrote notes about as long as each chunk): without a cut the loop
            # replays the same cached calls forever. Only this case changes; converging histories are unaffected.
            new = "\n\n".join(f"(notes, part {i + 1})\n{_fit(n, per)}" for i, n in enumerate(notes))
        text = new
    return _fit(ask(SUMMARY_PROMPT.format(budget=budget), text), budget)


def rolling(p: Persona, budget: int, backend: str, slices: int = 4, log=None) -> list:
    """Profiles after each slice; the last is what the assistant holds at the end."""
    msgs = p.user_messages()
    cut = [msgs[len(msgs) * i // slices:len(msgs) * (i + 1) // slices] for i in range(slices)]
    prof, out = "", []
    for k, part in enumerate(cut):
        if k == 0:
            prof = summary(p, budget, backend, log, msgs=part)
        else:
            body = f"CURRENT PROFILE:\n{prof}\n\nNEW MESSAGES:\n{dated_text(part)}"
            if len(body) > SUMMARY_CHUNK * 1.5:
                body = body[: int(SUMMARY_CHUNK * 1.5)]
            r = llm.call(backend, body, system=llm.STRICT + "\n\n" + UPDATE_PROMPT.format(budget=budget))
            if log is not None and not r.get("cached"):
                log["input"] += r["usage"]["input"]
                log["output"] += r["usage"]["output"]
                log["calls"] += 1
            prof = _fit(r["text"].strip(), budget)
        out.append(prof)
    return out


# ------------------------------------------------------------------ reader

READER_PROMPT = """Below are notes about a person, then questions about that person. Answer every question from the
notes only, as briefly as possible (a name, value or short list). If the notes do not say, answer exactly UNKNOWN.
If the notes give an older and a newer value, "current"/"now" means the newer one. Return ONLY a JSON object mapping
each question id to its answer string."""


def read(backend: str, context: str, questions: list, lang: str = "en", batch: int = 60) -> dict:
    out = {}
    for s in range(0, len(questions), batch):
        part = questions[s:s + batch]
        qs = "\n".join(f'{q["id"]}: {q["question"][lang]}' for q in part)
        body = f"NOTES:\n<<<\n{context or '(no notes)'}\n>>>\n\nQUESTIONS:\n{qs}"
        for attempt in range(2):
            try:
                r = llm.call(backend, body + ("" if attempt == 0 else "\n\n(Return valid JSON only.)"),
                             system=llm.STRICT + "\n\n" + READER_PROMPT)
                d = llm.parse_json(r["text"])
                out.update({str(k): str(v) for k, v in d.items()})
                break
            except Exception:  # noqa: BLE001
                continue
    return out


def read_each(backend: str, contexts: dict, questions: list, lang: str = "en", batch: int = 8) -> dict:
    """Per-question contexts (retrieval): several (context, question) blocks per call; a batch whose reply does not
    parse is split in half and retried."""
    out = {}
    pending = [questions[s:s + batch] for s in range(0, len(questions), batch)]
    while pending:
        part = pending.pop(0)
        blocks = "\n\n".join(f'### {q["id"]}\nNOTES:\n<<<\n{contexts[q["id"]] or "(no notes)"}\n>>>\nQUESTION: '
                             f'{q["question"][lang]}' for q in part)
        for attempt in range(2):
            try:
                r = llm.call(backend, blocks, system=llm.STRICT + "\n\n" + READER_PROMPT +
                             " Each question has its own notes; use only those.")
                d = llm.parse_json(r["text"])
                out.update({str(k): str(v) for k, v in d.items()})
                break
            except Exception:  # noqa: BLE001
                if attempt == 1 and len(part) > 1:
                    pending += [part[:len(part) // 2], part[len(part) // 2:]]
    return out


WRITE_PROMPT = """Below is a list of canonical facts about a user, each with the month it was last mentioned and how
many times it came up (xN). Write the profile a NEW assistant will receive as its only memory of this user. Hard
limit: {budget} characters (stay under). Prioritise who the user is, their current situation, people, places,
tools, projects and stated preferences over one-off task details. When facts conflict, the latest is current: say
so and keep the previous value with dates ("now X (2026-01); before: Y"). Do not invent anything. Output only the
profile text."""


def chmd_write(canon: list, budget: int, backend: str, log=None) -> str:
    """CHMD L3/L4 by the model: write a budgeted profile from the L2 facts (reads |L2| chars, not the history)."""
    ranked = sorted(canon, key=lambda c: -D.importance(c))
    listing, used = [], 0
    for c in ranked:
        ln = f"- [{D._d(c.get('last'))}] (x{c.get('count', 1)}) {c['text']}"
        if used + len(ln) > SUMMARY_CHUNK:
            break
        listing.append(ln)
        used += len(ln) + 1
    r = llm.call(backend, "\n".join(listing), system=llm.STRICT + "\n\n" + WRITE_PROMPT.format(budget=budget))
    if log is not None and not r.get("cached"):
        log["input"] += r["usage"]["input"]
        log["output"] += r["usage"]["output"]
        log["calls"] += 1
    return _fit(r["text"].strip(), budget)


DENSE_PROMPT = """Below is a list of canonical facts about a user, each with the month it was last mentioned and how
many times it came up (xN). Write the memory a NEW assistant will receive as its only knowledge of this user. Hard
limit: {budget} characters (stay under). The goal is that the assistant can answer as MANY specific questions about
the user as possible, so:
- Prefer many short specific facts over prose. Use terse "topic: value" lines, several per line separated by "; ".
- Names and specifics beat generalities: people (relation, name, job), places lived and visited, school, work,
  pets, allergies, instruments, languages, devices, tools, projects, preferences, plans.
- Gather same-kind facts into one list ("Visited: Norway, Vietnam, Mexico"), so nothing repeated takes room twice.
- When values changed, give the current one and the previous one with months ("Lives: Lyon (2026-02); before Oslo").
- Drop one-off task details first. Do not invent anything. Output only the memory text."""


FILL_PROMPT = """You are extending a memory about a user. Below: the CURRENT MEMORY ({used} of {budget} characters), then
facts that are NOT in it yet. Rewrite the memory so it keeps everything it has AND adds as many of the missing facts
as fit, in the same terse "topic: value; ..." style, merging into existing lines where they belong. Keep previous
values of things that changed, with months. Hard limit {budget} characters; aim for {target}+. Do not invent
anything. Output only the memory text."""


def chmd_dense2(canon: list, budget: int, backend: str, log=None, writer=None) -> str:
    """Dense writer that uses its budget: if the first draft is short, a second call adds the facts it left out
    (judged by a crude word-overlap test, which only decides what to offer the model, not what it keeps)."""
    draft = (writer or chmd_dense)(canon, budget, backend, log)
    if len(draft) >= 0.85 * budget:
        return draft
    low = draft.lower()

    def covered(c):
        words = [w for w in re.findall(r"[A-Za-z][A-Za-z'-]{3,}|[\u4e00-\u9fff]{2,}", c["text"]) if w.lower() not in
                 ("user", "user's", "the user")]
        return bool(words) and sum(w.lower() in low for w in words) / len(words) >= 0.6
    missing = [c for c in sorted(canon, key=lambda c: -D.importance(c)) if not covered(c)]
    if not missing:
        return draft
    listing, used = [], 0
    for c in missing:
        ln = f"- [{D._d(c.get('last'))}] (x{c.get('count', 1)}) {c['text']}"
        if used + len(ln) > SUMMARY_CHUNK // 2:
            break
        listing.append(ln)
        used += len(ln) + 1
    body = f"CURRENT MEMORY:\n<<<\n{draft}\n>>>\n\nMISSING FACTS:\n" + "\n".join(listing)
    r = llm.call(backend, body, system=llm.STRICT + "\n\n" + FILL_PROMPT.format(
        used=len(draft), budget=budget, target=int(0.9 * budget)))
    if log is not None and not r.get("cached"):
        log["input"] += r["usage"]["input"]
        log["output"] += r["usage"]["output"]
        log["calls"] += 1
    out = _fit(r["text"].strip(), budget)
    return out if len(out) > len(draft) else draft


SLOTS_PROMPT = """Below is a list of canonical facts about a user, each with the month it was last mentioned and how
many times it came up (xN). Write the memory a NEW assistant will receive as its only knowledge of this user. Hard
limit: {budget} characters; use most of it. Fill these slots IN THIS ORDER, one line each, terse "slot: value"
(skip a slot only when no fact supports it):
Name | Lives (now; before, with months) | Grew up / hometown | Education | Job and employer (now; before) |
Main project now (and its language/stack; earlier projects) | Family & friends (relation, name, their job/city) |
Own pets | Allergies / diet | Sports & hobbies (now; before) | Favourite food | Languages spoken |
Devices, OS, editor, main programming language (now; before) | How they want answers (style, language; now; before,
with months) | Places travelled | Plans & goals | Other durable facts.
Rules: only facts about the USER go in the user's slots; facts about other people go only under Family & friends
with the person named. Where a value changed, ALWAYS keep the previous one with its month ("now Lyon (2026-02);
before Oslo"). List every item of lists (all places, all languages). Things the user merely asked for help with
(topics of one-off tasks) are NOT interests; leave them out unless room is left over. Do not invent anything.
Output only the memory text."""


def chmd_slots(canon: list, budget: int, backend: str, log=None) -> str:
    """v4 writer: fixed slots, previous values always kept, other people's facts fenced off."""
    ranked = sorted(canon, key=lambda c: -D.importance(c))
    listing, used = [], 0
    for c in ranked:
        ln = f"- [{D._d(c.get('last'))}] (x{c.get('count', 1)}) {c['text']}"
        if used + len(ln) > SUMMARY_CHUNK:
            break
        listing.append(ln)
        used += len(ln) + 1
    r = llm.call(backend, "\n".join(listing), system=llm.STRICT + "\n\n" + SLOTS_PROMPT.format(budget=budget))
    if log is not None and not r.get("cached"):
        log["input"] += r["usage"]["input"]
        log["output"] += r["usage"]["output"]
        log["calls"] += 1
    return _fit(r["text"].strip(), budget)


SLOTS_PROMPT_V5 = SLOTS_PROMPT.replace(
    "Do not invent anything.",
    "A slot with no supporting fact is LEFT OUT entirely: never write \"none\", \"无\", \"not mentioned\" or "
    "\"unknown\". Likes and favourites only when the user said so (cooking or asking about something is not a "
    "favourite). Never put contradicting facts in one line; prefer the one stated more often or more recently. "
    "Do not invent anything.")
_EMPTY = re.compile(r"^\s*[-*]?\s*[^:：]{1,60}[:：]\s*((none|nothing|no|n/?a|unknown)( (specified|mentioned|stated|known|listed|given))?"
                    r"|not (mentioned|specified|stated|known|listed|given)|无|没有|未提及|未知|不详|未说明|未注明|暂无)?"
                    r"\s*[.。]?\s*$", re.I)


def drop_empty_slots(text: str) -> str:
    """Remove slot lines whose value is empty or a 'none' placeholder (a reader would read 'none' as a claim)."""
    return "\n".join(ln for ln in text.splitlines() if ln.strip() and not _EMPTY.match(ln))


def chmd_slots5(canon: list, budget: int, backend: str, log=None) -> str:
    """v5 = slot writer with empty slots left out, then the budget-filling call, then empty-slot removal."""
    def writer(c, b, be, lg):
        ranked = sorted(c, key=lambda x: -D.importance(x))
        listing, used = [], 0
        for x in ranked:
            ln = f"- [{D._d(x.get('last'))}] (x{x.get('count', 1)}) {x['text']}"
            if used + len(ln) > SUMMARY_CHUNK:
                break
            listing.append(ln)
            used += len(ln) + 1
        r = llm.call(be, "\n".join(listing), system=llm.STRICT + "\n\n" + SLOTS_PROMPT_V5.format(budget=b))
        if lg is not None and not r.get("cached"):
            lg["input"] += r["usage"]["input"]
            lg["output"] += r["usage"]["output"]
            lg["calls"] += 1
        return drop_empty_slots(_fit(r["text"].strip(), b))
    return drop_empty_slots(chmd_dense2(canon, budget, backend, log, writer=writer))



# --- review ablations (2026-11-29) -------------------------------------------------------------------------------
_SLOT_LIST = SLOTS_PROMPT[SLOTS_PROMPT.index("Fill these slots"):SLOTS_PROMPT.index("Rules:")]
AUTO_SLOTS_PROMPT_V5 = SLOTS_PROMPT_V5.replace(
    _SLOT_LIST,
    "First choose 8 to 16 short headings that fit THESE facts (do not use a predefined list; derive them from what\n"
    "the facts are about), then write one line per heading, terse \"heading: value\".\n")


def chmd_auto5(canon: list, budget: int, backend: str, log=None) -> str:
    """chmd5 with headings the model derives from the facts instead of the fixed slot list (tests whether the gain
    comes from slots that mirror the generator's fact taxonomy)."""
    def writer(c, b, be, lg):
        ranked = sorted(c, key=lambda x: -D.importance(x))
        listing, used = [], 0
        for x in ranked:
            ln = f"- [{D._d(x.get('last'))}] (x{x.get('count', 1)}) {x['text']}"
            if used + len(ln) > SUMMARY_CHUNK:
                break
            listing.append(ln)
            used += len(ln) + 1
        r = llm.call(be, "\n".join(listing), system=llm.STRICT + "\n\n" + AUTO_SLOTS_PROMPT_V5.format(budget=b))
        if lg is not None and not r.get("cached"):
            lg["input"] += r["usage"]["input"]
            lg["output"] += r["usage"]["output"]
            lg["calls"] += 1
        return drop_empty_slots(_fit(r["text"].strip(), b))
    return drop_empty_slots(chmd_dense2(canon, budget, backend, log, writer=writer))


SUMMARY_FILL_PROMPT = """You are extending a memory about a user. Below: the CURRENT MEMORY ({used} of {budget}
characters), then the SOURCE (the user's messages or notes about them). Rewrite the memory so it keeps everything it
has AND adds as many further durable facts about the user from the source as fit. Hard limit {budget} characters; aim
for {target}+. Do not invent anything. Output only the memory text."""


def summary_fill(p: Persona, budget: int, backend: str, log=None) -> str:
    """The summary baseline with the same budget-filling step chmd5 gets: if the summary uses under 85% of the
    budget, one more call extends it from the same source the summary was written from."""
    draft = summary(p, budget, backend, log)
    if len(draft) >= 0.85 * budget:
        return draft
    text = dated_text(p.user_messages())
    while len(text) > SUMMARY_CHUNK:        # the same notes the summary read (cached calls)
        lines, parts, cur, size = text.split("\n"), [], [], 0
        for ln in lines:
            if size + len(ln) > SUMMARY_CHUNK and cur:
                parts.append("\n".join(cur))
                cur, size = [], 0
            cur.append(ln)
            size += len(ln) + 1
        if cur:
            parts.append("\n".join(cur))
        per = max(2000, min(8000, 4 * budget // max(1, len(parts)) * 2))
        with ThreadPoolExecutor(PARALLEL) as ex:
            notes = list(ex.map(lambda b: llm.call(backend, b, system=llm.STRICT + "\n\n" + CHUNK_PROMPT.format(
                budget=per))["text"].strip(), parts))
        new = "\n\n".join(f"(notes, part {i + 1})\n{n}" for i, n in enumerate(notes))
        if len(new) > 0.8 * len(text):
            new = "\n\n".join(f"(notes, part {i + 1})\n{_fit(n, per)}" for i, n in enumerate(notes))
        text = new
    r = llm.call(backend, f"CURRENT MEMORY:\n<<<\n{draft}\n>>>\n\nSOURCE:\n{text}",
                 system=llm.STRICT + "\n\n" + SUMMARY_FILL_PROMPT.format(used=len(draft), budget=budget,
                                                                        target=int(0.9 * budget)))
    if log is not None and not r.get("cached"):
        log["input"] += r["usage"]["input"]
        log["output"] += r["usage"]["output"]
        log["calls"] += 1
    out = _fit(r["text"].strip(), budget)
    return out if len(out) > len(draft) else draft


# --- v10: attribution pass (review: wrong answers) -------------------------------------------------------------------
SLOTS_PROMPT_V10 = SLOTS_PROMPT_V5.replace(
    "Languages spoken |", "Languages the user speaks |").replace(
    "How they want answers (style, language; now; before,\nwith months)",
    "How they want the assistant to answer (style; reply language; now; before,\nwith months)")
ATTRIBUTION_PROMPT = """Below is a profile of a USER, one "slot: value" line each, and then the facts it was written
from. Each user slot answers a question about the USER ("my pet", "what am I allergic to", "my favourite food", "my
sister"). Check every value:
- A value about ANOTHER person or their things (a neighbour's parrot, a roommate's favourite dish, a friend's job)
  does not belong in a user slot: move it to one line "Other people: ..." with the relation named.
- A value that only resembles the slot does not belong there: avoiding or not eating something is not an allergy;
  cooking, ordering or asking about a dish is not a favourite food; a place visited is not a hometown; a language the
  user speaks is not their reply preference. Move such values to "Other durable facts" in plain words.
- Keep every other value exactly as it is, with its months. Do not delete facts, do not add facts.
Hard limit {budget} characters. Output only the corrected profile lines."""


def chmd_attr10(canon: list, budget: int, backend: str, log=None) -> str:
    """v10 = chmd5 with clearer slot names, then an attribution pass that moves values about other people (and
    near-miss values) out of the user's slots instead of deleting them."""
    def writer(c, b, be, lg):
        listing = _listing(c)
        r = llm.call(be, "\n".join(listing), system=llm.STRICT + "\n\n" + SLOTS_PROMPT_V10.format(budget=b))
        _log(lg, r)
        return drop_empty_slots(_fit(r["text"].strip(), b))
    draft = drop_empty_slots(chmd_dense2(canon, budget, backend, log, writer=writer))
    r = llm.call(backend, f"PROFILE:\n<<<\n{draft}\n>>>\n\nFACTS:\n" + "\n".join(_listing(canon)),
                 system=llm.STRICT + "\n\n" + ATTRIBUTION_PROMPT.format(budget=budget))
    _log(log, r)
    out = drop_empty_slots(_fit(r["text"].strip(), budget))
    # the pass only moves values; an answer much shorter than the draft means it dropped content: keep the draft
    return out if len(out) >= 0.8 * len(draft) else draft


def _listing(c: list) -> list:
    ranked = sorted(c, key=lambda x: -D.importance(x))
    listing, used = [], 0
    for x in ranked:
        ln = f"- [{D._d(x.get('last'))}] (x{x.get('count', 1)}) {x['text']}"
        if used + len(ln) > SUMMARY_CHUNK:
            break
        listing.append(ln)
        used += len(ln) + 1
    return listing


def _log(lg, r) -> None:
    if lg is not None and not r.get("cached"):
        lg["input"] += r["usage"]["input"]
        lg["output"] += r["usage"]["output"]
        lg["calls"] += 1


# --- v11: explicit "never mentioned" line + budget-adaptive body (after H5) ---------------------------------------
NEVER_PROMPT = """Below are facts about a user, each with an id like c12. For EVERY topic in this list, give the ids of the
facts that state it about the USER themselves, in any language (facts about other people, hypotheticals, wishes and
negated statements do not count): name; where they live; hometown; education; job; current project; sister; brother;
parents; partner; children; own pets; allergies; diet; sports and hobbies; favourite food; languages spoken; musical
instruments; devices and tools; preferred answer style; preferred reply language; places travelled; plans.
Return ONLY JSON {"topics": {"<topic>": ["c12", ...], ...}} with every topic as a key; use an empty list only when you
have checked every fact and none states it."""
_NEVER_TOPICS = ("name", "where they live", "hometown", "education", "job", "current project", "sister", "brother",
                 "parents", "partner", "children", "own pets", "allergies", "diet", "sports and hobbies",
                 "favourite food", "languages spoken", "musical instruments", "devices and tools",
                 "preferred answer style", "preferred reply language", "places travelled", "plans")


def never_line(canon: list, backend: str, log=None) -> str:
    """One line naming the personal topics no canonical fact supports, so a reader can decline instead of guessing
    from a near-miss value (a neighbour's pet, a dish the user cooked). The model must cite fact ids for every topic;
    a topic counts as never mentioned only if it cites none (and the reply covers the topic at all)."""
    ranked = sorted(canon, key=lambda x: -D.importance(x))
    listing, used = [], 0
    for i, x in enumerate(ranked, 1):
        ln = f"c{i}: {x['text']}"
        if used + len(ln) > SUMMARY_CHUNK:
            break
        listing.append(ln)
        used += len(ln) + 1
    r = llm.call(backend, "\n".join(listing), system=llm.STRICT + "\n\n" + NEVER_PROMPT)
    _log(log, r)
    try:
        got = {str(k).strip().lower(): v for k, v in (llm.parse_json(r["text"]).get("topics") or {}).items()}
    except Exception:  # noqa: BLE001 - no line rather than a wrong one
        return ""
    topics = [t for t in _NEVER_TOPICS if t in got and isinstance(got[t], list) and not got[t]]
    return f"Never mentioned by the user (answer UNKNOWN if asked): {', '.join(topics)}." if topics else ""


def chmd_v11(canon: list, budget: int, backend: str, log=None, body: str = "auto") -> str:
    """v11 = the never-mentioned line plus a body chosen by budget: the slot writer (chmd5) when the budget is tight,
    the canonical facts listed by importance when it is loose (H4: the list had fewer wrong answers at 4,000)."""
    line = never_line(canon, backend, log)
    room = budget - (len(line) + 1 if line else 0)
    kind = body if body != "auto" else ("slots" if budget <= 2000 else "list")
    text = chmd_slots5(canon, room, backend, log) if kind == "slots" else render(canon, room, True)[0]
    return (text.rstrip() + ("\n" + line if line else ""))[:budget]


# --- v12: per-fact compression that keeps attribution (tight budgets) ---------------------------------------------
COMPRESS_PROMPT = """Below are facts about a user, each with an id like c12. Rewrite EACH fact as one very short phrase
(at most about 10 words) that keeps WHO it is about and every specific value: names, places, numbers, months, previous
values. Examples: "user lives: Lyon (since 2026-02; before Oslo)", "user's sister Iris: pharmacist", "neighbour's parrot:
Waffle (not the user's)", "user allergic to: penicillin", "user wants: step-by-step answers". Do not merge facts, do
not drop any, do not add anything. Return ONLY JSON {"c1": "phrase", "c2": "phrase", ...} with every id."""


def compress_facts(canon: list, backend: str, log=None, batch: int = 120) -> list:
    """Each canonical fact rewritten as a short phrase that keeps its subject (attribution) and specifics; a fact the
    model skips keeps its original text."""
    out = []
    for s0 in range(0, len(canon), batch):
        part = canon[s0:s0 + batch]
        listing = "\n".join(f"c{i}: {x['text']}" for i, x in enumerate(part, 1))
        r = llm.call(backend, listing, system=llm.STRICT + "\n\n" + COMPRESS_PROMPT)
        _log(log, r)
        try:
            got = llm.parse_json(r["text"]) or {}
        except Exception:  # noqa: BLE001
            got = {}
        for i, x in enumerate(part, 1):
            ph = " ".join(str(got.get(f"c{i}") or "").split())
            out.append(dict(x, text=ph if 3 <= len(ph) <= len(x["text"]) + 20 else x["text"]))
    return out


def chmd_v12(canon: list, budget: int, backend: str, log=None) -> str:
    """v12 = never-mentioned line + canonical facts compressed one by one (attribution kept), listed by importance
    with their month, truncated to the budget. No writer merges facts, so a value cannot move to the wrong person."""
    line = never_line(canon, backend, log)
    room = budget - (len(line) + 1 if line else 0)
    text = render(compress_facts(canon, backend, log), room, True)[0]
    return (text.rstrip() + ("\n" + line if line else ""))[:budget]

GROUNDED_SUFFIX = ("\nEvery fact in the list has an id like c12. End EVERY line with the ids of the facts it uses, in "
                   "square brackets, e.g. \"Lives: now Lyon (2026-02); before Oslo [c3,c12]\".")
AUDIT_PROMPT = """Below is a draft profile of a user, each line ending with the ids of the facts it is based on, and
then those facts. Check every value in every line against its facts and the slot it is in. Delete a value (or the
whole line) when: no listed fact supports it; it is in the wrong slot (a university is not a hometown; a dish the user
asked how to cook is not their favourite food; something the user asked for help with is not a hobby); it is about
someone else but placed in the user's own slot; or it says "none"/"not specified". Keep everything else exactly,
including the ids. Output only the corrected profile lines."""
_IDS = re.compile(r"\s*\[(?:c\d+(?:\s*,\s*c\d+)*)\]")


def chmd_grounded(canon: list, budget: int, backend: str, log=None) -> str:
    """v8 writer: slot profile whose lines cite L2 ids, audited line by line against the cited facts by a second
    call, then the ids are stripped (the cited facts stay inspectable in the annotated version)."""
    by_id = {c["id"]: c for c in canon}

    def count(r):
        if log is not None and not r.get("cached"):
            log["input"] += r["usage"]["input"]
            log["output"] += r["usage"]["output"]
            log["calls"] += 1

    def listing(cs, limit):
        out, used = [], 0
        for c in sorted(cs, key=lambda x: -D.importance(x)):
            ln = f"- {c['id']} [{D._d(c.get('last'))}] (x{c.get('count', 1)}) {c['text']}"
            if used + len(ln) > limit:
                break
            out.append(ln)
            used += len(ln) + 1
        return out

    room = int(budget * 1.25)   # the ids take room; they are stripped at the end
    r = llm.call(backend, "\n".join(listing(canon, SUMMARY_CHUNK)),
                 system=llm.STRICT + "\n\n" + SLOTS_PROMPT_V5.format(budget=room) + GROUNDED_SUFFIX)
    count(r)
    draft = r["text"].strip()
    cited = sorted({i for m in re.findall(r"\[(c\d+(?:\s*,\s*c\d+)*)\]", draft) for i in re.split(r"\s*,\s*", m)}
                   & set(by_id), key=lambda x: int(x[1:]))
    if cited:
        facts = "\n".join(f"- {i}: {by_id[i]['text']}" for i in cited)
        a = llm.call(backend, f"DRAFT PROFILE:\n<<<\n{draft}\n>>>\n\nFACTS:\n{facts}",
                     system=llm.STRICT + "\n\n" + AUDIT_PROMPT)
        count(a)
        audited = a["text"].strip()
        if audited and len(audited) > 0.3 * len(draft):
            draft = audited
    text = drop_empty_slots(_IDS.sub("", draft))
    return drop_empty_slots(_fit(text, budget))


def chmd_slots2(canon: list, budget: int, backend: str, log=None) -> str:
    """Slot writer, then the budget-filling second call."""
    return chmd_dense2(canon, budget, backend, log, writer=chmd_slots)


def chmd_dense(canon: list, budget: int, backend: str, log=None) -> str:
    """Coverage-first written L3/L4: terse, grouped, dated where values changed."""
    ranked = sorted(canon, key=lambda c: -D.importance(c))
    listing, used = [], 0
    for c in ranked:
        ln = f"- [{D._d(c.get('last'))}] (x{c.get('count', 1)}) {c['text']}"
        if used + len(ln) > SUMMARY_CHUNK:
            break
        listing.append(ln)
        used += len(ln) + 1
    r = llm.call(backend, "\n".join(listing), system=llm.STRICT + "\n\n" + DENSE_PROMPT.format(budget=budget))
    if log is not None and not r.get("cached"):
        log["input"] += r["usage"]["input"]
        log["output"] += r["usage"]["output"]
        log["calls"] += 1
    return _fit(r["text"].strip(), budget)


# ------------------------------------------------------------------ scoring helpers

def contained(q: dict, z: str):
    """Is the gold answer in the context (normalised alias containment)? None for count/abstain questions."""
    kind = q.get("answer_kind", "value")
    if kind in ("unknown", "count") or not q.get("answer"):
        return None
    t = MS.norm(z)
    if kind == "list":
        return all(MS.any_hit(item, t) for item in q["answer"])
    return MS.any_hit(q["answer"], t)


def judge(q: dict, answer) -> dict:
    if answer is None:
        return {"correct": False, "trap": False, "missing": True}
    r = MS.judge(q, answer)
    t = MS.norm(answer)
    r["abstained"] = bool(MS.ABSTAIN.search(t))
    return r


# --- A-CHMD upstream: information-preserving L0 + structured extraction (l0s) ------------------------------------
def struct_cards(p: Persona, extractor: str, log=None) -> dict:
    """Cards from achmd.preprocess (no length drops) + achmd.extract (structured, evidence-validated). Cached as
    cards-<tag>-l0s.json: {conversation id: {"facts": [...], "date": ts, "audit": {...}}}."""
    from dataclasses import asdict
    from ctxport.achmd import extract as AX
    from ctxport.achmd.preprocess import preprocess
    path = p.dir / f"cards-{_tag(extractor)}-l0s.json"
    cards = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    todo, chunks = [c for c in p.convs if c.id not in cards], []
    audits = {}
    for conv in todo:
        chs, audit = preprocess(conv)
        audits[conv.id] = asdict(audit)
        chunks += [(conv, ch) for ch in chs]
    facts = {conv.id: [] for conv in todo}
    failed = set()

    def call(group):
        def chat(system, user):
            r = llm.call(extractor, user, system=llm.STRICT + " " + system)
            if log is not None and not r.get("cached"):
                log["input"] += r["usage"]["input"]
                log["output"] += r["usage"]["output"]
                log["calls"] += 1
            return r["text"]
        return group, AX.extract_group([ch for _, ch in group], chat)

    groups = AX.pack([ch for _, ch in chunks])
    pairs, i = [], 0
    for g in groups:
        pairs.append(chunks[i:i + len(g)])
        i += len(g)
    for attempt in range(2):
        with ThreadPoolExecutor(PARALLEL) as ex:
            results = list(ex.map(call, pairs))
        retry = []
        for group, got in results:
            for k, (conv, ch) in enumerate(group):
                if k in got:
                    facts[conv.id] += got[k]
                    failed.discard((conv.id, ch.index))
                else:
                    failed.add((conv.id, ch.index))
                    retry.append([(conv, ch)])
        if not retry:
            break
        pairs = retry
    for conv in todo:
        cards[conv.id] = {"facts": facts[conv.id], "date": conv.updated_at or conv.created_at,
                          "audit": audits.get(conv.id, {}),
                          "failed_chunks": sorted(i for cid, i in failed if cid == conv.id)}
    path.write_text(json.dumps(cards, ensure_ascii=False), encoding="utf-8")
    return cards


def canonical_struct(cards: dict, merger: str, log=None) -> list:
    """L2 for structured cards: durable, user-confirmed facts → CHMD merge (id-coverage invariant) → structured
    fields re-attached when every covered source agrees (otherwise left to the schema's text parser)."""
    facts = []
    for cid, card in cards.items():
        for f in card.get("facts", []):
            if not f.get("durable", True):
                continue
            facts.append({**f, "sources": [cid], "first": card.get("date"), "last": card.get("date"), "count": 1})
    for i, f in enumerate(facts, 1):
        f["id"] = f"f{i}"
    by_id = {f["id"]: f for f in facts}
    chat = None
    if merger:
        def chat(system, user):
            r = llm.call(merger, user, system=llm.STRICT + "\n\n" + system)
            if log is not None and not r.get("cached"):
                log["input"] += r["usage"]["input"]
                log["output"] += r["usage"]["output"]
                log["calls"] += 1
            return r["text"]
    canon = D.merge_facts(facts, chat, D.RunLog())
    for c in canon:
        src = [by_id[x] for x in c.get("covers", []) if x in by_id]
        for key in ("subject", "relation", "who", "polarity", "modality"):
            vals = {s.get(key) for s in src}
            if len(vals) == 1 and next(iter(vals)) not in (None, ""):
                c[key] = next(iter(vals))
        if any(s.get("change") for s in src):
            c["change"] = next(s["change"] for s in src if s.get("change"))
    return canon
