"""Evidence that the migration-loss experiments were run, and that the reported numbers follow from their raw outputs.

    python benchmarks/migration/evidence.py [--out docs/paper/evidence]

Writes, without sending anything anywhere:
- manifest.json  sha256, size, line count and modification time of every raw result file (synthetic sets, public
                 benchmarks; for the author's real data only hashes and counts, never content);
- calls.json     the model-call log (llm-cache): calls, tokens and first/last time per model, and a single root hash
                 over all cached replies, to be compared with the provider's own bill (SPUR "API spend by model");
- rescore.json   every synthetic answer re-scored from its stored text with the rule-based scorer, and the share that
                 matches the stored "correct" flag (must be 100%);
- headline.md    the headline comparisons recomputed from the raw rows with analyze.paired.
A reader who holds the raw files can rerun this script and must get the same hashes and numbers; the cache also
replays every model call exactly (llm.call returns the stored reply for the same backend, system and prompt).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "memsynth"))
import analyze as A  # noqa: E402
import pipeline as P  # noqa: E402
import score as S  # noqa: E402

R = Path.home() / ".ctxport" / "research"
SETS = ["S", "H", "H2", "H3", "H4", "H5", "H6", "scale-L", "scale-XL"]


def sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def stamp(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def entry(p: Path, root: Path) -> dict:
    st = p.stat()
    n = sum(1 for _ in open(p, "rb")) if p.suffix == ".jsonl" else None
    return {"path": str(p.relative_to(root)), "sha256": sha(p), "bytes": st.st_size, "lines": n,
            "modified": stamp(st.st_mtime)}


def manifest() -> dict:
    out = {}
    for s in SETS:
        d = R / "synth" / s
        if not d.exists():
            continue
        files = sorted(d.glob("results/*/rows-*.jsonl")) + sorted(d.glob("results/*/cost.jsonl")) + \
            sorted(d.glob("results/*/contexts/*.json")) + sorted(d.glob("p*/questions.jsonl")) + \
            sorted(d.glob("p*/conversations.jsonl")) + [d / "manifest.json"]
        out[f"synth/{s}"] = [entry(f, R) for f in files if f.exists()]
    for b in ("longmemeval", "locomo"):
        d = R / "public" / b
        out[f"public/{b}"] = [entry(f, R) for f in sorted(d.glob("*.jsonl"))]
    real = R / "real"     # private: hashes and counts only
    out["real (hash only)"] = [{k: v for k, v in entry(f, R).items()} for f in sorted(real.glob("*.jsonl"))]
    return out


def calls() -> dict:
    per = defaultdict(lambda: {"calls": 0, "input_tokens": 0, "output_tokens": 0, "first": None, "last": None,
                               "with_receipt": 0})
    root = hashlib.sha256()
    for f in sorted((R / "llm-cache").glob("*.json")):
        raw = f.read_bytes()
        root.update(hashlib.sha256(raw).digest())
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        m = per[d.get("backend", "?")]
        u = d.get("usage") or {}
        t = f.stat().st_mtime
        m["calls"] += 1
        m["input_tokens"] += int(u.get("input") or 0)
        m["output_tokens"] += int(u.get("output") or 0)
        m["with_receipt"] += bool(u.get("receipt"))
        m["first"] = min(m["first"] or t, t)
        m["last"] = max(m["last"] or t, t)
    for m in per.values():
        m["first"], m["last"] = stamp(m["first"]), stamp(m["last"])
    return {"root_sha256": root.hexdigest(), "per_backend": dict(sorted(per.items())),
            "note": "Cached replies are de-duplicated by (backend, system, prompt); the provider bill also counts "
                    "retries and failed calls, so billed requests >= cached calls."}


def rescore() -> dict:
    out = {}
    for s in SETS:
        d = R / "synth" / s
        if not d.exists():
            continue
        bank = {q["id"]: q for q in S.load_questions(d)}
        n = same = rescued = 0
        for f in d.glob("results/*/rows-*.jsonl"):
            if f.name.endswith(".rescued.jsonl"):   # derived copy: count its re-gradings, do not re-score it twice
                rescued += sum(bool(json.loads(x).get("rescued")) for x in open(f, encoding="utf-8"))
                continue
            for line in open(f, encoding="utf-8"):
                r = json.loads(line)
                q = bank.get(r["qid"])
                if q is None:
                    continue
                n += 1
                # re-graded files (rescue.py) keep the rule verdict in correct_rule; compare the rule scorer with that
                same += P.judge(q, r["answer"])["correct"] == r["correct"]
        out[s] = {"rows": n, "rescored_identical": same, "share": round(same / n, 6) if n else None,
                  "regraded_by_judges": rescued}
    return out


def headline() -> str:
    lines = ["# Headline comparisons, recomputed from raw rows", "",
             "| set | reader | A − B | Δ pts | 95% CI | p | wins/losses |", "|---|---|---|---|---|---|---|"]
    pairs = [("chmd5@1400", "summary@1400"), ("chmd5@4000", "summary@4000"), ("chmd5@1400", "chmd-write@1400")]
    for s in ("H2", "H3", "H4"):
        for f in sorted((R / "synth" / s / "results").glob("*/rows-*.jsonl")):
            rows = A.load([f], None)
            by = defaultdict(list)
            for r in rows:
                by[r["method"]].append(r)
            for a, b in pairs:
                if a in by and b in by:
                    x = A.paired(by[a], by[b])
                    lines.append(f"| {s} ({f.parent.name}) | {f.stem[5:]} | {a} − {b} | {x['delta']:+.1f} | "
                                 f"[{x['ci95'][0]:+.1f}, {x['ci95'][1]:+.1f}] | {x['p']:.2g} | "
                                 f"{x['wins']}/{x['losses']} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=HERE.parent.parent / "docs" / "paper" / "evidence")
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "calls.json").write_text(json.dumps(calls(), indent=1), encoding="utf-8")
    (a.out / "rescore.json").write_text(json.dumps(rescore(), indent=1), encoding="utf-8")
    (a.out / "headline.md").write_text(headline(), encoding="utf-8")
    (a.out / "manifest.json").write_text(json.dumps(manifest(), indent=1), encoding="utf-8")
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
