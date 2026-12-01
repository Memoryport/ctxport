"""Deterministic A-CHMD-2 development checks (no model calls).

    python benchmarks/migration/achmd2_bench.py repro            # reproduce the A-CHMD-1 defects named in the audit
    python benchmarks/migration/achmd2_bench.py solver           # exact vs greedy vs ranked: time, objective gap
    python benchmarks/migration/achmd2_bench.py contexts --data ~/.ctxport/research/synth/S   # V13/V15 statistics

Writes JSON to stdout. Every number in docs/achmd/DEV_RESULTS.md that is not a reader result comes from this script.
"""
from __future__ import annotations

import argparse
import json
import random
import statistics as st
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))


def repro() -> dict:
    from ctxport.achmd import extract as X1
    from ctxport.achmd import optimize as O1
    from ctxport.achmd.preprocess import preprocess as pre1
    from ctxport.achmd.represent import compress
    from ctxport.achmd2 import optimize as O2
    from ctxport.achmd2.claims import validate_claim
    from ctxport.achmd2.preprocess import preprocess as pre2
    from ctxport.models import Conversation, Message

    out = {}

    class Ch:
        text = "[1] USER: I work as a nurse."
    raw = {"subject": "user", "text": "The user works as a pilot.", "evidence": [], "modality": "fact"}
    v1 = X1.validate_fact(raw, Ch())
    out["v1_empty_evidence_durable"] = v1.get("durable")
    v1b = X1.validate_fact({**raw, "subject": "martian", "evidence": [1]}, Ch())
    out["v1_unknown_subject_coerced_to"] = v1b.get("subject")
    v1c = X1.validate_fact({**raw, "polarity": "maybe", "evidence": [1]}, Ch())
    out["v1_unknown_polarity_coerced_to"] = v1c.get("polarity")

    conv = Conversation(platform="t", native_id="c", messages=[Message(role="user", text="I work as a nurse.", id="m")])
    ch2 = pre2(conv)[0][0]
    out["v2_empty_evidence_state"] = validate_claim({**raw, "predicate": "works_as", "object": "pilot",
                                                     "polarity": "positive", "category": "work"}, ch2).state

    # A-CHMD-1 L0: search for a chunk longer than max_chunk
    worst, example = 0, None
    for seed in range(300):
        r = random.Random(seed)
        msgs = [Message(role=("user" if i % 2 == 0 else "assistant"),
                        text=" ".join(r.choice(["word", "I am", "我住在这里", "x" * r.randint(1, 900)])
                                      for _ in range(r.randint(1, 60))) + ".", id=f"m{i}")
                for i in range(r.randint(1, 10))]
        mc = r.choice([300, 600, 1000])
        chunks, _a = pre1(Conversation(platform="t", native_id=f"c{seed}", messages=msgs), max_chunk=mc)
        over = max((len(c.text) - mc for c in chunks), default=0)
        if over > worst:
            worst, example = over, {"seed": seed, "max_chunk": mc, "longest": over + mc}
        c2, _ = pre2(Conversation(platform="t", native_id=f"c{seed}", messages=msgs), max_chunk=mc)
        assert all(len(c.text) <= mc for c in c2)
    out["v1_l0_max_overflow_chars"] = worst
    out["v1_l0_overflow_example"] = example

    # A-CHMD-1 greedy: a more efficient later frontier step is skipped forever
    items1 = [O1.Item("a", "g", [(10, 10.0, "s"), (20, 40.0, "l")]), O1.Item("b", "g", [(10, 15.0, "s")])]
    g1 = O1.solve_greedy(items1, 30, {})
    items2 = [O2.Item("a", O2.ROOT, [O2.Option("s", 10, 10.0), O2.Option("l", 20, 40.0)]),
              O2.Item("b", O2.ROOT, [O2.Option("s", 10, 15.0)])]
    out["greedy_instance"] = {"v1_greedy": g1.score, "v2_greedy": O2.solve_greedy(items2, 30).score,
                              "exact": O2.solve_exact(items2, 30).score}
    out["v1_compress_drops_time_word"] = compress("The user is currently in Hangzhou.")
    return out


