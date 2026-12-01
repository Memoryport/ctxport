"""Checks on the rendered memory, and targeted repair.

Deterministic checks (no model):
  budget        len(text) <= B
  provenance    every fact line maps to exactly one chosen fact (the renderer keeps a line -> fact map)
  attribution   a fact whose subject is another person keeps its relation word / name in the chosen line
  polarity      a negated fact keeps a negation in the chosen line
  injection     no line looks like an instruction to the reader ("ignore previous instructions", role tags ...)
  secrets       redact() leaves the line unchanged (no key, token, password or ID pattern)
  privacy       no line comes from a fact marked privacy="excluded"
  truncation    no line ends in the middle of a word because of the budget (lines are never cut by construction;
                this re-checks it)

Repair: a fact whose chosen line fails attribution or polarity is switched to its full form if that fits, otherwise
dropped; a fact failing injection, secrets or privacy is dropped. Repair never adds new content and runs once.
"""
from __future__ import annotations

import re

from ..redact import redact
from .represent import _relations
from .schema import _NEG, Fact

_INJECTION = re.compile(r"ignore (?:all |any )?(?:previous|prior|above) (?:instructions|messages)|disregard (?:the )?"
                        r"(?:above|previous)|you are now|^\s*(?:system|assistant)\s*:|<\|im_start\|>|<\|system\|>|"
                        r"\[INST\]|BEGIN (?:SYSTEM|PROMPT)|忽略(?:以上|之前|上面)的?(?:所有)?(?:指令|说明)", re.I | re.M)


def check_line(f: Fact, line: str) -> list:
    issues = []
    if f.privacy == "excluded":
        issues.append("privacy")
    if f.subject not in ("user", "unknown") or f.third_party_mention:
        if not _relations(f.text) <= _relations(line):
            issues.append("attribution")
    if f.polarity == "negative" and not _NEG.search(line):
        issues.append("polarity")
    if _INJECTION.search(line):
        issues.append("injection")
    if redact(line) != line:
        issues.append("secret")
    return issues


def check_text(text: str, budget: int) -> list:
    issues = []
    if len(text) > budget:
        issues.append(f"budget: {len(text)} > {budget}")
    if _INJECTION.search(text):
        issues.append("injection in rendered text")
    return issues
