"""Incremental A-CHMD-2 index: content-addressed caches with explicit dependencies.

    conversation (content hash) -> chunks (L0, deterministic) -> claims per chunk (cached by
    sha256(version | conversation id | chunk text)) -> canonical facts (merge, recomputed: cheap)
    -> memory text (renderer, recomputed: deterministic, ~0.1 s)

`update(conversations, deleted)`:
  * a new or edited conversation is re-chunked; only chunks whose text changed are re-extracted (cache miss);
  * a deleted conversation is dropped together with every cache entry that no live conversation references, so no
    claim derived from it survives in the index, the canonical facts or the next export;
  * unchanged conversations cost nothing.

Equivalence: for the same extractor (deterministic per chunk) the index after any sequence of updates holds exactly
the claims a fresh index would extract from the final conversation set (property-tested). With a non-deterministic
model the incremental result equals *some* fresh run, not a specific one.

Deletion scope: ctxport's own caches and exports only. Copies already sent to an external AI service are outside
ctxport's control and are not deleted by this module.
"""
from __future__ import annotations

import hashlib
import json
from typing import Callable

from .canon import merge
from .preprocess import preprocess


def conv_hash(conv) -> str:
    h = hashlib.sha256()
    for m in conv.messages:
        h.update(json.dumps([m.role, m.kind, m.id, m.created_at, m.text], ensure_ascii=False).encode())
    return h.hexdigest()


class Index:
    def __init__(self, extract_chunk: Callable, version: str, max_chunk: int = 3500):
        """extract_chunk(chunk) -> [Claim] (validated claims for one chunk)."""
        self.extract_chunk = extract_chunk
        self.version = version
        self.max_chunk = max_chunk
        self.conv_hash = {}         # conversation id -> content hash
        self.conv_chunks = {}       # conversation id -> [chunk key]
        self.cache = {}             # chunk key -> [Claim]
        self.stats = {"extracted": 0, "reused": 0, "removed_conversations": 0, "purged_chunks": 0}

    def _key(self, cid: str, text: str) -> str:
        return hashlib.sha256(f"{self.version}|{cid}|{text}".encode()).hexdigest()

    def update(self, conversations: list = (), deleted: list = ()) -> dict:
        step = {"extracted": 0, "reused": 0, "removed": 0, "purged": 0}
        for cid in deleted:
            if self.conv_hash.pop(cid, None) is not None:
                self.conv_chunks.pop(cid, None)
                step["removed"] += 1
        for conv in conversations:
            cid = conv.id
            h = conv_hash(conv)
            if self.conv_hash.get(cid) == h:
                step["reused"] += len(self.conv_chunks.get(cid, []))
                continue
            chunks, _audit = preprocess(conv, self.max_chunk)
            keys = []
            for ch in chunks:
                k = self._key(cid, ch.text)
                if k in self.cache:
                    step["reused"] += 1
                else:
                    self.cache[k] = list(self.extract_chunk(ch))
                    step["extracted"] += 1
                keys.append(k)
            self.conv_hash[cid] = h
            self.conv_chunks[cid] = keys
        live = {k for ks in self.conv_chunks.values() for k in ks}
        for k in [k for k in self.cache if k not in live]:
            del self.cache[k]
            step["purged"] += 1
        for a, b in (("extracted", "extracted"), ("reused", "reused"), ("removed_conversations", "removed"),
                     ("purged_chunks", "purged")):
            self.stats[a] += step[b]
        return step

    def claims(self) -> list:
        return [c for cid in sorted(self.conv_chunks) for k in self.conv_chunks[cid] for c in self.cache[k]]

    def canonical(self) -> tuple:
        return merge(self.claims())

    def message_ids(self) -> set:
        return {s["message_id"] for c in self.claims() for s in c.sources}
