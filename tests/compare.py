"""Comparison of a scenario snapshot with its golden file, with a tolerance."""

from __future__ import annotations

import math
import os

# Results are reproduced bit for bit on one machine. The tolerance leaves room for
# another NumPy / BLAS build (another platform, later WebAssembly).
RTOL = float(os.environ.get("MSMBG_GOLDEN_RTOL", "1e-6"))
ATOL = float(os.environ.get("MSMBG_GOLDEN_ATOL", "1e-9"))


def differences(actual, expected, path: str = "", rtol: float = RTOL, atol: float = ATOL):
    """List of human-readable differences, empty when the two values agree."""
    if isinstance(expected, bool) or isinstance(actual, bool):
        return [] if actual is expected else [f"{path}: {actual!r} != {expected!r}"]
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        if isinstance(expected, int) and isinstance(actual, int):
            return [] if actual == expected else [f"{path}: {actual} != {expected}"]
        if math.isnan(expected) or math.isnan(actual):
            same = math.isnan(expected) and math.isnan(actual)
            return [] if same else [f"{path}: {actual} != {expected}"]
        if math.isclose(actual, expected, rel_tol=rtol, abs_tol=atol):
            return []
        return [f"{path}: {actual!r} != {expected!r}"]
    if isinstance(expected, dict) and isinstance(actual, dict):
        out = []
        for key in sorted(set(expected) | set(actual)):
            if key not in actual:
                out.append(f"{path}.{key}: missing")
            elif key not in expected:
                out.append(f"{path}.{key}: not in the golden file")
            else:
                out += differences(actual[key], expected[key], f"{path}.{key}", rtol, atol)
        return out
    if isinstance(expected, list) and isinstance(actual, list):
        if len(expected) != len(actual):
            return [f"{path}: length {len(actual)} != {len(expected)}"]
        out = []
        for i, (a, e) in enumerate(zip(actual, expected)):
            out += differences(a, e, f"{path}[{i}]", rtol, atol)
        return out
    return [] if actual == expected else [f"{path}: {actual!r} != {expected!r}"]
