"""Tables for the review round: accuracy, wrong-answer rate, penalised score and budget actually used, on rows
re-graded by rescue.py, with persona-paired tests.

    python benchmarks/migration/review.py [--out docs/paper/evidence/review.md]

Penalised score per question: +1 correct, -lam answered and wrong, 0 abstained (lam = 1 and 0.5). Paired tests: per
persona mean difference, persona-cluster bootstrap 95% CI (10,000 resamples, seed 1), Monte Carlo sign flip
(100,000 flips, seed 1, two-sided). H5 follows docs/paper/preregistration-H5.md (Holm over P1, P2).
"""
from __future__ import annotations

import argparse
import json
import random
from collections import defaultdict
from pathlib import Path

R = Path.home() / ".ctxport" / "research" / "synth"
ROWS = "results/spur_spur-gemma4/rows-spur_spur-gemma4.rescued.jsonl"
RULE = "results/spur_spur-gemma4/rows-spur_spur-gemma4.jsonl"


def load(sets, rescued=True, split=None):
    rows = []
    for s in sets:
        f = R / s / (ROWS if rescued else RULE)
        for line in open(f, encoding="utf-8"):
            r = json.loads(line)
            if split and r.get("split") != split:
                continue
            r["persona"] = f"{s}-{r['persona']}"
            rows.append(r)
    return rows


def wrong(r) -> bool:
    return (not r["correct"]) and (not r.get("abstained")) and r["answer"] is not None


def per_persona(rows, method, lam=None):
    """lam None: accuracy; otherwise penalised score."""
    by = defaultdict(list)
    for r in rows:
        if r["method"] == method:
            by[r["persona"]].append((1 if r["correct"] else 0) if lam is None else
                                    (1 if r["correct"] else (-lam if wrong(r) else 0)))
    return {k: sum(v) / len(v) for k, v in by.items()}


def paired(rows, a, b, lam=None, flips=100_000):
    A, B = per_persona(rows, a, lam), per_persona(rows, b, lam)
    ks = sorted(set(A) & set(B))
    d = [A[k] - B[k] for k in ks]
    if not d:
        return None
    rng = random.Random(1)
    boots = sorted(sum(rng.choice(d) for _ in d) / len(d) for _ in range(10_000))
    obs = abs(sum(d))
    rng = random.Random(1)
    hits = sum(abs(sum(x if rng.random() < 0.5 else -x for x in d)) >= obs - 1e-12 for _ in range(flips))
    return {"delta": 100 * sum(d) / len(d), "lo": 100 * boots[250], "hi": 100 * boots[9750],
            "p": (hits + 1) / (flips + 1), "w": sum(x > 0 for x in d), "l": sum(x < 0 for x in d), "n": len(d)}


def summary_table(rows, methods):
    out = ["| method | chars | accuracy | wrong | abstained | penalised (λ=1) | penalised (λ=0.5) | re-graded |",
           "|---|---|---|---|---|---|---|---|"]
    for m in methods:
        rs = [r for r in rows if r["method"] == m]
        if not rs:
            continue
        n = len(rs)
        c = sum(r["correct"] for r in rs)
        w = sum(wrong(r) for r in rs)
        ab = sum(bool(r.get("abstained")) for r in rs)
        resc = sum(bool(r.get("rescued")) for r in rs)
        ch = sum(r["ctx_chars"] for r in rs) / n
        out.append(f"| {m} | {ch:.0f} | {100 * c / n:.1f} | {100 * w / n:.1f} | {100 * ab / n:.1f} | "
                   f"{100 * (c - w) / n:.1f} | {100 * (c - 0.5 * w) / n:.1f} | {resc} |")
    return out


