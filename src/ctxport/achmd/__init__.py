"""A-CHMD: Adaptive Coverage-guaranteed Hierarchical Memory Distillation (experimental, algorithm version 1).

Turns CHMD's canonical facts into a budgeted memory by explicit optimization instead of a prompt:

    facts (L2) -> structured view (schema) -> utility and risk (utility) -> representation candidates (represent)
    -> grouped multiple-choice knapsack (optimize) -> whole-line serialization (serialize) -> checks and repair (verify)

Everything here is deterministic and needs no model. The legacy CHMD renderers stay in distill.py and are unchanged.
See docs/achmd/ARCHITECTURE.md for the formal problem and what is guaranteed versus heuristic.
"""
from .pipeline import ALGORITHM_VERSION, Config, build

__all__ = ["ALGORITHM_VERSION", "Config", "build"]
