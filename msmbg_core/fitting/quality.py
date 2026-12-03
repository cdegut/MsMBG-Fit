"""
Quality of a fit: residual metrics, convergence monitors and the Laplace
(linearised) error analysis.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Literal, Optional, overload

import numpy as np

from msmbg_core.data_structures import FitQualityPeakMetrics, MSData
from msmbg_core.fitting.refiner import is_increasing, window
from msmbg_core.math import (
    bi_Lorentzian,
    bi_Lorentzian_integral,
    bi_gaussian,
    bi_gaussian_integral,
    combine_errors,
    multi_bi_gaussian,
)

logger = logging.getLogger(__name__)


# Convergence of the refiner: parameters averaged over a window of iterations are
# compared with the previous window, in units of their Laplace error bars.
# Bootstrap refits start from the fitted solution and settle quickly.
CONVERGENCE_WINDOW = 50
BOOTSTRAP_CONVERGENCE_WINDOW = 10
# Refits keep going for this fraction of their iterations once R² reached the threshold.
# Restarts start far from the optimum: they cross the threshold well before it
R2_EXTRA_FRACTION = 0.1
RESTART_R2_EXTRA_FRACTION = 0.5
# Iterations over which the tangent of the R² evolution is measured
R2_FLAT_WINDOW = 20


@dataclass
class FitQualityMetrics:
    rmse: float
    weighted_rmse: float
    r_squared: float
    chi_squared_reduced: float
    noise_variance: float
    noise_std: float
    signal_to_noise: float
    aic: float
    bic: float
    peak_quality: dict
    residual_autocorr: float


@dataclass
class FitQualityMetricsReduced:
    rmse: float
    weighted_rmse: float
    r_squared: float
    weights: np.ndarray
    sigma_L_mean: float = 0.0
    sigma_R_mean: float = 0.0
    sigma_L_std: float = 0.0
    sigma_R_std: float = 0.0
    # The model on data_x, as computed for these metrics (for display)
    model: Optional[np.ndarray] = None


@overload
def calculate_fit_quality_metrics(
    data_x,
    data_y,
    spectrum,
    working_peak_list,
    weights=None,
    *,
    rmse_only: Literal[True],
) -> FitQualityMetricsReduced: ...


@overload
def calculate_fit_quality_metrics(
    data_x,
    data_y,
    spectrum,
    working_peak_list,
    weights=None,
    *,
    rmse_only: Literal[False] = False,
) -> FitQualityMetrics: ...


def calculate_fit_quality_metrics(
    data_x,
    data_y,
    spectrum,
    working_peak_list,
    weights=None,
    *,
    rmse_only=False,
):  # -> FitQualityMetricsReduced | dict[str, Any]:
    """Calculate comprehensive fit quality metrics"""
    model = spectrum.calculate_mbg(data_x, fitting=True)
    residual = data_y - model

    sigma_L_list = []
    sigma_R_list = []
    # 1. Weighted RMSE (higher weight for peak regions)
    if weights is None:
        weights = np.ones_like(data_y)
        increasing = is_increasing(data_x)
        for peak in working_peak_list:
            x0 = spectrum.peaks[peak].x0_refined
            sigma_L = spectrum.peaks[peak].sigma_L
            sigma_R = spectrum.peaks[peak].sigma_R
            # Create Gaussian weight centered at peak
            peak_mask = window(data_x, x0 - 3 * sigma_L, x0 + 3 * sigma_R, increasing)
            weights[peak_mask] *= 5.0  # 5x weight for peak regions
            sigma_L_list.append(sigma_L)
            sigma_R_list.append(sigma_R)

    weighted_rmse = np.sqrt(np.average(np.square(residual), weights=weights))

    # 2. R-squared (coefficient of determination)
    ss_res = np.sum(np.square(residual))
    ss_tot = np.sum(np.square(data_y - np.mean(data_y)))
    r_squared = 1 - (ss_res / ss_tot) if ss_tot > 0 else 0

    if rmse_only:
        return FitQualityMetricsReduced(
            rmse=np.sqrt(np.mean(np.square(residual))),
            weighted_rmse=weighted_rmse,
            r_squared=r_squared,
            weights=weights,
            model=model,
            sigma_L_mean=float(np.mean(sigma_L_list) if sigma_L_list else 0.0),
            sigma_R_mean=float(np.mean(sigma_R_list) if sigma_R_list else 0.0),
            sigma_L_std=float(np.std(sigma_L_list) if sigma_L_list else 0.0),
            sigma_R_std=float(np.std(sigma_R_list) if sigma_R_list else 0.0),
        )

    # 3. Chi-squared for noisy data
    degrees_of_freedom = len(data_y) - (len(working_peak_list) * 4)
    # Method 1: Estimate noise from baseline regions
    noise_mask = np.ones_like(data_y, dtype=bool)
    for peak in working_peak_list:
        if spectrum.peaks[peak].fitted:
            x0 = spectrum.peaks[peak].x0_refined
            sigma_L = spectrum.peaks[peak].sigma_L
            sigma_R = spectrum.peaks[peak].sigma_R
            # Exclude peak regions from noise calculation
            peak_mask = (data_x >= x0 - 4 * sigma_L) & (data_x <= x0 + 4 * sigma_R)
            noise_mask &= ~peak_mask

    # Estimate noise variance from baseline regions
    if np.sum(noise_mask) > 10:  # Need enough baseline points
        baseline_residual = residual[noise_mask]
        noise_variance = np.var(baseline_residual)
    else:
        # Fallback: robust estimate from all residuals using median absolute deviation
        mad = np.median(np.abs(residual - np.median(residual)))
        noise_variance = (1.4826 * mad) ** 2  # Convert MAD to variance estimate

    # Ensure minimum noise level
    min_noise = np.var(data_y) * 0.001  # At least 0.1% of signal variance
    noise_variance = max(noise_variance, min_noise)

    if degrees_of_freedom > 0:
        chi_squared_reduced = ss_res / (degrees_of_freedom * noise_variance)
    else:
        chi_squared_reduced = np.inf

    # 4. Peak-specific metrics
    peak_quality = {}
    for peak in working_peak_list:
        x0 = spectrum.peaks[peak].x0_refined
        sigma_L = spectrum.peaks[peak].sigma_L
        sigma_R = spectrum.peaks[peak].sigma_R

        # Peak region mask
        peak_mask = (data_x >= x0 - 3 * sigma_L) & (data_x <= x0 + 3 * sigma_R)
        if np.any(peak_mask):
            peak_residual = residual[peak_mask]
            peak_data = data_y[peak_mask]

            # Signal-to-noise ratio at peak
            peak_height = spectrum.peaks[peak].A_refined
            noise_level = np.std(peak_residual)
            snr = peak_height / noise_level if noise_level > 0 else np.inf

            # Peak RMSE
            peak_rmse = np.sqrt(np.mean(np.square(peak_residual)))

            # Per-peak R-squared
            ss_res_peak = np.sum(np.square(peak_residual))
            ss_tot_peak = np.sum(np.square(peak_data - np.mean(peak_data)))
            peak_r_squared = 1 - (ss_res_peak / ss_tot_peak) if ss_tot_peak > 0 else 0

            peak_quality[peak] = FitQualityPeakMetrics(
                snr=snr,
                peak_rmse=peak_rmse,
                relative_error=(peak_rmse / peak_height if peak_height > 0 else np.inf),
                r_squared=peak_r_squared,
            )

    # 5. Akaike Information Criterion (AIC)
    n = len(data_y)
    k = len(working_peak_list) * 4  # number of parameters
    if n > 0 and ss_res > 0:
        aic = n * np.log(ss_res / n) + 2 * k
    else:
        aic = np.inf

    # 6. Bayesian Information Criterion (BIC)
    if n > 0 and ss_res > 0:
        bic = n * np.log(ss_res / n) + k * np.log(n)
    else:
        bic = np.inf

    return FitQualityMetrics(
        rmse=np.sqrt(np.mean(np.square(residual))),
        weighted_rmse=weighted_rmse,
        r_squared=r_squared,
        chi_squared_reduced=chi_squared_reduced,
        noise_variance=float(noise_variance),
        noise_std=np.sqrt(noise_variance),
        signal_to_noise=np.mean(np.abs(data_y)) / np.sqrt(noise_variance),
        aic=aic,
        bic=bic,
        peak_quality=peak_quality,
        residual_autocorr=(
            np.corrcoef(residual[:-1], residual[1:])[0, 1] if len(residual) > 1 else 0
        ),
    )


def _peak_profile(x, peak_model, integral, x0, sigma_L, sigma_R):
    """Single peak parametrised by its integral instead of its amplitude."""
    if peak_model == "lorentzian":
        A = integral / bi_Lorentzian_integral(1.0, sigma_L, sigma_R)
        return bi_Lorentzian(x, A, x0, sigma_L, sigma_R)
    A = integral / bi_gaussian_integral(1.0, sigma_L, sigma_R)
    return bi_gaussian(x, A, x0, sigma_L, sigma_R)


def _laplace_jacobian(spectrum: MSData, peaks: list[int], x: np.ndarray, step=1e-4):
    """
    Jacobian of the model w.r.t. log(integral), x0 / width, log(sigma_L),
    log(sigma_R) of every peak (one block of 4 columns per peak: each peak only
    affects its own term). Also returns the integrals and widths.
    """
    J = np.zeros((len(x), 4 * len(peaks)))
    widths = np.zeros(len(peaks))
    integral_values = np.zeros(len(peaks))
    for i, peak in enumerate(peaks):
        p = spectrum.peaks[peak]
        if spectrum.peak_model == "lorentzian":
            integral = bi_Lorentzian_integral(p.A_refined, p.sigma_L, p.sigma_R)
        else:
            integral = bi_gaussian_integral(p.A_refined, p.sigma_L, p.sigma_R)
        theta = [integral, p.x0_refined, p.sigma_L, p.sigma_R]
        integral_values[i] = integral
        width = (p.sigma_L + p.sigma_R) / 2
        widths[i] = width

        def profile(t):
            return _peak_profile(x, spectrum.peak_model, *t)

        J[:, 4 * i] = profile(theta)  # d/dlog(I) = f
        for j in (1, 2, 3):
            plus, minus = list(theta), list(theta)
            if j == 1:  # x0, in units of the peak width
                plus[1] += step * width
                minus[1] -= step * width
            else:  # log sigma
                plus[j] *= np.exp(step)
                minus[j] *= np.exp(-step)
            J[:, 4 * i + j] = (profile(plus) - profile(minus)) / (2 * step)
    return J, integral_values, widths




def parameter_state(spectrum: MSData, peaks: list[int]) -> np.ndarray:
    """Per peak: log(integral), x0, log(sigma_L), log(sigma_R)."""
    integral = bi_Lorentzian_integral if spectrum.peak_model == "lorentzian" else bi_gaussian_integral
    return np.array(
        [
            [
                np.log(max(integral(q.A_refined, q.sigma_L, q.sigma_R), 1e-300)),
                q.x0_refined,
                np.log(max(q.sigma_L, 1e-300)),
                np.log(max(q.sigma_R, 1e-300)),
            ]
            for q in (spectrum.peaks[p] for p in peaks)
        ]
    )


def parameter_sd(spectrum: MSData, peaks: list[int], x, y, rcond=1e-10) -> np.ndarray:
    """
    Laplace standard errors (MAD noise, as laplace_covariance_analysis) of the
    quantities of parameter_state, per peak; the apex error is in m/z.
    """
    J, _, widths = _laplace_jacobian(spectrum, peaks, x)
    residual = y - spectrum.calculate_mbg(x, fitting=True)
    sigma = 1.4826 * np.median(np.abs(residual - np.median(residual)))
    U, svals, VT = np.linalg.svd(J, full_matrices=False)
    keep = svals > svals[0] * rcond
    variance = sigma**2 * np.sum((VT[keep] / svals[keep, None]) ** 2, axis=0)
    sd = np.sqrt(variance).reshape(-1, 4)
    sd[:, 1] *= widths
    return sd


class ConvergenceMonitor:
    """
    The refiner is converged when the average parameters over the last `window`
    iterations differ from the average over the window before by less than
    `threshold` error bars, for every peak's integral, apex and widths.

    - Scale free: changes are in units of each parameter's Laplace error bar.
    - Averaging over a window removes the iteration-to-iteration jitter of the
      refiner (random peak order, damped steps), which otherwise sets a floor on
      the change measured between two single iterations; a slow drift remains
      fully visible.
    """

    def __init__(self, spectrum: MSData, peaks, x, y, threshold, window=CONVERGENCE_WINDOW):
        self.spectrum, self.peaks, self.x, self.y = spectrum, list(peaks), x, y
        self.threshold, self.window = threshold, window
        self.states = []  # parameter states of the current window
        self.previous_mean = None
        self.last_move = float("nan")  # largest move between window averages, in error bars
        self.converged = False

    def update(self, iteration: int) -> bool:
        """Call once per iteration; True when a window was completed and compared."""
        self.states.append(parameter_state(self.spectrum, self.peaks))
        if iteration == 0 or iteration % self.window:
            return False
        mean = np.mean(self.states, axis=0)
        self.states = []
        previous, self.previous_mean = self.previous_mean, mean
        if previous is None:
            return False
        sd = parameter_sd(self.spectrum, self.peaks, self.x, self.y)
        with np.errstate(divide="ignore", invalid="ignore"):
            moves = np.where(sd > 0, np.abs(mean - previous) / sd, 0.0)
        self.last_move = float(np.nanmax(moves)) if moves.size else 0.0
        self.converged = self.last_move < self.threshold
        return True


class R2FlatnessMonitor:
    """
    The fit is converged when the R² evolution has become flat.

    - The tangent is the least squares slope of log(1 - R²) over the last `window`
      iterations: it averages out the iteration-to-iteration jitter of the refiner.
    - It is relative to the part of the data still unexplained, so the same setting
      works at R² = 0.95 and R² = 0.999 (the slope of R² itself shrinks with 1 - R²).
    - `last_gain` is the fraction by which the residual shrinks over one window at
      the current slope; converged when it is below `threshold`. A residual that
      grows (negative gain) also counts as flat: iterating does not help.
    - threshold <= 0 disables the criterion.
    """

    def __init__(self, threshold: float, window: int = R2_FLAT_WINDOW):
        self.threshold, self.window = threshold, window
        self.history: list[float] = []
        self.last_gain = float("nan")
        self.converged = False

    def update(self, r_squared: float) -> bool:
        """Call once per iteration; True when the R² curve is flat."""
        self.history.append(float(np.log(max(1.0 - r_squared, 1e-300))))
        self.history = self.history[-self.window :]
        if len(self.history) < self.window:
            return False
        slope = np.polyfit(np.arange(self.window), self.history, 1)[0]
        self.last_gain = float(1.0 - np.exp(slope * self.window))
        self.converged = self.threshold > 0 and self.last_gain < self.threshold
        return self.converged


def laplace_covariance_analysis(
    spectrum: MSData, step=1e-4, rcond=1e-10
) -> dict[int, dict]:
    """
    Laplace (linearised) parameter covariance of the current fit:
    Cov = s² (JᵀJ)⁻¹, with J the Jacobian of the model w.r.t. every peak parameter.

    Parameters are log(integral), x0 / width, log(sigma_L), log(sigma_R), so the
    covariance of log(integral) is directly the relative error of the integral and
    the result does not depend on the units of each parameter.
    s is the robust (MAD) noise estimate of the residual, and the noise is taken as
    independent on every point. The residual is in fact correlated between
    neighbouring points (oversampled profile, smooth misfit), so these errors are a
    lower bound, typically 2-3x too small; the parametric bootstrap, whose noise
    has the spectrum of the residual, measures the real effect. Scaling by the
    correlation time of the residual was tried: it counts the smooth misfit as
    noise and overstates the errors 3-6x compared with that bootstrap.
    The correlations do not depend on s.

    Per peak, stores the integral relative standard error, the apex standard error
    and the strongest correlation between its integral and another peak's integral
    (strongly negative: area can move between the two peaks).
    """
    spectrum.laplace_integral_corr = None
    peak_list = sorted(
        (
            peak
            for peak in spectrum.peaks
            if spectrum.peaks[peak].fitted and not spectrum.peaks[peak].do_not_fit
        ),
        key=lambda peak: spectrum.peaks[peak].x0_refined,
    )
    if not peak_list:
        logger.info("Laplace analysis: no fitted peaks")
        return {}

    x = spectrum.baseline_corrected[:, 0]
    y = spectrum.baseline_corrected[:, 1]
    residual = y - spectrum.calculate_mbg(x)
    n_points, n_params = len(x), 4 * len(peak_list)
    if n_points <= n_params:
        logger.info("Laplace analysis: not enough data points")
        return {}

    J, integral_values, widths = _laplace_jacobian(spectrum, peak_list, x, step)
    sigma = 1.4826 * np.median(np.abs(residual - np.median(residual)))

    U, svals, VT = np.linalg.svd(J, full_matrices=False)
    keep = svals > svals[0] * rcond
    cov = sigma**2 * (VT[keep].T / svals[keep] ** 2) @ VT[keep]
    # Parameters involved in directions the data cannot constrain at all
    degenerate = np.zeros(n_params, dtype=bool)
    if not np.all(keep):
        degenerate = np.any(np.abs(VT[~keep]) > 0.1, axis=0)

    std = np.sqrt(np.clip(np.diag(cov), 0, None))
    integral_idx = np.arange(len(peak_list)) * 4
    I_std = std[integral_idx]
    with np.errstate(invalid="ignore", divide="ignore"):
        I_corr = cov[np.ix_(integral_idx, integral_idx)] / np.outer(I_std, I_std)
    I_corr = np.nan_to_num(I_corr)
    np.fill_diagonal(I_corr, 1.0)
    spectrum.laplace_integral_corr = {"peaks": list(peak_list), "matrix": I_corr}

    results = {}
    for i, peak in enumerate(peak_list):
        se_integral = float(I_std[i])  # relative (log scale)
        se_x0 = float(std[4 * i + 1] * widths[i])
        # Integral correlation with the m/z neighbours (peak_list is sorted by apex):
        # overlap, hence area exchange, happens between adjacent peaks
        left_peak = peak_list[i - 1] if i > 0 else -1
        right_peak = peak_list[i + 1] if i < len(peak_list) - 1 else -1
        corr_left = float(I_corr[i, i - 1]) if left_peak >= 0 else 0.0
        corr_right = float(I_corr[i, i + 1]) if right_peak >= 0 else 0.0
        # Strongest anticorrelation of the two, for flags and sorting
        if left_peak >= 0 and (right_peak < 0 or corr_left <= corr_right):
            area_corr, area_peak = corr_left, left_peak
        else:
            area_corr, area_peak = corr_right, right_peak

        if degenerate[4 * i : 4 * i + 4].any():
            message = "Not identifiable: the data cannot constrain some of this peak's parameters"
            se_integral = np.inf
        else:
            message = f"Integral ± {se_integral * 100:.1f}%, apex ± {se_x0:.2f} m/z"
            for side, other, r in (("left", left_peak, corr_left), ("right", right_peak, corr_right)):
                if other >= 0:
                    message += f"; r with {side} neighbour Peak {other} = {r:+.2f}"
                    if r <= -0.8:
                        message += " (area can move between them)"

        p = spectrum.peaks[peak]
        p.laplace_se_integral = se_integral
        p.laplace_se_x0 = se_x0
        # Best available error: Laplace alone until the bootstrap has run
        integral = integral_values[i]
        p.se_integral = combine_errors(
            [p.se_integral_bootstrap, se_integral * integral], p.se_integral_restart
        )
        p.se_x0 = combine_errors([p.se_x0_bootstrap, se_x0], p.se_x0_restart)
        p.laplace_area_corr = area_corr
        p.laplace_area_peak = area_peak
        p.laplace_corr_left = corr_left
        p.laplace_corr_right = corr_right
        p.laplace_left_peak = left_peak
        p.laplace_right_peak = right_peak
        p.laplace_message = message
        results[peak] = {
            "se_integral_rel": se_integral,
            "se_x0": se_x0,
            "area_corr": area_corr,
            "area_peak": area_peak,
        }

    logger.info(
        f"Laplace analysis done (noise {sigma:.3g})"
        + (f", {int(np.sum(~keep))} degenerate direction(s)" if not np.all(keep) else "")
    )
    return results
