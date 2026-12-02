"""
Pool worker side of the error analysis: receive the context once, then run tasks.

Tasks, context and results cross worker boundaries as pickles. They are produced
and read by the same code in the same page, never loaded from a file.
"""

from __future__ import annotations

import pickle
from typing import Optional

from msmbg_core.fitting.error_analysis import RefitContext, run_task

_context: Optional[RefitContext] = None


def set_context(data: bytes) -> None:
    """Receive what all refits of an analysis share."""
    global _context
    _context = pickle.loads(data)


def seed(value: int) -> None:
    """Seed the random numbers of this worker: for tests."""
    import numpy as np

    np.random.seed(int(value))


def run(task: bytes) -> bytes:
    """Run one refit and return its result."""
    if _context is None:
        raise RuntimeError("the pool worker has no context")
    return pickle.dumps(run_task(pickle.loads(task), _context), protocol=pickle.HIGHEST_PROTOCOL)