def pair_table(rows, pairs, holm=False):
    out = ["| A − B | metric | Δ | 95% CI | p | W/L | n |", "|---|---|---|---|---|---|---|"]
    res = []
    for a, b in pairs:
        for name, lam in (("accuracy", None), ("penalised λ=1", 1.0), ("penalised λ=0.5", 0.5)):
            x = paired(rows, a, b, lam)
            if x:
                res.append((a, b, name, x))
    if holm:   # Holm over the penalised λ=1 tests only (the pre-registered family)
        fam = sorted([t for t in res if t[2] == "penalised λ=1"], key=lambda t: t[3]["p"])
        k = len(fam)
        run = 0.0
        for i, t in enumerate(fam):
            run = max(run, min(1.0, (k - i) * t[3]["p"]))
            t[3]["p_holm"] = run
    for a, b, name, x in res:
        p = f"{x['p']:.2g}" + (f" (Holm {x['p_holm']:.2g})" if "p_holm" in x else "")
        out.append(f"| {a} − {b} | {name} | {x['delta']:+.1f} | [{x['lo']:+.1f}, {x['hi']:+.1f}] | {p} | "
                   f"{x['w']}/{x['l']} | {x['n']} |")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parents[2] / "docs/paper/evidence/review.md")
    a = ap.parse_args()
    L = ["# Review-round tables (rows re-graded by rescue.py; Gemma reader)", ""]

    h5 = load(["H5"])
    L += ["## H5 (pre-registered: P1, P2; Holm over the two penalised tests)", ""]
    L += summary_table(h5, ["none", "summary@1400", "summary-fill@1400", "chmd5@1400", "chmd10@1400",
                            "summary@4000", "summary-fill@4000", "chmd5@4000", "chmd10@4000", "chmd-write@1400",
                            "rolling@1400", "bm25@1400", "bm25@4000"]) + [""]
    L += pair_table(h5, [("chmd5@1400", "summary@1400"), ("chmd10@1400", "chmd5@1400")], holm=True) + [""]
    L += ["Secondary:", ""] + pair_table(h5, [("chmd5@4000", "summary@4000"), ("chmd10@4000", "chmd5@4000"),
                                             ("chmd5@1400", "summary-fill@1400"), ("chmd10@1400", "summary-fill@1400"),
                                             ("chmd5@4000", "summary-fill@4000"), ("chmd10@1400", "summary@1400"),
                                             ("chmd5@1400", "chmd-write@1400")]) + [""]
    h5r = load(["H5"], rescued=False)
    L += ["Rule-only scoring (no re-grading):", ""] + pair_table(h5r, [("chmd5@1400", "summary@1400"),
                                                                      ("chmd10@1400", "chmd5@1400")]) + [""]

    h6 = load(["H6"])
    L += ["## H6 (pre-registered: P1 chmd11@4000 > summary-fill@4000, P2 > summary@4000; Holm over the two)", ""]
    L += summary_table(h6, ["none", "summary@1400", "summary-fill@1400", "chmd5@1400", "chmd11@1400", "summary@4000",
                            "summary-fill@4000", "chmd5@4000", "chmd3-list@4000", "chmd11@4000", "bm25@4000"]) + [""]
    L += pair_table(h6, [("chmd11@4000", "summary-fill@4000"), ("chmd11@4000", "summary@4000")], holm=True) + [""]
    L += ["Secondary:", ""] + pair_table(h6, [("chmd11@4000", "chmd5@4000"), ("chmd11@4000", "chmd3-list@4000"),
                                             ("chmd5@1400", "summary@1400"), ("chmd5@1400", "summary-fill@1400"),
                                             ("chmd11@1400", "chmd5@1400")]) + [""]
    L += ["Rule-only:", ""] + pair_table(load(["H6"], rescued=False), [("chmd11@4000", "summary-fill@4000"),
                                                                       ("chmd11@4000", "summary@4000")]) + [""]

    pool = load(["H3", "H4"])
    L += ["## H3 + H4 pooled (160 personas), re-graded", ""]
    L += summary_table(pool, ["summary@1400", "chmd5@1400", "chmd-write@1400", "chmd2-dense@1400", "rolling@1400",
                              "bm25@1400", "summary@4000", "chmd5@4000", "bm25@4000"]) + [""]
    L += pair_table(pool, [("chmd5@1400", "summary@1400"), ("chmd5@4000", "summary@4000"),
                           ("chmd5@1400", "chmd-write@1400")]) + [""]
    poolr = load(["H3", "H4"], rescued=False)
    L += ["Rule-only:", ""] + pair_table(poolr, [("chmd5@1400", "summary@1400"), ("chmd5@4000", "summary@4000")]) + [""]

    h4 = load(["H4"])
    L += ["## H4 ablations (100 personas), re-graded", ""]
    L += summary_table(h4, [f"{m}@{b}" for b in (1400, 4000) for m in
                            ("chmd-llm", "chmd-dense", "chmd1-slots5", "chmd3-list", "chmd3-fill", "chmd5",
                             "chmd5-auto", "summary", "summary-fill")]) + [""]
    L += pair_table(h4, [("chmd5@1400", "chmd3-fill@1400"), ("chmd5@1400", "chmd5-auto@1400"),
                         ("chmd5@1400", "chmd1-slots5@1400"), ("chmd5@1400", "chmd3-list@1400"),
                         ("chmd3-list@4000", "chmd5@4000"), ("chmd3-list@4000", "summary-fill@4000"),
                         ("summary-fill@1400", "summary@1400"), ("chmd5@1400", "summary-fill@1400")]) + [""]

    s = load(["S"], split="dev")
    L += ["## S development split: chmd10 (attribution pass)", ""]
    L += summary_table(s, ["summary@1400", "chmd5@1400", "chmd10@1400", "chmd8@1400", "summary@4000", "chmd5@4000",
                           "chmd10@4000"]) + [""]
    L += pair_table(s, [("chmd10@1400", "chmd5@1400"), ("chmd10@1400", "summary@1400")]) + [""]
    L += ["S development split: chmd11 / chmd12 (after H5)", ""]
    L += summary_table(s, ["chmd11@1400", "chmd12@1400", "chmd3-list@4000", "chmd11@4000", "chmd11s@4000",
                           "chmd12@4000"]) + [""]
    L += pair_table(s, [("chmd11@4000", "summary@4000"), ("chmd11@4000", "chmd5@4000"), ("chmd11@1400", "chmd5@1400"),
                        ("chmd12@1400", "chmd5@1400")]) + [""]

    a.out.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
