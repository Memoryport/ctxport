"""Entity registry: stable ids for the user and the people and things in the user's life.

Identity key = (owner, relation, normalized name). Consequences, by design:

* Two people with the same name but different relations ("my sister Iris", "my colleague Iris") are two entities.
* A relation mentioned without a name ("my sister") is attached to the named entity with that relation only when
  exactly one such entity exists; otherwise it stays an *unresolved* entity (no merge on guesswork).
* Names are normalized with NFKC + casefold; relation words are mapped to one label per language pair (姐姐 / 妹妹
  -> sister). Lexical similarity (edit distance 1, e.g. "Iris" / "Iriss") only proposes merge *candidates*; it never
  merges.
* A fact about the user always belongs to the user entity ``ent:user``.

Ids are content hashes of the key, so they are stable across runs and independent of input order.
"""
from __future__ import annotations

import hashlib
import unicodedata
from dataclasses import dataclass, field

REL_MAP = {"姐姐": "sister", "妹妹": "sister", "哥哥": "brother", "弟弟": "brother", "妈妈": "mother", "母亲": "mother",
           "mom": "mother", "爸爸": "father", "父亲": "father", "dad": "father", "妻子": "wife", "老婆": "wife",
           "丈夫": "husband", "老公": "husband", "女朋友": "girlfriend", "男朋友": "boyfriend", "儿子": "son",
           "女儿": "daughter", "朋友": "friend", "同事": "colleague", "coworker": "colleague", "co-worker": "colleague",
           "室友": "roommate", "flatmate": "roommate", "邻居": "neighbour", "neighbor": "neighbour", "老板": "boss",
           "老师": "teacher", "同学": "classmate", "grandma": "grandmother", "grandpa": "grandfather",
           "外婆": "grandmother", "奶奶": "grandmother", "外公": "grandfather", "爷爷": "grandfather"}
USER = "ent:user"


def norm_name(s: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", s or "").casefold().split())


def norm_rel(s: str) -> str:
    r = norm_name(s)
    return REL_MAP.get(r, r)


def entity_id(owner: str, relation: str, name: str) -> str:
    return "ent:" + hashlib.sha256(f"{owner}|{relation}|{name}".encode()).hexdigest()[:10]


@dataclass
class Entity:
    id: str
    relation: str
    name: str
    aliases: set = field(default_factory=set)
    facts: list = field(default_factory=list)
    resolved: bool = True
    candidates: list = field(default_factory=list)     # possible duplicates (never merged automatically)


def _close(a: str, b: str) -> bool:
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1
    s, t = (a, b) if len(a) < len(b) else (b, a)
    return any(s == t[:i] + t[i + 1:] for i in range(len(t)))


class Registry:
    def __init__(self):
        self.entities = {USER: Entity(USER, "self", "user")}

    def build(self, facts: list) -> "Registry":
        """Assign `fact.entity` for every fact (Fact objects from facts.py)."""
        named, unnamed = {}, []
        for f in facts:
            if f.subject == "user":
                f.entity = USER
                self.entities[USER].facts.append(f.id)
                continue
            if f.subject != "other":
                f.entity = None
                continue
            rel, name = norm_rel(f.relation), norm_name(f.who)
            if not name:
                unnamed.append((f, rel))
                continue
            eid = entity_id("user", rel, name)
            e = self.entities.setdefault(eid, Entity(eid, rel, name))
            e.aliases.add(f.who)
            e.facts.append(f.id)
            f.entity = eid
            named.setdefault(rel, set()).add(eid)
        for f, rel in unnamed:
            ids = sorted(named.get(rel, ()))
            if len(ids) == 1:
                f.entity = ids[0]
                self.entities[ids[0]].aliases.add(f"(my {rel})")
                self.entities[ids[0]].facts.append(f.id)
            else:
                eid = entity_id("user", rel, "")
                e = self.entities.setdefault(eid, Entity(eid, rel, "", resolved=len(ids) == 0))
                if ids:
                    e.candidates = ids
                e.facts.append(f.id)
                f.entity = eid
        es = [e for e in self.entities.values() if e.name and e.id != USER]
        for i, a in enumerate(es):
            for b in es[i + 1:]:
                if a.relation == b.relation and _close(a.name, b.name):
                    a.candidates.append(b.id)
                    b.candidates.append(a.id)
        return self

    def label(self, eid: str) -> str:
        e = self.entities[eid]
        if eid == USER:
            return "The user"
        alias = sorted(a for a in e.aliases if not a.startswith("("))
        name = alias[0] if alias else ""
        return f"The user's {e.relation}" + (f" {name}" if name else "")

    def summary(self) -> dict:
        return {"entities": len(self.entities), "unresolved": sum(1 for e in self.entities.values() if not e.resolved),
                "merge_candidates": sum(len(e.candidates) for e in self.entities.values()) // 2}
