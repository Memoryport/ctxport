"""Human audit of the LLM judge on the real-data study (everything stays on this machine).

    python benchmarks/migration/audit.py page [--n 60]     writes ~/.ctxport/research/real/audit.html
    python benchmarks/migration/audit.py score <audit.json>  agreement of the judge with your labels

The sample is stratified by the judge's grade (correct / wrong) and spread over methods, fixed by seed, and excludes
rows where the reader abstained (those are graded by rule). Open the page, mark each row, export audit.json.
"""
from __future__ import annotations

import argparse
import html
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

OUT = Path.home() / ".ctxport" / "research" / "real"


def sample(n: int, seed: int = 7) -> list:
    gold = {q["id"]: q for q in json.loads((OUT / "gold.json").read_text(encoding="utf-8"))
            if q.get("status") != "drop"}
    rows = [r for r in map(json.loads, open(OUT / "graded.jsonl", encoding="utf-8"))
            if r.get("grade") in ("correct", "wrong") and r["qid"] in gold]
    rng = random.Random(seed)
    out = []
    for grade in ("correct", "wrong"):
        by_m = defaultdict(list)
        for r in rows:
            if r["grade"] == grade:
                by_m[r["method"]].append(r)
        ms = sorted(by_m)
        k = 0
        while len([x for x in out if x["grade"] == grade]) < n // 2 and any(by_m.values()):
            m = ms[k % len(ms)]
            k += 1
            if by_m[m]:
                out.append(by_m[m].pop(rng.randrange(len(by_m[m]))))
    rng.shuffle(out)
    return [{"i": i, "qid": r["qid"], "method": r["method"], "reader": r["reader"], "answer": r["answer"],
             "grade": r["grade"], "question": gold[r["qid"]]["question"], "gold": gold[r["qid"]]["answer"]}
            for i, r in enumerate(out)]


PAGE = """<!doctype html><meta charset="utf-8"><title>Judge audit</title>
<style>
body{font:15px/1.5 -apple-system,system-ui,sans-serif;max-width:900px;margin:32px auto;padding:0 16px;color:#1d1d1f}
h1{font-size:22px} .row{border:1px solid #ddd;border-radius:10px;padding:14px 16px;margin:12px 0}
.q{font-weight:600} .k{color:#6e6e73;font-size:13px;width:70px;display:inline-block}
.btns button{margin:8px 8px 0 0;padding:6px 14px;border-radius:8px;border:1px solid #bbb;background:#fff;cursor:pointer}
.btns button.on{background:#1d1d1f;color:#fff;border-color:#1d1d1f}
#bar{position:sticky;top:0;background:#fff;padding:10px 0;border-bottom:1px solid #eee;display:flex;gap:12px;align-items:center}
</style>
<h1>Judge audit — is the answer correct given the gold answer?</h1>
<p>Judge your own facts: mark <b>correct</b> if the answer means the same as the gold answer (or is right about you),
<b>wrong</b> otherwise. The judge's grade is hidden so it does not bias you. Progress saves in this browser.</p>
<div id="bar"><span id="prog"></span><button onclick="exp()">Export audit.json</button></div>
<div id="list"></div>
<script>
const D = __DATA__;
const S = JSON.parse(localStorage.getItem('audit') || '{}');
function draw(){
  const L = document.getElementById('list'); L.innerHTML = '';
  for (const r of D){
    const d = document.createElement('div'); d.className = 'row';
    d.innerHTML = `<div class="q">${r.i+1}. ${r.question}</div>
      <div><span class="k">Gold</span>${r.gold}</div><div><span class="k">Answer</span>${r.answer}</div>
      <div class="btns">${['correct','wrong','unsure'].map(v=>`<button class="${S[r.i]===v?'on':''}" data-v="${v}">${v}</button>`).join('')}</div>`;
    d.querySelectorAll('button').forEach(b=>b.onclick=()=>{S[r.i]=b.dataset.v;localStorage.setItem('audit',JSON.stringify(S));draw();});
    L.appendChild(d);
  }
  document.getElementById('prog').textContent = Object.keys(S).length + ' / ' + D.length + ' marked';
}
function exp(){
  const out = D.map(r=>({i:r.i,qid:r.qid,method:r.method,reader:r.reader,judge:r.grade,human:S[r.i]||null}));
  const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([JSON.stringify(out,null,1)],{type:'application/json'}));
  a.download = 'audit.json'; a.click();
}
draw();
</script>"""


def esc(x) -> str:
    return html.escape(x if isinstance(x, str) else json.dumps(x, ensure_ascii=False))


def cmd_page(a) -> None:
    rows = sample(a.n)
    data = [{**r, "question": esc(r["question"]), "gold": esc(r["gold"]), "answer": esc(r["answer"])} for r in rows]
    f = OUT / "audit.html"
    f.write_text(PAGE.replace("__DATA__", json.dumps(data, ensure_ascii=False).replace("</", "<\\/")),
                 encoding="utf-8")
    f.chmod(0o600)
    print(f, len(rows), Counter(r["grade"] for r in rows))


def cmd_score(a) -> None:
    rows = [r for r in json.loads(Path(a.file).read_text(encoding="utf-8")) if r.get("human") in ("correct", "wrong")]
    n = len(rows)
    agree = sum(r["human"] == r["judge"] for r in rows)
    cx, cy = Counter(r["judge"] for r in rows), Counter(r["human"] for r in rows)
    pe = sum(cx[k] * cy[k] for k in ("correct", "wrong")) / max(1, n * n)
    po = agree / max(1, n)
    kappa = (po - pe) / (1 - pe) if pe < 1 else 1.0
    conf = Counter((r["judge"], r["human"]) for r in rows)
    print(json.dumps({"n": n, "agreement": round(po, 3), "kappa": round(kappa, 3),
                      "judge_correct_human_wrong": conf[("correct", "wrong")],
                      "judge_wrong_human_correct": conf[("wrong", "correct")]}, ensure_ascii=False))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("page")
    p.add_argument("--n", type=int, default=60)
    s = sub.add_parser("score")
    s.add_argument("file")
    a = ap.parse_args(argv)
    {"page": cmd_page, "score": cmd_score}[a.cmd](a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
