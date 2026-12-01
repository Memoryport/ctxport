"""Run the migration-loss experiment on memsynth personas.

    python benchmarks/migration/run_synth.py --data ~/.ctxport/research/synth/S --extractor claude:haiku \
        --readers claude:haiku,ollama:qwen3.5-9b-uncensored-aggressive:latest [--personas p000,p001] [--stage all]

Stages: contexts (cards, L2, every method's context, offline cost) then read (every reader on every context).
Outputs under <data>/results/<extractor>/: contexts/<persona>.json, cost.jsonl, rows-<reader>.jsonl
(one row per persona × question × method × reader, with correctness, abstention, trap and gold containment).
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pipeline as P  # noqa: E402

BUDGETS = (700, 1400, 4000)


def contexts_for(p: P.Persona, extractor: str, out: Path, rolling: bool) -> dict:
    f = out / "contexts" / f"{p.id}.json"
    old = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    if old.get("_done"):
        return old
    cost = {}

    def counter():
        return {"input": 0, "output": 0, "calls": 0}

    c = cost.setdefault("l1", counter())
    cards = P.build_cards(p, extractor, log=c)
    det = P.canonical(cards)
    cost["l2_merge"] = counter()
    llm_c = P.canonical(cards, merger=extractor, log=cost["l2_merge"])
    ctx = {"none": "", "full": P.dated_text(p.user_messages())}
    ids = {}
    for name, canon, dated in (("chmd-det", det, False), ("chmd-detT", det, True), ("chmd-llm", llm_c, True)):
        ctx[f"{name}@inf"], ids[f"{name}@inf"] = P.render(canon, None, dated)
        for b in BUDGETS:
            ctx[f"{name}@{b}"], ids[f"{name}@{b}"] = P.render(canon, b, dated)
    for b in BUDGETS:
        cost[f"chmd-write@{b}"] = counter()
        ctx[f"chmd-write@{b}"] = P.chmd_write(llm_c, b, extractor, log=cost[f"chmd-write@{b}"])
        ctx[f"recent@{b}"] = P.recent(p, b)
        cost[f"summary@{b}"] = counter()
        ctx[f"summary@{b}"] = P.summary(p, b, extractor, log=cost[f"summary@{b}"])
    if rolling:
        cost["rolling@1400"] = counter()
        profs = P.rolling(p, 1400, extractor, log=cost["rolling@1400"])
        ctx["rolling@1400"] = profs[-1]
    bm = {f"bm25@{b}": P.bm25_contexts(p, b, p.questions) for b in (1400, 4000)}
    d = {"persona": p.id, "contexts": ctx, "bm25": bm, "ids": ids, "cost": cost,
         "facts": {"l1": sum(len(cd["facts"]) for cd in cards.values()), "l2_det": len(det), "l2_llm": len(llm_c),
                   "cards": len(cards), "convs": len(p.convs)},
         "_done": True}
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return d


V2_BUDGETS = (1400, 4000)


def add_v2(p: P.Persona, extractor: str, out: Path) -> dict:
    """Improved CHMD on top of a finished contexts file: v2 extraction (facts mentioned in passing) and the
    coverage-first dense writer. chmd-dense = v1 cards + dense writer, chmd2-write = v2 cards + old writer,
    chmd2-dense = both, so each change is measured on its own."""
    f = out / "contexts" / f"{p.id}.json"
    d = json.loads(f.read_text(encoding="utf-8"))
    if d.get("_v2"):
        return d
    cost = d["cost"]

    def counter():
        return {"input": 0, "output": 0, "calls": 0}

    cost["l1_v2"] = counter()
    cards2 = P.build_cards(p, extractor, log=cost["l1_v2"], version="v2")
    cost["l2_merge_v2"] = counter()
    canon2 = P.canonical(cards2, merger=extractor, log=cost["l2_merge_v2"])
    canon1 = P.canonical(P.build_cards(p, extractor), merger=extractor)   # cached
    ctx = d["contexts"]
    ctx["chmd2-llm@inf"], _ = P.render(canon2, None, True)
    for b in V2_BUDGETS:
        for name, canon, fn in (("chmd-dense", canon1, P.chmd_dense), ("chmd2-write", canon2, P.chmd_write),
                                ("chmd2-dense", canon2, P.chmd_dense)):
            cost[f"{name}@{b}"] = counter()
            ctx[f"{name}@{b}"] = fn(canon, b, extractor, log=cost[f"{name}@{b}"])
    d["facts"]["l1_v2"] = sum(len(cd["facts"]) for cd in cards2.values())
    d["facts"]["l2_llm_v2"] = len(canon2)
    d["_v2"] = True
    f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return d


def add_v3(p: P.Persona, extractor: str, out: Path) -> dict:
    """v3: recall pass on top of v2 extraction, and the budget-filling dense writer.
    chmd2-fill = v2 cards + filling writer; chmd3-dense = v3 cards + dense writer; chmd3-fill = both."""
    f = out / "contexts" / f"{p.id}.json"
    d = json.loads(f.read_text(encoding="utf-8"))
    if d.get("_v3"):
        return d
    cost = d["cost"]

    def counter():
        return {"input": 0, "output": 0, "calls": 0}

    cost["l1_v3"] = counter()
    cards3 = P.recall_cards(p, extractor, log=cost["l1_v3"])
    canon3 = P.canonical(cards3, merger=extractor)
    canon2 = P.canonical(P.build_cards(p, extractor, version="v2"), merger=extractor)
    ctx = d["contexts"]
    ctx["chmd3-llm@inf"], _ = P.render(canon3, None, True)
    for b in V2_BUDGETS:
        for name, canon, fn in (("chmd2-fill", canon2, P.chmd_dense2), ("chmd3-dense", canon3, P.chmd_dense),
                                ("chmd3-fill", canon3, P.chmd_dense2)):
            cost[f"{name}@{b}"] = counter()
            ctx[f"{name}@{b}"] = fn(canon, b, extractor, log=cost[f"{name}@{b}"])
    d["facts"]["l1_v3"] = sum(len(cd["facts"]) for cd in cards3.values())
    d["facts"]["l2_llm_v3"] = len(canon3)
    d["_v3"] = True
    f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return d


def add_v4(p: P.Persona, extractor: str, out: Path) -> dict:
    """v4: slot writer on v3 facts (chmd3-slots) and on v2 facts (chmd2-slots, to see the writer alone)."""
    f = out / "contexts" / f"{p.id}.json"
    d = json.loads(f.read_text(encoding="utf-8"))
    if d.get("_v4"):
        return d
    canon3 = P.canonical(P.recall_cards(p, extractor), merger=extractor)
    canon2 = P.canonical(P.build_cards(p, extractor, version="v2"), merger=extractor)
    for b in V2_BUDGETS:
        for name, canon, fn in (("chmd3-slots", canon3, P.chmd_slots), ("chmd2-slots", canon2, P.chmd_slots),
                                ("chmd3-slotfill", canon3, P.chmd_slots2)):
            d["cost"][f"{name}@{b}"] = {"input": 0, "output": 0, "calls": 0}
            d["contexts"][f"{name}@{b}"] = fn(canon, b, extractor, log=d["cost"][f"{name}@{b}"])
    d["_v4"] = True
    f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return d


def add_v5(p: P.Persona, extractor: str, out: Path) -> dict:
    f = out / "contexts" / f"{p.id}.json"
    d = json.loads(f.read_text(encoding="utf-8"))
    if d.get("_v5"):
        return d
    canon3 = P.canonical(P.recall_cards(p, extractor), merger=extractor)
    for b in V2_BUDGETS:
        d["cost"][f"chmd5@{b}"] = {"input": 0, "output": 0, "calls": 0}
        d["contexts"][f"chmd5@{b}"] = P.chmd_slots5(canon3, b, extractor, log=d["cost"][f"chmd5@{b}"])
    d["_v5"] = True
    f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return d


def add_v9(p: P.Persona, extractor: str, out: Path) -> dict:
    """Review ablations: plain fact list on v3 facts, slot writer on v1 facts, model-derived headings, filled summary."""
    f = out / "contexts" / f"{p.id}.json"
    d = json.loads(f.read_text(encoding="utf-8"))
    if d.get("_v9"):
        return d
    canon3 = P.canonical(P.recall_cards(p, extractor), merger=extractor)
    canon1 = P.canonical(P.build_cards(p, extractor), merger=extractor)
    for b in V2_BUDGETS:
        d["contexts"][f"chmd3-list@{b}"], _ = P.render(canon3, b, True)
        for name, fn in (("chmd1-slots5", lambda b_: P.chmd_slots5(canon1, b_, extractor, log=d["cost"][f"chmd1-slots5@{b_}"])),
                         ("chmd5-auto", lambda b_: P.chmd_auto5(canon3, b_, extractor, log=d["cost"][f"chmd5-auto@{b_}"])),
                         ("summary-fill", lambda b_: P.summary_fill(p, b_, extractor, log=d["cost"][f"summary-fill@{b_}"]))):
            d["cost"][f"{name}@{b}"] = {"input": 0, "output": 0, "calls": 0}
            d["contexts"][f"{name}@{b}"] = fn(b)
    d["contexts"]["chmd3-list@inf"], _ = P.render(canon3, None, True)
    d["_v9"] = True
    f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return d


def add_v10(p: P.Persona, extractor: str, out: Path) -> dict:
    f = out / "contexts" / f"{p.id}.json"
    d = json.loads(f.read_text(encoding="utf-8"))
    if d.get("_v10"):
        return d
    canon3 = P.canonical(P.recall_cards(p, extractor), merger=extractor)
    for b in V2_BUDGETS:
        d["cost"][f"chmd10@{b}"] = {"input": 0, "output": 0, "calls": 0}
        d["contexts"][f"chmd10@{b}"] = P.chmd_attr10(canon3, b, extractor, log=d["cost"][f"chmd10@{b}"])
    d["_v10"] = True
    f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return d


def add_v11(p: P.Persona, extractor: str, out: Path) -> dict:
    f = out / "contexts" / f"{p.id}.json"
    d = json.loads(f.read_text(encoding="utf-8"))
    if d.get("_v11"):
        return d
    canon3 = P.canonical(P.recall_cards(p, extractor), merger=extractor)
    for name, b, body in (("chmd11", 1400, "auto"), ("chmd11", 4000, "auto"), ("chmd11s", 4000, "slots")):
        d["cost"][f"{name}@{b}"] = {"input": 0, "output": 0, "calls": 0}
        d["contexts"][f"{name}@{b}"] = P.chmd_v11(canon3, b, extractor, log=d["cost"][f"{name}@{b}"], body=body)
    if "chmd3-list@4000" not in d["contexts"]:
        d["contexts"]["chmd3-list@4000"], _ = P.render(canon3, 4000, True)
    d["_v11"] = True
    f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return d


def add_v12(p: P.Persona, extractor: str, out: Path) -> dict:
    f = out / "contexts" / f"{p.id}.json"
    d = json.loads(f.read_text(encoding="utf-8"))
    if d.get("_v12"):
        return d
    canon3 = P.canonical(P.recall_cards(p, extractor), merger=extractor)
    for b in V2_BUDGETS:
        d["cost"][f"chmd12@{b}"] = {"input": 0, "output": 0, "calls": 0}
        d["contexts"][f"chmd12@{b}"] = P.chmd_v12(canon3, b, extractor, log=d["cost"][f"chmd12@{b}"])
    d["_v12"] = True
    f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return d


ACHMD_VARIANTS = {   # name -> Config kwargs (A-CHMD, deterministic, no model calls)
    "achmd": {},
    "achmd-legacyU": {"utility": "legacy"},
    "achmd-uniformU": {"utility": "uniform"},
    "achmd-flat": {"layout": "flat", "header": False},
    "achmd-full": {"reps": "full"},
    "achmd-greedy": {"solver": "greedy"},
    "achmd-abst": {"unknown": "abstain"},
    "achmd-lam0": {"lam": 0.0},
    "achmd-lam3": {"lam": 3.0},
}


def add_v13(p: P.Persona, extractor: str, out: Path) -> dict:
    """A-CHMD variants on the recall-pass canonical facts (the same L1/L2 as chmd5/chmd11)."""
    from ctxport.achmd import Config, build
    f = out / "contexts" / f"{p.id}.json"
    d = json.loads(f.read_text(encoding="utf-8"))
    if d.get("_v13"):
        return d
    canon3 = P.canonical(P.recall_cards(p, extractor), merger=extractor)
    ref = max((c.get("last") or 0) for c in canon3) if canon3 else None
    d.setdefault("achmd_reports", {})
    for name, kw in ACHMD_VARIANTS.items():
        for b in (1400, 2000, 4000):
            text, rep = build(canon3, b, Config(reference_time=ref, **kw))
            d["contexts"][f"{name}@{b}"] = text
            d["achmd_reports"][f"{name}@{b}"] = {k: getattr(rep, k) for k in
                                                 ("config_hash", "facts_eligible", "facts_chosen", "representations",
                                                  "chars", "objective", "repaired", "issues")}
    d["_v13"] = True
    f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return d


def add_v14(p: P.Persona, extractor: str, out: Path) -> dict:
    """A-CHMD with its own upstream: information-preserving L0 + structured extraction (one pass, no recall)."""
    from ctxport.achmd import Config, build
    f = out / "contexts" / f"{p.id}.json"
    d = json.loads(f.read_text(encoding="utf-8"))
    if d.get("_v14"):
        return d
    d["cost"]["l1_l0s"] = {"input": 0, "output": 0, "calls": 0}
    d["cost"]["l2_l0s"] = {"input": 0, "output": 0, "calls": 0}
    cards = P.struct_cards(p, extractor, log=d["cost"]["l1_l0s"])
    canon = P.canonical_struct(cards, extractor, log=d["cost"]["l2_l0s"])
    ref = max((c.get("last") or 0) for c in canon) if canon else None
    d.setdefault("achmd_reports", {})
    for b in (1400, 2000, 4000):
        for name, kw in (("achmd-s", {}), ("achmd-s-full", {"reps": "full"})):
            text, rep = build(canon, b, Config(reference_time=ref, **kw))
            d["contexts"][f"{name}@{b}"] = text
            d["achmd_reports"][f"{name}@{b}"] = {"facts_eligible": rep.facts_eligible, "facts_chosen": rep.facts_chosen,
                                                 "chars": rep.chars, "repaired": rep.repaired}
        d["contexts"][f"chmd-s-list@{b}"], _ = P.render(canon, b, True)
    aud = [c.get("audit", {}) for c in cards.values()]
    d["l0s_audit"] = {k: sum(a.get(k, 0) for a in aud) for k in ("chars_in", "chars_out", "chunks",
                                                                  "self_statements_lifted", "duplicates_dropped",
                                                                  "confirmations_with_context")}
    d["facts"]["l1_l0s"] = sum(len(c.get("facts", [])) for c in cards.values())
    d["facts"]["l2_l0s"] = len(canon)
    d["_v14"] = True
    f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return d


ACHMD2_VARIANTS = {  # name -> achmd2.Config kwargs; each isolates one change against achmd2 (the full method)
    "achmd2": {},
    "achmd2-v1util": {"estimator": "v1"},          # A-CHMD-1 utility surrogate
    "achmd2-noent": {"entities": False},           # no entity anchors
    "achmd2-notemp": {"temporal": False},          # no temporal status resolution
    "achmd2-nosem": {"semantic": False},           # no semantic candidate checks
    "achmd2-self": {"header": False},              # self-contained lines only (no header-dependent forms)
    "achmd2-greedy": {"solver": "greedy"},
    "achmd2-abst": {"unknown": "abstain"},
}
ACHMD2_BUDGETS = (500, 1000, 1400, 2000, 3000, 4000, 8000)


def add_v15(p: P.Persona, extractor: str, out: Path) -> dict:
    """A-CHMD-2 renderer variants on the same recall-pass canonical facts as chmd5/chmd11/achmd (deterministic)."""
    from ctxport.achmd2 import ALGORITHM_VERSION, Config, build
    f = out / "contexts" / f"{p.id}.json"
    d = json.loads(f.read_text(encoding="utf-8"))
    if d.get("_v15") == ALGORITHM_VERSION:            # rebuilt only when the algorithm version changes
        return d
    if d.get("_v15"):                                  # keep the previous version's reports for comparison
        d.setdefault("achmd2_history", {})[str(d["_v15"])] = d.get("achmd2_reports", {})
    canon3 = P.canonical(P.recall_cards(p, extractor), merger=extractor)
    ref = max((c.get("last") or 0) for c in canon3) if canon3 else None
    d.setdefault("achmd2_reports", {})
    for name, kw in ACHMD2_VARIANTS.items():
        for b in ACHMD2_BUDGETS:
            cfg = Config(reference_time=ref, **kw)
            text, rep = build(canon3, b, cfg)
            d["contexts"][f"{name}@{b}"] = text
            d["achmd2_reports"][f"{name}@{b}"] = {
                "algorithm": ALGORITHM_VERSION, "config_hash": rep.config_hash, "facts_eligible": rep.facts_eligible,
                "selected": len(rep.selected), "chars": rep.chars, "objective": rep.objective,
                "rejected": len(rep.rejected), "banned": len(rep.banned), "reoptimizations": rep.reoptimizations,
                "anchors": len(rep.anchors), "temporal": rep.temporal, "entities": rep.entities,
                "kinds": dict(__import__("collections").Counter(x["candidate"].rsplit(":", 1)[1]
                                                                for x in rep.selected)),
                "issues": rep.issues}
    d["_v15"] = ALGORITHM_VERSION
    f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return d


def a2_claims(p: P.Persona, extractor: str, mode: str = "adaptive", log=None) -> list:
    """achmd2 L0 + L1 for one persona; claims (all states) cached as cards-<tag>-a2-<mode>.json per conversation."""
    from dataclasses import fields as dc_fields
    from ctxport.achmd2.claims import Claim
    from ctxport.achmd2.extract import extract
    from ctxport.achmd2.preprocess import preprocess
    path = p.dir / f"cards-{P._tag(extractor)}-a2-{mode}.json"
    cache = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    names = {x.name for x in dc_fields(Claim)}

    def chat(system, user):
        r = P.llm.call(extractor, user, system=P.llm.STRICT + " " + system)
        if log is not None and not r.get("cached"):
            log["input"] += r["usage"]["input"]
            log["output"] += r["usage"]["output"]
            log["calls"] += 1
        return r["text"]

    def one(conv):
        chunks, audit = preprocess(conv)
        claims, usage = extract(chunks, chat, mode)
        return conv.id, {"claims": [c.to_dict() for c in claims], "audit": audit.__dict__, "usage": usage.__dict__}

    todo = [c for c in p.convs if c.id not in cache]
    with ThreadPoolExecutor(max(1, P.PARALLEL)) as ex:
        for cid, rec in ex.map(one, todo):
            cache[cid] = rec
    path.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    return [Claim(**{k: v for k, v in c.items() if k in names}) for rec in cache.values() for c in rec["claims"]]


def add_v16(p: P.Persona, extractor: str, out: Path) -> dict:
    """A-CHMD-2 with its own upstream (bounded L0, structured claims with evidence states, adaptive recall, canonical
    merge). Needs the model; cached and resumable per conversation."""
    from collections import Counter
    from ctxport.achmd2 import Config, build
    from ctxport.achmd2.canon import merge
    f = out / "contexts" / f"{p.id}.json"
    d = json.loads(f.read_text(encoding="utf-8"))
    if d.get("_v16"):
        return d
    d["cost"]["l1_a2"] = {"input": 0, "output": 0, "calls": 0}
    claims = a2_claims(p, extractor, "adaptive", d["cost"]["l1_a2"])
    canon, diag = merge(claims)
    ref = max((c.get("last") or 0) for c in canon) if canon else None
    for b in ACHMD2_BUDGETS:
        d["contexts"][f"achmd2-grounded@{b}"], _ = build(canon, b, Config(reference_time=ref))
    d["a2_diag"] = {**diag, "states": dict(Counter(c.state for c in claims))}
    d["_v16"] = True
    f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return d


def add_v6(p: P.Persona, extractor: str, out: Path) -> dict:
    """v6 = v5 with the detail guard in the L2 merge (members whose specifics the merge dropped stay separate)."""
    f = out / "contexts" / f"{p.id}.json"
    d = json.loads(f.read_text(encoding="utf-8"))
    if d.get("_v6"):
        return d
    canon6 = P.canonical(P.recall_cards(p, extractor), merger=extractor, guard=True)
    d["contexts"]["chmd6-llm@inf"], _ = P.render(canon6, None, True)
    for b in V2_BUDGETS:
        d["cost"][f"chmd6@{b}"] = {"input": 0, "output": 0, "calls": 0}
        d["contexts"][f"chmd6@{b}"] = P.chmd_slots5(canon6, b, extractor, log=d["cost"][f"chmd6@{b}"])
    d["facts"]["l2_llm_v6"] = len(canon6)
    d["_v6"] = True
    f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return d


def add_v7(p: P.Persona, extractor: str, out: Path) -> dict:
    """v7 = v6 on verified facts (each L1 fact checked against its conversation)."""
    f = out / "contexts" / f"{p.id}.json"
    d = json.loads(f.read_text(encoding="utf-8"))
    if d.get("_v7"):
        return d
    d["cost"]["l1_v7"] = {"input": 0, "output": 0, "calls": 0}
    cards7 = P.verify_cards(p, extractor, log=d["cost"]["l1_v7"])
    canon7 = P.canonical(cards7, merger=extractor, guard=True)
    d["contexts"]["chmd7-llm@inf"], _ = P.render(canon7, None, True)
    for b in V2_BUDGETS:
        d["cost"][f"chmd7@{b}"] = {"input": 0, "output": 0, "calls": 0}
        d["contexts"][f"chmd7@{b}"] = P.chmd_slots5(canon7, b, extractor, log=d["cost"][f"chmd7@{b}"])
    d["facts"]["l1_v7"] = sum(len(c["facts"]) for c in cards7.values())
    d["facts"]["l2_llm_v7"] = len(canon7)
    d["_v7"] = True
    f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return d


def add_v8(p: P.Persona, extractor: str, out: Path) -> dict:
    """v8 = verified + guarded facts (as v7), grounded slot writer with a line-by-line audit."""
    f = out / "contexts" / f"{p.id}.json"
    d = json.loads(f.read_text(encoding="utf-8"))
    if d.get("_v8"):
        return d
    canon7 = P.canonical(P.verify_cards(p, extractor), merger=extractor, guard=True)
    for b in V2_BUDGETS:
        d["cost"][f"chmd8@{b}"] = {"input": 0, "output": 0, "calls": 0}
        d["contexts"][f"chmd8@{b}"] = P.chmd_grounded(canon7, b, extractor, log=d["cost"][f"chmd8@{b}"])
    d["_v8"] = True
    f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return d


def read_persona(p: P.Persona, d: dict, reader: str, methods: list) -> list:
    rows = []
    for m in methods:
        if m.startswith("bm25@"):
            if m not in d["bm25"]:
                continue
            ans = P.read_each(reader, d["bm25"][m], p.questions)
            zs = d["bm25"][m]
        else:
            if m not in d["contexts"]:
                continue
            ans = P.read(reader, d["contexts"][m], p.questions)
            zs = None
        base = m.split("@")[0]
        inf = (d["contexts"].get("chmd-llm@inf") if base in ("chmd-write", "chmd-dense") else
               d["contexts"].get("chmd2-llm@inf") if base.startswith("chmd2") else
               d["contexts"].get("chmd-llm@inf") if base.startswith("chmd1") else
               d["contexts"].get("chmd3-llm@inf") if base.startswith(("chmd3", "chmd5")) else
               d["contexts"].get("chmd6-llm@inf") if base.startswith("chmd6") else
               d["contexts"].get("chmd7-llm@inf") if base.startswith(("chmd7", "chmd8")) else d["contexts"].get(f"{base}@inf")
               if base.startswith("chmd") else d["contexts"].get(f"{base}@4000"))
        for q in p.questions:
            z = zs[q["id"]] if zs is not None else d["contexts"][m]
            j = P.judge(q, ans.get(q["id"]))
            rows.append({"persona": p.id, "qid": q["id"], "type": q["type"], "split": q["split"], "method": m,
                         "reader": reader, "answer": ans.get(q["id"]), "correct": j["correct"], "trap": j["trap"],
                         "abstained": j.get("abstained", False), "missing": j.get("missing", False),
                         "in_ctx": P.contained(q, z), "in_inf": P.contained(q, inf) if inf is not None else None,
                         "ctx_chars": len(z)})
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--extractor", default="claude:haiku")
    ap.add_argument("--readers", default="claude:haiku")
    ap.add_argument("--personas", default="")
    ap.add_argument("--methods", default="")
    ap.add_argument("--stage", default="all", choices=["all", "contexts", "read"])
    ap.add_argument("--rolling", action="store_true")
    ap.add_argument("--v2", action="store_true", help="add the improved CHMD variants to finished contexts")
    ap.add_argument("--v3", action="store_true", help="add the recall-pass / budget-filling variants")
    ap.add_argument("--v4", action="store_true", help="add the slot-writer variants")
    ap.add_argument("--v5", action="store_true", help="add chmd5 (slots, no empty slots, fill)")
    ap.add_argument("--v6", action="store_true", help="add chmd6 (chmd5 + detail guard in the L2 merge)")
    ap.add_argument("--v7", action="store_true", help="add chmd7 (chmd6 on verified L1 facts)")
    ap.add_argument("--v8", action="store_true", help="add chmd8 (grounded, audited slot writer)")
    ap.add_argument("--v14", action="store_true", help="add A-CHMD with information-preserving L0 + structured L1")
    ap.add_argument("--v13", action="store_true", help="add A-CHMD variants (deterministic)")
    ap.add_argument("--v15", action="store_true", help="add A-CHMD-2 renderer variants (deterministic)")
    ap.add_argument("--v16", action="store_true", help="add A-CHMD-2 with its own upstream (model calls)")
    ap.add_argument("--v12", action="store_true", help="add chmd12 (attributed per-fact compression)")
    ap.add_argument("--v11", action="store_true", help="add chmd11 (never-mentioned line, budget-adaptive body)")
    ap.add_argument("--v10", action="store_true", help="add chmd10 (chmd5 + attribution pass)")
    ap.add_argument("--v9", action="store_true", help="add the review ablations (fact list, v1+slots, derived "
                                                       "headings, filled summary)")
    ap.add_argument("--workers", type=int, default=3, help="personas in parallel")
    a = ap.parse_args(argv)
    out = a.data / "results" / P._tag(a.extractor)
    out.mkdir(parents=True, exist_ok=True)
    pdirs = sorted(x for x in a.data.glob("p*") if (x / "questions.jsonl").exists())
    if a.personas:
        keep = set(a.personas.split(","))
        pdirs = [x for x in pdirs if x.name in keep]

    def ctx_job(pd):
        try:
            return _ctx_job(pd)
        except Exception as e:  # noqa: BLE001 - skip this persona; a rerun resumes from the cache
            print(f"[ctx] {pd.name} FAILED {str(e)[:120]}", flush=True)
            return None

    def _ctx_job(pd):
        p = P.Persona(pd)
        d = contexts_for(p, a.extractor, out, a.rolling)
        if a.v2:
            d = add_v2(p, a.extractor, out)
        if a.v3:
            d = add_v3(p, a.extractor, out)
        if a.v4:
            d = add_v4(p, a.extractor, out)
        if a.v5:
            d = add_v5(p, a.extractor, out)
        if a.v6:
            d = add_v6(p, a.extractor, out)
        if a.v7:
            d = add_v7(p, a.extractor, out)
        if a.v8:
            d = add_v8(p, a.extractor, out)
        if a.v9:
            d = add_v9(p, a.extractor, out)
        if a.v10:
            d = add_v10(p, a.extractor, out)
        if a.v11:
            d = add_v11(p, a.extractor, out)
        if a.v12:
            d = add_v12(p, a.extractor, out)
        if a.v13:
            d = add_v13(p, a.extractor, out)
        if a.v14:
            d = add_v14(p, a.extractor, out)
        if a.v15:
            d = add_v15(p, a.extractor, out)
        if a.v16:
            d = add_v16(p, a.extractor, out)
        print(f"[ctx] {p.id} l1={d['facts']['l1']} l2={d['facts']['l2_det']}/{d['facts']['l2_llm']}", flush=True)
        return p, d

    if a.stage in ("all", "contexts"):
        with ThreadPoolExecutor(a.workers) as ex:
            done = [x for x in ex.map(ctx_job, pdirs) if x is not None]
        # merge with earlier runs: a run over a subset of personas (--personas) must not drop the others' costs
        cf = out / "cost.jsonl"
        keep = {p.id for p, _ in done}
        prev = [ln for ln in open(cf, encoding="utf-8") if json.loads(ln)["persona"] not in keep] if cf.exists() else []
        with open(cf, "w", encoding="utf-8") as fh:
            fh.writelines(prev)
            for p, d in done:
                fh.write(json.dumps({"persona": p.id, "cost": d["cost"], "facts": d["facts"]}) + "\n")
    if a.stage in ("all", "read"):
        for reader in a.readers.split(","):
            def job(pd):
                try:
                    return _job(pd)
                except Exception as e:  # noqa: BLE001
                    print(f"[read] {reader} {pd.name} FAILED {str(e)[:120]}", flush=True)
                    return []

            def _job(pd):
                p = P.Persona(pd)
                d = json.loads((out / "contexts" / f"{p.id}.json").read_text(encoding="utf-8"))
                methods = a.methods.split(",") if a.methods else (
                    [k for k in d["contexts"] if not k.endswith("@inf")] + list(d["bm25"]))
                rows = read_persona(p, d, reader, methods)
                acc = sum(r["correct"] for r in rows) / max(1, len(rows))
                print(f"[read] {reader} {p.id} rows={len(rows)} acc={acc:.3f}", flush=True)
                return rows
            with ThreadPoolExecutor(a.workers) as ex:
                allrows = [r for rs in ex.map(job, pdirs) for r in rs]
            f = out / f"rows-{P._tag(reader)}.jsonl"
            prev = []
            if f.exists():
                seen = {(r["persona"], r["method"]) for r in allrows}
                prev = [r for r in map(json.loads, open(f, encoding="utf-8")) if (r["persona"], r["method"]) not in seen]
            with open(f, "w", encoding="utf-8") as fh:
                for r in prev + allrows:
                    fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
