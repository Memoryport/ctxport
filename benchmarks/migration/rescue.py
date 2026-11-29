"""Second-opinion grading of answers the rule-based scorer marked wrong (synthetic sets).

The memsynth scorer needs an alias to appear verbatim, so a paraphrase ("detailed step-by-step explanations" for
"step by step") counts as wrong. Every answered, rule-wrong reply to a non-abstention question is shown to two judges
from families other than the reader's; it is re-graded correct only when both say it states the same fact as the gold
answer and none of the trap values. The same procedure is applied to every method, so the comparison stays fair.

    python benchmarks/migration/rescue.py ROWS.jsonl [ROWS.jsonl ...] --methods a,b --judges spur:spur-chat-large,spur:spur-phi4

Writes <rows>.rescued.jsonl next to each input (all rows; "correct" updated, "correct_rule" kept, "rescued" flag).
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import llm  # noqa: E402

PROMPT = """You check answers in a memory test about one person. For each item: the question, the GOLD answer (several
acceptable forms separated by " / "), values that must NOT appear (TRAPS, may be empty), and a model's ANSWER. Say
"same" only if the answer states the same fact as the gold answer (wording, language and paraphrase may differ; for a
list every gold item must be present and no other item) and contains no trap value. Otherwise say "different" (also
when partly wrong, vaguer, or a different value). Return ONLY JSON {"grades": {"<id>": "same|different"}}."""


def questions(data_dir: Path) -> dict:
    qs = {}
    for f in data_dir.glob("p*/questions.jsonl"):
        for line in open(f, encoding="utf-8"):
            q = json.loads(line)
            qs[q["id"]] = q
    return qs


def judge(model: str, items: list) -> dict:
    body = []
    for k, (q, ans) in enumerate(items):
        gold = " / ".join(map(str, q["answer"])) if isinstance(q["answer"], list) else str(q["answer"])
        body.append(f'#{k}: Q: {q["question"]["en"]}\n   GOLD: {gold}\n   TRAPS: {" / ".join(q.get("traps") or [])}'
                    f'\n   ANSWER: {ans}')
    try:
        r = llm.call(model, "\n".join(body), system=llm.STRICT + "\n\n" + PROMPT)
        g = llm.parse_json(r["text"]).get("grades") or {}
    except Exception:  # noqa: BLE001 - an unparsed batch rescues nothing
        g = {}
    return {k: str(g.get(f"#{k}", g.get(str(k), ""))).strip("# ").lower() == "same" for k in range(len(items))}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("rows", nargs="+", type=Path)
    ap.add_argument("--methods", default="")
    ap.add_argument("--judges", default="spur:spur-chat-large,spur:spur-phi4")
    ap.add_argument("--batch", type=int, default=20)
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()
    want = set(a.methods.split(",")) if a.methods else None
    judges = a.judges.split(",")
    for f in a.rows:
        data_dir = f.parents[2]
        qs = questions(data_dir)
        rows = [json.loads(x) for x in open(f, encoding="utf-8")]
        todo = [i for i, r in enumerate(rows) if (want is None or r["method"] in want) and not r["correct"]
                and not r.get("abstained") and r["answer"] is not None and r["qid"] in qs
                and qs[r["qid"]]["type"] != "abstain"]
        batches = [todo[i:i + a.batch] for i in range(0, len(todo), a.batch)]
        votes = {i: [] for i in todo}

        def run_judge(j):   # the judges run side by side, each with its own pool
            def job(batch):
                return batch, judge(j, [(qs[rows[i]["qid"]], rows[i]["answer"]) for i in batch])
            with ThreadPoolExecutor(a.workers) as ex:
                return list(ex.map(job, batches))
        with ThreadPoolExecutor(len(judges)) as jx:
            for results in jx.map(run_judge, judges):
                for batch, g in results:
                    for k, i in enumerate(batch):
                        votes[i].append(g[k])
        n = 0
        for i, r in enumerate(rows):
            r["correct_rule"] = r["correct"]
            r["rescued"] = bool(i in votes and len(votes[i]) == len(judges) and all(votes[i]))
            if r["rescued"]:
                r["correct"] = True
                n += 1
        out = f.with_suffix(".rescued.jsonl")
        with open(out, "w", encoding="utf-8") as fh:
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"{f.parent.parent.parent.name}: {len(todo)} rule-wrong answers checked, {n} re-graded correct -> {out}",
              flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
