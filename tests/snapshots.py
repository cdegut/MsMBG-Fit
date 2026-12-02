"""Snapshot helpers shared by the scenario drivers (no GUI import here)."""

from __future__ import annotations

import numpy as np


def array_summary(values, samples: int = 24) -> dict:
    """Compact, comparable description of a curve."""
    a = np.asarray(values, dtype=float).ravel()
    if a.size == 0:
        return {"n": 0}
    index = np.unique(np.linspace(0, a.size - 1, min(samples, a.size)).astype(int))
    return {
        "n": int(a.size),
        "sum": float(np.sum(a)),
        "abs_sum": float(np.sum(np.abs(a))),
        "min": float(np.min(a)),
        "max": float(np.max(a)),
        "std": float(np.std(a)),
        "samples": [float(v) for v in a[index]],
    }


def plain(value):
    """Dataclasses, numpy types and tuples to plain JSON types."""
    import dataclasses

    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: plain(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    if isinstance(value, np.ndarray):
        return [plain(v) for v in value.tolist()]
    if isinstance(value, np.generic):
        return value.item()
    return value


def peaks_snapshot(spectrum) -> dict:
    out = {}
    for peak, params in spectrum.peaks.items():
        entry = plain(params)
        entry["is_bad"] = params.is_bad
        out[str(peak)] = entry
    return out
