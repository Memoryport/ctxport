"""A-CHMD-2 (experimental, algorithm version 2). A-CHMD-1 (`ctxport.achmd`) is kept unchanged as a frozen baseline.

    L0  preprocess  bounded chunks, stable message ids, source spans, scoped confirmations
    L1  extract     structured extraction, fixed or adaptive recall, resource accounting
        claims      strict schema validation and evidence states (VERIFIED ... REJECTED)
    L2  canon       merge of trusted claims with provenance; entities (registry); temporal (status)
    L3  utility     expected utility with normalized outcome probabilities; calibrate (development data only)
    L4  represent   candidates by token deletion; semantic (coverage checks); optimize (tree DP with set-up costs)
    L5  pipeline    candidate checks -> optimize -> serialize -> final verification -> re-optimize
        incremental content-addressed dependency tracking with deletion propagation

See docs/achmd/ for the specification, proofs, status and limitations.
"""
from .pipeline import ALGORITHM_VERSION, Config, build

__all__ = ["ALGORITHM_VERSION", "Config", "build"]
