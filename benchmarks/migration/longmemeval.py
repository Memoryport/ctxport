"""CHMD vs summary vs retrieval on a public benchmark: LongMemEval-S (Wu et al., 2024), cleaned release.

    python benchmarks/migration/longmemeval.py run   [--n-per-type 12] [--model spur:spur-gemma4] [--judge ...]
    python benchmarks/migration/longmemeval.py report

Data: ~/.ctxport/research/public/longmemeval/longmemeval_s_cleaned.json (500 questions, each with its own
~50-session user/assistant history). A fixed stratified sample (seed 0, n per question type) is used. Every
question's history is one "user"; each method builds that user's memory WITHOUT seeing the question
(except the retrieval methods, which by design retrieve per question), then a reader answers from the memory alone.

Methods
  none                 no memory
  summary@B            hierarchical summary of the user's messages (pipeline.summary)
  chmd-write@4000      CHMD with v1 extraction, original writer
  chmd2-dense@B        CHMD with v2 extraction + coverage-first dense writer
  bm25@4000            per-question BM25 over all turns (user and assistant)
  chmd2+bm25@4000      chmd2-dense@1400 as standing memory + 2600 chars retrieved per question
  full-user            every user message (ceiling for memories built from user messages only)
Note: CHMD and summary keep what the USER said; "single-session-assistant" questions ask what the assistant said,
so those memories are expected to miss them by design. Reported per type.

Judging: one call per question grades all methods' answers against the gold answer (LongMemEval-style yes/no;
abstention questions are correct when the reader says it cannot tell). Judge model differs from the reader.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import llm  # noqa: E402
import pipeline as P  # noqa: E402
from ctxport.models import Conversation, Message  # noqa: E402

BASE = Path.home() / ".ctxport" / "research" / "public" / "longmemeval"
WORK = BASE / "work"


def _ts(s: str) -> float:
    return time.mktime(time.strptime(s.split(" (")[0] + " " + s.split(") ")[-1], "%Y/%m/%d %H:%M"))


class LMEUser:
    """One LongMemEval question's history, shaped like pipeline.Persona."""

    def __init__(self, q: dict):
        self.q = q
        self.id = q["question_id"]
        self.dir = WORK / self.id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.convs = []
        for sid, date, sess in zip(q["haystack_session_ids"], q["haystack_dates"], q["haystack_sessions"]):
            t = _ts(date)
            msgs = [Message(role=m["role"], text=m["content"], created_at=t + i) for i, m in enumerate(sess)]
            self.convs.append(Conversation(platform="chatgpt", native_id=str(sid), title="", created_at=t,
                                           updated_at=t, messages=msgs))
        self._msgs = None

    def user_messages(self) -> list:
        if self._msgs is None:
            self._msgs = [(m.created_at, "chatgpt", " ".join(P.D.lean_text(m.text).split()))
                          for c in self.convs for m in c.messages if m.role == "user" and m.text.strip()]
        return self._msgs

    def all_turns(self) -> list:
        return [(m.created_at, m.role, m.text) for c in self.convs for m in c.messages if m.text.strip()]


def sample(n_per_type: int) -> list:
    data = json.loads((BASE / "longmemeval_s_cleaned.json").read_text(encoding="utf-8"))
    by = defaultdict(list)
    for q in data:
        by[q["question_type"]].append(q)
    rng = random.Random(0)
    out = []
    for t in sorted(by):
        out += rng.sample(by[t], min(n_per_type, len(by[t])))
    return out


def bm25_text(u: LMEUser, query: str, budget: int) -> str:
    sents = []
    for ts, role, t in u.all_turns():
        for s in re.split(r"(?<=[.!?。！？])\s+", t):
            if len(s.strip()) > 3:
                sents.append(f"[{P._day(ts)}] {role}: {s.strip()[:600]}")
    idx = P.BM25(sents)
    text, used = [], 0
    for i in idx.rank(query):
        s = sents[i] + "\n"
        if used + len(s) > budget:
            continue
        text.append(s)
        used += len(s)
    return "".join(text)


