"""
What the interfaces show about a fit, beyond the raw peak parameters: warning
flags per peak, the size of the residual, the rows of the peak table and the shape
of each fitted peak. Texts and colours are left to the interface.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

import numpy as np

from msmbg_core.data_structures import HIGH_ERROR_THRESHOLD, MSData, peak_params
from msmbg_core.math import bi_gaussian, bi_Lorentzian


def peak_flags(spectrum: MSData, peak: int) -> list[tuple[str, str]]:
    """Short warnings (label, explanation) worth checking for a fitted peak."""
    p = spectrum.peaks[peak]
    q = p.fit_quality
    flags = []
    if q.relative_error > HIGH_ERROR_THRESHOLD:
        flags.append(
            (
                "high error",
                f"Relative error > {HIGH_ERROR_THRESHOLD:g}: not ticked 'Good' by default "
                "(hidden in matching when 'Hide bad peaks' is on)",
            )
        )
    if q.snr < 3:
        flags.append(("low SNR", f"Peak height / local residual noise = {q.snr:.1f} (< 3)"))
    if p.sampling_rate > 0 and min(p.sigma_L, p.sigma_R) < p.sampling_rate * 4:
        flags.append(("narrow", "A width is close to its lower clamp (3x sampling rate)"))
    if p.width > 0 and abs(p.x0_refined - p.x0_init) > 0.9 * p.width:
        flags.append(("apex drift", "Apex moved close to the allowed limit (one initial width)"))
    if p.laplace_area_corr <= -0.8:
        flags.append(
            (
                "shared area",
                f"Integral anticorrelated with Peak {p.laplace_area_peak} "
                f"(r = {p.laplace_area_corr:+.2f}): area can move between them",
            )
        )
    if p.se_integral > 0 and p.integral > 0 and p.se_integral / p.integral > 0.15:
        flags.append(
            ("uncertain area", f"Integral uncertainty {p.se_integral / p.integral * 100:.1f}% (> 15%)")
        )
    return flags


def residual_metrics(spectrum: MSData) -> dict | None:
    """Size of what the model does not explain (e.g. unaccounted species)."""
    fitted = [p for p in spectrum.peaks.values() if p.fitted and not p.do_not_fit]
    data = spectrum.baseline_corrected
    if not fitted or len(data) < 3:
        return None
    x, y = data[:, 0], data[:, 1]
    residual = y - spectrum.calculate_mbg(x)
    # Light smoothing (1/10 of a peak width) so a single noise spike is not reported
    width_pts = np.median([p.sigma_L + p.sigma_R for p in fitted]) / np.median(np.diff(x))
    window = int(np.clip(width_pts / 10, 1, len(x)))
    smooth = np.convolve(residual, np.ones(window) / window, mode="same")
    base_peak = float(np.max(y))
    signal = float(np.sum(np.clip(y, 0, None)))
    if base_peak <= 0 or signal <= 0:
        return None
    i_max = int(np.argmax(np.abs(smooth)))
    return {
        "max_pct": abs(smooth[i_max]) / base_peak * 100,
        "max_mz": float(x[i_max]),
        "max_positive": bool(smooth[i_max] > 0),
        "unexplained_pct": float(np.sum(np.clip(smooth, 0, None))) / signal * 100,
    }


def has_error_components(p: peak_params) -> bool:
    """Whether the bootstrap or the random restarts gave an error for this peak."""
    return p.se_integral_bootstrap > 0 or p.se_integral_restart > 0


def error_analysis_status(spectrum: MSData) -> str:
    """"" (nothing fitted), "done" (final errors) or "laplace" (lower bound only)."""
    fitted = [p for p in spectrum.peaks.values() if p.fitted and not p.do_not_fit]
    if not fitted:
        return ""
    return "done" if all(has_error_components(p) for p in fitted) else "laplace"


def peak_base(p: peak_params) -> float:
    """Where the regression line through the peak starting points crosses zero."""
    if p.regression_fct[0] == 0:
        return 0
    return -p.regression_fct[1] / p.regression_fct[0]


def peak_rows(spectrum: MSData) -> List[dict]:
    """
    The fitted peaks by increasing apex, each with what the peak table shows that
    is not a peak parameter: start of the peak, share of the total integral, flags.
    """
    fitted = [peak for peak in spectrum.peaks if spectrum.peaks[peak].fitted]
    fitted.sort(key=lambda peak: spectrum.peaks[peak].x0_refined)
    total = sum(spectrum.peaks[peak].integral for peak in fitted)
    rows = []
    for peak in fitted:
        p = spectrum.peaks[peak]
        rows.append(
            {
                "id": int(peak),
                "start": float(peak_base(p)),
                "share": float(p.integral / total * 100) if total > 0 else 0.0,
                "flags": [list(flag) for flag in peak_flags(spectrum, peak)],
                "has_error_components": has_error_components(p),
            }
        )
    return rows


def peak_shapes(
    spectrum: MSData, sigmas: float = 4.0, points: int = 200, only_in_range: bool = True
) -> Tuple[List[int], np.ndarray, np.ndarray]:
    """
    The curve of each fitted peak, from `sigmas` widths left of its apex to
    `sigmas` right. Returns (peak ids, x, y), x and y of shape (peaks, points).
    """
    ids: List[int] = []
    xs: List[np.ndarray] = []
    ys: List[np.ndarray] = []
    working_x = spectrum.working_data[:, 0]
    model = bi_Lorentzian if spectrum.peak_model == "lorentzian" else bi_gaussian
    for peak, p in spectrum.peaks.items():
        if not p.fitted:
            continue
        if only_in_range and len(working_x) and not (working_x[0] <= p.x0_refined <= working_x[-1]):
            continue
        x = np.linspace(p.x0_refined - sigmas * p.sigma_L, p.x0_refined + sigmas * p.sigma_R, points)
        ids.append(int(peak))
        xs.append(x)
        ys.append(model(x, p.A_refined, p.x0_refined, p.sigma_L, p.sigma_R))
    if not ids:
        return [], np.empty((0, points)), np.empty((0, points))
    return ids, np.array(xs, dtype=float), np.array(ys, dtype=float)
