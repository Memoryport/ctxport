"""Canonical facts from validated claims (L2 for A-CHMD-2).

Only durable claims (trusted evidence state, non-hypothetical modality) are merged. Merge key: (subject, relation,
normalized name, predicate, normalized object, polarity, modality class). Claims with the same name but a different
relation, or the same object with a different subject, are never merged. Lexical similarity is not a merge criterion.
Each canonical fact keeps every source message id, its first/last observation time and its best evidence state, and
`coverage_source` checks that the merged fact still carries every source claim's subject, object and polarity.
"""
from __future__ import annotations

import hashlib
from collections import Counter

from .claims import VERIFIED
from .entities import norm_name, norm_rel
from .semantic import coverage_source

_MODCLASS = {"fact": "asserted", "preference": "asserted", "plan": "plan", "goal": "plan"}


def key_of(c) -> tuple:
    return (c.subject, norm_rel(c.relation), norm_name(c.who), c.predicate.lower(), norm_name(c.object), c.polarity,
            _MODCLASS.get(c.modality, c.modality))


def merge(claims: list) -> tuple:
    """(canonical dicts, diagnostics)."""
    groups = {}
    for c in claims:
        if c.durable:
            groups.setdefault(key_of(c), []).append(c)
    out, uncovered = [], 0
    for k, cs in sorted(groups.items(), key=lambda kv: kv[0]):
        cs.sort(key=lambda c: (c.state != VERIFIED, min((s.get("created_at") or 0) for s in c.sources), c.id))
        best = cs[0]
        msgs, times = {}, []
        for c in cs:
            for s in c.sources:
                if s["role"] in ("user", "confirmed"):
                    msgs[s["message_id"]] = s.get("created_at")
                    if s.get("created_at"):
                        times.append(s["created_at"])
        d = {"id": "k" + hashlib.sha256("|".join(k).encode()).hexdigest()[:12], "text": best.text,
             "category": Counter(c.category for c in cs).most_common(1)[0][0], "subject": best.subject,
             "who": best.who, "relation": best.relation, "predicate": best.predicate, "object": best.object,
             "polarity": best.polarity, "modality": best.modality,
             "tense": Counter(c.tense for c in cs).most_common(1)[0][0], "time": best.time, "change": best.change,
             "first": min(times) if times else None, "last": max(times) if times else None, "count": len(msgs),
             "sources": sorted(msgs), "claims": [c.id for c in cs],
             "state": VERIFIED if any(c.state == VERIFIED for c in cs) else best.state,
             "confirmed": any(s["role"] == "confirmed" for c in cs for s in c.sources)}
        bad = coverage_source([{"id": c.id, "subject": c.subject, "who": c.who, "object": c.object,
                                "polarity": c.polarity} for c in cs], d)
        if bad:
            uncovered += len(bad)
            d["uncovered_claims"] = bad
        out.append(d)
    diag = {"claims": len(claims), "durable": sum(1 for c in claims if c.durable), "canonical": len(out),
            "states": dict(Counter(c.state for c in claims)), "uncovered_source_claims": uncovered}
    return out, diag