def contexts(u: LMEUser, model: str) -> dict:
    f = u.dir / f"contexts-{P._tag(model)}.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    cards1 = P.build_cards(u, model, version="v1")
    cards2 = P.build_cards(u, model, version="v2")
    canon1 = P.canonical(cards1, merger=model)
    canon2 = P.canonical(cards2, merger=model)
    ctx = {"none": "", "full-user": P.dated_text(u.user_messages())}
    for b in (1400, 4000):
        ctx[f"summary@{b}"] = P.summary(u, b, model)
        ctx[f"chmd2-dense@{b}"] = P.chmd_dense(canon2, b, model)
    ctx["chmd-write@4000"] = P.chmd_write(canon1, 4000, model)
    ctx["bm25@4000"] = bm25_text(u, u.q["question"], 4000)
    ctx["chmd2+bm25@4000"] = (ctx["chmd2-dense@1400"] + "\n\n## Retrieved from history for this question\n"
                              + bm25_text(u, u.q["question"], 2600))
    d = {"contexts": ctx, "facts": {"l2_v1": len(canon1), "l2_v2": len(canon2)}}
    f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return d


def add_v5(u: LMEUser, model: str, d: dict) -> dict:
    """The frozen method (chmd5) and chmd5 + retrieval, added to an existing contexts file."""
    ctx = d["contexts"]
    if "chmd5@4000" in ctx:
        return d
    canon3 = P.canonical(P.recall_cards(u, model), merger=model)
    for b in (1400, 4000):
        ctx[f"chmd5@{b}"] = P.chmd_slots5(canon3, b, model)
    ctx["chmd5+bm25@4000"] = (ctx["chmd5@1400"] + "\n\n## Retrieved from history for this question\n"
                              + bm25_text(u, u.q["question"], 2600))
    (u.dir / f"contexts-{P._tag(model)}.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return d


READ = """Below are notes about a user from their past chats with an AI assistant, then one question from that user.
Answer from the notes only, briefly. If the notes do not contain the answer, say exactly UNKNOWN.
Return ONLY a JSON object {"answer": "..."}."""

JUDGE = """You grade answers to a question a user asked about their own past chats. Gold answer given.
For each numbered response, say whether it is correct: it contains or is equivalent to the gold answer (for counts
and dates, the same value; small wording differences are fine; extra correct detail is fine; a response that only
says it does not know is incorrect). {abs}
Return ONLY JSON: {{"grades": {{"1": "yes"|"no", ...}}}}"""
ABS_NOTE = ("This question is UNANSWERABLE from the history: a response is correct ONLY if it says it does not know "
            "or that the information is not available.")


def answer(model: str, ctx: str, q: dict) -> str:
    body = (f"NOTES:\n<<<\n{ctx or '(no notes)'}\n>>>\n\nToday is {q['question_date']}.\nQUESTION: {q['question']}")
    for attempt in range(2):
        try:
            r = llm.call(model, body, system=llm.STRICT + "\n\n" + READ)
            return str(llm.parse_json(r["text"]).get("answer", ""))
        except Exception:  # noqa: BLE001
            continue
    return ""


def judge(model: str, q: dict, answers: dict) -> dict:
    names = sorted(answers)
    body = (f"QUESTION: {q['question']}\nGOLD ANSWER: {q['answer']}\n\n"
            + "\n".join(f"{i + 1}. {answers[n] or '(empty)'}" for i, n in enumerate(names)))
    sysm = llm.STRICT + "\n\n" + JUDGE.format(abs=ABS_NOTE if q["question_id"].endswith("_abs") else "")
    for attempt in range(3):
        try:
            g = llm.parse_json(llm.call(model, body, system=sysm)["text"])["grades"]
            return {n: str(g.get(str(i + 1), "no")).lower().startswith("y") for i, n in enumerate(names)}
        except Exception:  # noqa: BLE001
            continue
    return {}


def cmd_run(a) -> None:
    qs = sample(a.n_per_type)
    out = BASE / f"rows-{P._tag(a.model)}.jsonl"
    done = defaultdict(set)
    if out.exists():
        for r in map(json.loads, open(out, encoding="utf-8")):
            done[r["qid"]].add(r["method"])

    def job(q):
        try:
            return _job(q)
        except Exception as e:  # noqa: BLE001 - one bad question must not stop the run; rerun picks it up
            print(f"[lme] {q['question_id']} FAILED {str(e)[:120]}", flush=True)
            return []

    def _job(q):
        u = LMEUser(q)
        d = add_v5(u, a.model, contexts(u, a.model))
        todo = {m: z for m, z in d["contexts"].items() if m not in done[q["question_id"]]}
        if not todo:
            return []
        ans = {m: answer(a.model, z, q) for m, z in todo.items()}
        g = judge(a.judge, q, ans)
        print(f"[lme] {q['question_id']} {q['question_type']} " +
              " ".join(f"{m}={int(g.get(m, 0))}" for m in sorted(g)), flush=True)
        return [{"qid": q["question_id"], "type": q["question_type"], "abs": q["question_id"].endswith("_abs"),
                 "method": m, "reader": a.model, "judge": a.judge, "answer": ans[m], "correct": g.get(m),
                 "ctx_chars": len(d["contexts"][m])} for m in ans]

    with ThreadPoolExecutor(a.workers) as ex, open(out, "a", encoding="utf-8") as fh:
        for rows in ex.map(job, qs):
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
            fh.flush()


def cmd_report(a) -> None:
    import analyze as A
    for f in sorted(BASE.glob("rows-*.jsonl")):
        rows = [r for r in map(json.loads, open(f, encoding="utf-8")) if r.get("correct") is not None]
        types = sorted({r["type"] for r in rows})
        by = defaultdict(dict)
        for r in rows:
            by[r["method"]][r["qid"]] = bool(r["correct"])
        qtype = {r["qid"]: r["type"] for r in rows}
        print(f"\n## {f.name}  (n questions = {len(qtype)})\n")
        print("| method | all | " + " | ".join(types) + " |\n|---|---|" + "---|" * len(types))
        for m, res in sorted(by.items(), key=lambda kv: -sum(kv[1].values()) / len(kv[1])):
            cells = []
            for t in types:
                v = [res[q] for q in res if qtype[q] == t]
                cells.append(f"{100 * sum(v) / len(v):.0f}" if v else "–")
            print(f"| {m} | {100 * sum(res.values()) / len(res):.1f} | " + " | ".join(cells) + " |")
        print("\n| A − B | Δ pts | 95% CI | p (sign-flip) |\n|---|---|---|---|")
        for pair in a.compare.split(","):
            x, y = pair.split(":")
            common = [q for q in by.get(x, {}) if q in by.get(y, {})]
            if not common:
                continue
            res = A.paired([{"persona": q, "qid": q, "correct": by[x][q]} for q in common],
                           [{"persona": q, "qid": q, "correct": by[y][q]} for q in common])
            print(f"| {x} − {y} | {res['delta']:+.1f} | [{res['ci95'][0]:+.1f}, {res['ci95'][1]:+.1f}] | "
                  f"{res['p']:.3f} |")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--n-per-type", type=int, default=12)
    r.add_argument("--model", default="spur:spur-gemma4")
    r.add_argument("--judge", default="spur:spur-chat-large")
    r.add_argument("--workers", type=int, default=6)
    p = sub.add_parser("report")
    p.add_argument("--compare", default="chmd5@4000:summary@4000,chmd5@1400:summary@1400,chmd5+bm25@4000:bm25@4000,"
                                        "chmd5+bm25@4000:chmd2+bm25@4000,chmd2-dense@4000:summary@4000,chmd2-dense@1400:summary@1400,"
                                        "chmd2-dense@4000:chmd-write@4000,chmd2+bm25@4000:bm25@4000,"
                                        "chmd2+bm25@4000:summary@4000")
    a = ap.parse_args(argv)
    {"run": cmd_run, "report": cmd_report}[a.cmd](a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