def solver() -> dict:
    from ctxport.achmd2 import optimize as O
    rows = []
    for n in (50, 100, 200, 400):
        for cap in (500, 1400, 4000, 16000):
            r = random.Random(n * 100003 + cap)
            nodes = [O.Node(f"g{k}", O.ROOT, 12) for k in range(9)]
            nodes += [O.Node(f"e{k}", f"g{k % 9}", 25) for k in range(n // 10)]
            items = []
            for i in range(n):
                node = f"e{r.randrange(n // 10)}" if r.random() < 0.2 else f"g{i % 9}"
                full = r.randint(40, 140)
                items.append(O.Item(f"i{i}", node, [
                    O.Option("full", full, r.uniform(0.2, 2.0), node.startswith("e") and False),
                    O.Option("self", int(full * 0.8), r.uniform(0.1, 1.9), not node.startswith("e")),
                    O.Option("tight", int(full * 0.6), r.uniform(0.05, 1.7), not node.startswith("e"))]))
            t0 = time.perf_counter()
            ex = O.solve_exact(items, cap, nodes)
            t1 = time.perf_counter()
            gr = O.solve_greedy(items, cap, nodes)
            t2 = time.perf_counter()
            rk = O.solve_ranked(items, cap, nodes, {it.key: it.options[0].score for it in items})
            rows.append({"facts": n, "capacity": cap, "exact_s": round(t1 - t0, 4), "greedy_s": round(t2 - t1, 5),
                         "exact": round(ex.score, 4), "greedy_gap": round(1 - gr.score / ex.score, 4) if ex.score else 0,
                         "ranked_gap": round(1 - rk.score / ex.score, 4) if ex.score else 0})
    return {"rows": rows}


def contexts(data: Path, extractor: str = "spur_spur-gemma4") -> dict:
    files = sorted((data / "results" / extractor / "contexts").glob("*.json")) or \
        sorted((data / "results").glob("*/contexts/*.json"))
    agg = {}
    for f in files:
        d = json.loads(f.read_text(encoding="utf-8"))
        for k, r in (d.get("achmd2_reports") or {}).items():
            a = agg.setdefault(k, {"n": 0, "selected": [], "chars": [], "rejected": [], "banned": [],
                                   "reopt": [], "anchors": [], "kinds": Counter(), "over": 0})
            a["n"] += 1
            for x, y in (("selected", "selected"), ("chars", "chars"), ("rejected", "rejected"),
                         ("banned", "banned"), ("reopt", "reoptimizations"), ("anchors", "anchors")):
                a[x].append(r[y])
            a["kinds"].update(r.get("kinds") or {})
            a["over"] += int(r["chars"] > int(k.split("@")[1]))
        for k, r in (d.get("achmd_reports") or {}).items():
            a = agg.setdefault("v1:" + k, {"n": 0, "selected": [], "chars": [], "repaired": Counter()})
            a["n"] += 1
            a["selected"].append(r["facts_chosen"])
            a["chars"].append(r["chars"])
            a["repaired"].update(r.get("repaired") or {})
    out = {}
    for k, a in sorted(agg.items()):
        out[k] = {x: (round(st.mean(v), 2) if isinstance(v, list) and v else (dict(v) if isinstance(v, Counter) else v))
                  for x, v in a.items()}
    return {"personas": len(files), "variants": out}


def availability(data: Path, methods: list, split: str = "dev", extractor: str = "spur_spur-gemma4",
                 n_boot: int = 10000) -> dict:
    """Alias availability on *development* questions only (never the test split): share of value questions whose gold
    alias occurs in the context ("available") and share whose trap value occurs without the gold alias ("trap only").
    A diagnostic, not answer accuracy: an alias in the text does not mean a reader can use it, and a paraphrase can
    carry the answer without the alias. Paired persona bootstrap of the difference to the first method."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "memsynth"))
    import score as MS
    per = {m: {} for m in methods}
    for qf in sorted(data.glob("p*/questions.jsonl")):
        pid = qf.parent.name
        cf = data / "results" / extractor / "contexts" / f"{pid}.json"
        if not cf.exists():
            continue
        ctx = json.loads(cf.read_text(encoding="utf-8"))["contexts"]
        qs = [json.loads(x) for x in qf.read_text(encoding="utf-8").splitlines() if x.strip()]
        qs = [q for q in qs if q.get("split") == split and q.get("answer_kind") == "value" and q.get("answer")]
        for m in methods:
            if m not in ctx:
                continue
            t = ctx[m]
            av = [MS.any_hit(q["answer"], t) for q in qs]
            tr = [(not a) and bool(q.get("traps")) and MS.any_hit(q["traps"], t) for q, a in zip(qs, av)]
            per[m][pid] = (sum(av) / len(qs), sum(tr) / len(qs), len(qs))
    base = methods[0]
    out = {}
    for m in methods:
        ps = sorted(set(per[m]) & set(per[base]))
        if not ps:
            continue
        a = [per[m][p][0] for p in ps]
        t = [per[m][p][1] for p in ps]
        d = [per[m][p][0] - per[base][p][0] for p in ps]
        r = random.Random(7)
        boots = sorted(st.mean(r.choice(d) for _ in d) for _ in range(n_boot))
        out[m] = {"personas": len(ps), "questions": sum(per[m][p][2] for p in ps),
                  "available": round(100 * st.mean(a), 1), "trap_only": round(100 * st.mean(t), 1),
                  "diff_vs_" + base: round(100 * st.mean(d), 1),
                  "ci95": [round(100 * boots[int(0.025 * n_boot)], 1), round(100 * boots[int(0.975 * n_boot)], 1)]}
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["repro", "solver", "contexts", "availability"])
    ap.add_argument("--data", type=Path)
    ap.add_argument("--methods", default="")
    a = ap.parse_args()
    if a.what == "availability":
        print(json.dumps(availability(a.data, a.methods.split(",")), ensure_ascii=False, indent=1))
    else:
        res = {"repro": repro, "solver": solver}.get(a.what)
        print(json.dumps(res() if res else contexts(a.data), ensure_ascii=False, indent=1))
