"""Second public benchmark: LoCoMo (Maharana et al., 2024), 10 very long two-person conversations, 1,986 questions.

    python benchmarks/migration/locomo.py run     [--model spur:spur-gemma4] [--judge spur:spur-chat-large]
    python benchmarks/migration/locomo.py report

Data: ~/.ctxport/research/public/locomo/locomo10.json. LoCoMo is a dialogue between two people, not a user and an
assistant, so each conversation becomes TWO users: speaker A as "user" (B's turns as the other side), and speaker B
as "user". Every method builds each speaker's memory without seeing any question (retrieval methods excepted). A
question is answered from the memory of the speaker it names; if it names both or neither, both memories are given at
half the budget each. Category 5 (adversarial) questions have no answer in the conversation: correct = abstain.
Categories (LoCoMo release): 1 multi-hop, 2 temporal, 3 open-domain, 4 single-hop, 5 adversarial.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import llm  # noqa: E402
import pipeline as P  # noqa: E402
from ctxport.models import Conversation, Message  # noqa: E402

BASE = Path.home() / ".ctxport" / "research" / "public" / "locomo"
WORK = BASE / "work"
CATS = {1: "multi-hop", 2: "temporal", 3: "open-domain", 4: "single-hop", 5: "adversarial"}
METHODS = ("none", "summary@1400", "summary@4000", "chmd-write@4000", "chmd2-dense@1400", "chmd2-dense@4000")


def _ts(s: str) -> float:
    return time.mktime(time.strptime(s.strip(), "%I:%M %p on %d %B, %Y"))


class Speaker:
    def __init__(self, sample: dict, who: str):
        c = sample["conversation"]
        self.name = c[who]
        self.id = f"{sample['sample_id']}-{who[-1]}"
        self.dir = WORK / self.id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.convs = []
        k = 1
        while f"session_{k}" in c:
            t = _ts(c[f"session_{k}_date_time"])
            msgs = [Message(role="user" if m["speaker"] == self.name else "assistant",
                            text=m["text"] + (f" [shares a photo: {m['blip_caption']}]" if m.get("blip_caption") else ""),
                            created_at=t + i) for i, m in enumerate(c[f"session_{k}"])]
            self.convs.append(Conversation(platform="chatgpt", native_id=f"s{k}", created_at=t, updated_at=t,
                                           messages=msgs))
            k += 1
        self._msgs = None

    def user_messages(self) -> list:
        if self._msgs is None:
            self._msgs = [(m.created_at, "chat", m.text) for c in self.convs for m in c.messages if m.role == "user"]
        return self._msgs


def memories(sp: Speaker, model: str) -> dict:
    f = sp.dir / f"contexts-{P._tag(model)}.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    canon1 = P.canonical(P.build_cards(sp, model, version="v1"), merger=model)
    canon2 = P.canonical(P.build_cards(sp, model, version="v2"), merger=model)
    head = f"(This memory is about {sp.name}, called \"the user\" below.)\n"
    ctx = {"none": ""}
    for b in (1400, 4000):
        ctx[f"summary@{b}"] = head + P.summary(sp, b, model)
        ctx[f"chmd2-dense@{b}"] = head + P.chmd_dense(canon2, b, model)
    ctx["chmd-write@4000"] = head + P.chmd_write(canon1, 4000, model)
    f.write_text(json.dumps(ctx, ensure_ascii=False), encoding="utf-8")
    return ctx


def add_v5(sp: Speaker, model: str, ctx: dict) -> dict:
    if "chmd5@4000" in ctx:
        return ctx
    head = f"(This memory is about {sp.name}, called \"the user\" below.)\n"
    canon3 = P.canonical(P.recall_cards(sp, model), merger=model)
    for b in (1400, 4000):
        ctx[f"chmd5@{b}"] = head + P.chmd_slots5(canon3, b, model)
    (sp.dir / f"contexts-{P._tag(model)}.json").write_text(json.dumps(ctx, ensure_ascii=False), encoding="utf-8")
    return ctx


def half(text: str) -> str:
    return text[: max(0, len(text) // 2)]


def bm25(sample: dict, query: str, budget: int) -> str:
    c = sample["conversation"]
    sents, k = [], 1
    while f"session_{k}" in c:
        day = c[f"session_{k}_date_time"]
        for m in c[f"session_{k}"]:
            sents.append(f"[{day}] {m['speaker']}: {m['text']}")
        k += 1
    idx = P.BM25(sents)
    out, used = [], 0
    for i in idx.rank(query):
        s = sents[i] + "\n"
        if used + len(s) > budget:
            continue
        out.append(s)
        used += len(s)
    return "".join(out)


READ = """Below are notes about people from their past conversations, then questions. Answer each from the notes only,
briefly (a name, date, value or short phrase). If the notes do not say, answer exactly UNKNOWN.
Return ONLY a JSON object mapping each question id to its answer string."""

JUDGE = """You grade short answers against gold answers. For each item: "yes" if the answer contains or is
equivalent to the gold answer (dates may be written differently; partial lists are "no"), else "no". If gold is
"(unanswerable)", "yes" only when the answer says it is unknown / not mentioned.
Return ONLY JSON {"grades": {"<id>": "yes"|"no"}}."""


def read_batch(model: str, items: list) -> dict:
    """items: [(qid, context, question)] answered in blocks of up to 10 per call (each with its own notes)."""
    out = {}
    pending = [items[i:i + 10] for i in range(0, len(items), 10)]
    while pending:
        part = pending.pop(0)
        body = "\n\n".join(f"### {q}\nNOTES:\n<<<\n{z or '(no notes)'}\n>>>\nQUESTION: {t}" for q, z, t in part)
        try:
            r = llm.call(model, body, system=llm.STRICT + "\n\n" + READ + " Each question has its own notes.")
            out.update({str(k): str(v) for k, v in llm.parse_json(r["text"]).items()})
        except Exception:  # noqa: BLE001
            if len(part) > 1:
                pending += [part[:len(part) // 2], part[len(part) // 2:]]
    return out


def judge_batch(model: str, items: list) -> dict:
    out = {}
    for i in range(0, len(items), 25):
        part = items[i:i + 25]
        body = "\n".join(f"{k}: Q: {q}\n   gold: {g}\n   answer: {a or '(empty)'}" for k, q, g, a in part)
        for attempt in range(3):
            try:
                g = llm.parse_json(llm.call(model, body, system=llm.STRICT + "\n\n" + JUDGE)["text"])["grades"]
                out.update({k: str(v).lower().startswith("y") for k, v in g.items()})
                break
            except Exception:  # noqa: BLE001
                continue
    return out


def run_sample(sample: dict, model: str, judge: str, only: tuple = ()) -> list:
    a, b = Speaker(sample, "speaker_a"), Speaker(sample, "speaker_b")
    ma, mb = add_v5(a, model, memories(a, model)), add_v5(b, model, memories(b, model))
    rows, items, meta = [], [], {}
    for n, q in enumerate(sample["qa"]):
        qid = f"{sample['sample_id']}-q{n}"
        text = q["question"]
        gold = "(unanswerable)" if q["category"] == 5 else str(q.get("answer"))
        hit_a, hit_b = a.name.lower() in text.lower(), b.name.lower() in text.lower()
        for m in METHODS + ("chmd5@1400", "chmd5@4000"):
            if only and m not in only:
                continue
            if hit_a and not hit_b:
                z = ma[m]
            elif hit_b and not hit_a:
                z = mb[m]
            else:
                z = (half(ma[m]) + "\n\n" + half(mb[m])).strip()
            items.append((f"{qid}|{m}", z, text))
        if not only or "bm25@4000" in only:
            items.append((f"{qid}|bm25@4000", bm25(sample, text, 4000), text))
        for base in ("chmd2-dense", "chmd5"):
            name = f"{base.replace('-dense', '')}+bm25@4000"
            if only and name not in only:
                continue
            mem = ma[f"{base}@1400"] if hit_a and not hit_b else mb[f"{base}@1400"] if hit_b and not hit_a \
                else half(ma[f"{base}@1400"]) + "\n\n" + half(mb[f"{base}@1400"])
            items.append((f"{qid}|{name}", mem + "\n\n## Retrieved\n" + bm25(sample, text, 2600), text))
        meta[qid] = (q["category"], text, gold)
    ans = read_batch(model, items)
    jitems = [(k, meta[k.split("|")[0]][1], meta[k.split("|")[0]][2], ans.get(k)) for k, _, _ in items]
    grades = judge_batch(judge, jitems)
    for k, z, _ in items:
        qid, m = k.split("|")
        rows.append({"qid": qid, "cat": CATS[meta[qid][0]], "method": m, "reader": model, "judge": judge,
                     "answer": ans.get(k), "correct": grades.get(k), "ctx_chars": len(z)})
    return rows


def cmd_run(a) -> None:
    data = json.loads((BASE / "locomo10.json").read_text(encoding="utf-8"))
    out = BASE / f"rows-{P._tag(a.model)}.jsonl"
    done = defaultdict(set)
    if out.exists():
        for r in map(json.loads, open(out, encoding="utf-8")):
            done[r["qid"].rsplit("-q", 1)[0]].add(r["method"])
    allm = set(METHODS) | {"chmd5@1400", "chmd5@4000", "bm25@4000", "chmd2+bm25@4000", "chmd5+bm25@4000"}
    todo = [s for s in data if allm - done[s["sample_id"]]]
    with ThreadPoolExecutor(a.workers) as ex, open(out, "a", encoding="utf-8") as fh:
        def safe(s):
            try:
                return run_sample(s, a.model, a.judge, tuple(sorted(allm - done[s["sample_id"]])))
            except Exception as e:  # noqa: BLE001
                print(f"[locomo] {s['sample_id']} FAILED {str(e)[:120]}", flush=True)
                return []
        for rows in ex.map(safe, todo):
            if not rows:
                continue
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
            fh.flush()
            print(f"[locomo] {rows[0]['qid'].rsplit('-q', 1)[0]} rows={len(rows)}", flush=True)


_UNK = ("unknown", "not mentioned", "not stated", "no information", "")


def cmd_regrade(a) -> None:
    """Rule for abstentions (an UNKNOWN answer is correct only on adversarial questions, so a lenient judge cannot
    reward silence), then each listed judge grades the substantive answers in small batches; the final grade is
    correct only if every judge says so. Writes graded-<reader>.jsonl and prints judge agreement."""
    data = {s["sample_id"]: s for s in json.loads((BASE / "locomo10.json").read_text(encoding="utf-8"))}
    src = BASE / f"rows-{P._tag(a.model)}.jsonl"
    rows = [r for r in map(json.loads, open(src, encoding="utf-8"))]
    meta = {}
    for sid, smp in data.items():
        for n, q in enumerate(smp["qa"]):
            meta[f"{sid}-q{n}"] = (q["question"], "(unanswerable)" if q["category"] == 5 else str(q.get("answer")))
    subst = []
    for r in rows:
        ans = (r.get("answer") or "").strip().strip(".").lower()
        if ans in _UNK or ans.startswith("unknown"):
            r["grade_rule"] = r["cat"] == "adversarial"
        else:
            subst.append(r)
    votes = {}
    for j in a.judges.split(","):
        items = [(f"{r['qid']}|{r['method']}", meta[r["qid"]][0], meta[r["qid"]][1], r["answer"]) for r in subst]
        g = {}
        for i in range(0, len(items), 8):   # small batches: large ones made the judge lenient
            g.update(judge_batch(j, items[i:i + 8]))
        votes[j] = g
    out = BASE / f"graded-{P._tag(a.model)}.jsonl"
    agree = n = 0
    with open(out, "w", encoding="utf-8") as fh:
        for r in rows:
            if "grade_rule" in r:
                r["correct"] = r.pop("grade_rule")
            else:
                k = f"{r['qid']}|{r['method']}"
                vs = [votes[j].get(k) for j in votes]
                if all(v is not None for v in vs):
                    n += 1
                    agree += len(set(vs)) == 1
                r["correct"] = all(bool(v) for v in vs) if all(v is not None for v in vs) else None
                r["votes"] = vs
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(json.dumps({"substantive": len(subst), "both_judged": n, "judge_agreement": round(agree / max(1, n), 3)}))


def cmd_report(a) -> None:
    import analyze as A
    for f in sorted(BASE.glob("graded-*.jsonl")) or sorted(BASE.glob("rows-*.jsonl")):
        rows = [r for r in map(json.loads, open(f, encoding="utf-8")) if r.get("correct") is not None]
        cats = [c for c in CATS.values() if any(r["cat"] == c for r in rows)]
        by = defaultdict(dict)
        cat = {}
        for r in rows:
            by[r["method"]][r["qid"]] = bool(r["correct"])
            cat[r["qid"]] = r["cat"]
        print(f"\n## {f.name}  (questions = {len(cat)}, conversations = {len({q.rsplit('-q', 1)[0] for q in cat})})\n")
        print("| method | all | " + " | ".join(cats) + " |\n|---|---|" + "---|" * len(cats))
        for m, res in sorted(by.items(), key=lambda kv: -sum(kv[1].values()) / len(kv[1])):
            cells = []
            for c in cats:
                v = [res[q] for q in res if cat[q] == c]
                cells.append(f"{100 * sum(v) / len(v):.0f}" if v else "–")
            print(f"| {m} | {100 * sum(res.values()) / len(res):.1f} | " + " | ".join(cells) + " |")
        print("\nPaired, clustered by conversation (10 clusters, exact sign-flip):\n\n| A − B | Δ pts | 95% CI | p |\n"
              "|---|---|---|---|")
        for pair in a.compare.split(","):
            x, y = pair.split(":")
            common = [q for q in by.get(x, {}) if q in by.get(y, {})]
            if not common:
                continue
            res = A.paired([{"persona": q.rsplit("-q", 1)[0], "qid": q, "correct": by[x][q]} for q in common],
                           [{"persona": q.rsplit("-q", 1)[0], "qid": q, "correct": by[y][q]} for q in common])
            print(f"| {x} − {y} | {res['delta']:+.1f} | [{res['ci95'][0]:+.1f}, {res['ci95'][1]:+.1f}] | "
                  f"{res['p']:.3f} |")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--model", default="spur:spur-gemma4")
    r.add_argument("--judge", default="spur:spur-chat-large")
    r.add_argument("--workers", type=int, default=5)
    g = sub.add_parser("regrade")
    g.add_argument("--model", default="spur:spur-gemma4")
    g.add_argument("--judges", default="spur:spur-chat-large,spur:spur-mistral-small")
    p = sub.add_parser("report")
    p.add_argument("--compare", default="chmd5@4000:summary@4000,chmd5@1400:summary@1400,chmd5+bm25@4000:bm25@4000,"
                                        "chmd5+bm25@4000:summary@4000,chmd2-dense@4000:summary@4000,chmd2-dense@1400:summary@1400,"
                                        "chmd2-dense@4000:chmd-write@4000,chmd2+bm25@4000:bm25@4000,"
                                        "chmd2+bm25@4000:summary@4000")
    a = ap.parse_args(argv)
    {"run": cmd_run, "regrade": cmd_regrade, "report": cmd_report}[a.cmd](a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
