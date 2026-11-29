"""Real-data check of the shipped profile writer (distill.write_profile: slot block + per-year history) on the
author's own L2 facts, at 1,400 / 4,000 / 16,000 characters. Adds contexts "ctxport@<B>" to contexts.json; then run
realdata.py read / judge / ensemble (MIGRATION_REAL_TAG=anchored) as for the other methods.

    python benchmarks/migration/real_product.py [--model spur:spur-glm-5-3]
"""
from __future__ import annotations

import os
os.environ.setdefault("SPUR_OWN_ONLY", "1")   # real data: only the author's own SPUR keys
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import llm  # noqa: E402
import realdata as RD  # noqa: E402
from ctxport import distill as D  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="spur:spur-glm-5-3")
    a = ap.parse_args(argv)
    canon = json.loads((RD.HOME / "distilled" / "facts.json").read_text(encoding="utf-8"))["l2"]

    def chat(system, user):
        return llm.call(a.model, user, system=llm.STRICT + "\n\n" + system, timeout=1800)["text"]

    f = RD.OUT / "contexts.json"
    d = json.loads(f.read_text(encoding="utf-8"))
    for b in (1400, 4000, 16000):
        d["contexts"][f"ctxport@{b}"] = D.write_profile(canon, b, chat)
        print(b, len(d["contexts"][f"ctxport@{b}"]), flush=True)
    f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
