"""
The multi bi-Gaussian fit.

The fit runs as a generator, one step per iteration, so that the caller (a desktop
callback, a browser worker) displays progress and can stop it between iterations:

    run = FitRun(session)
    for progress in run:
        ...                       # show progress.text, run.model_curve(), ...
        run.stop_requested = ...  # ends the fit at the next iteration
    run.summary                   # FitSummary, None if the fit could not start
"""

from __future__ import annotations

import dataclasses
import logging
import time
from dataclasses import dataclass
from typing import Iterator, Optional

import numpy as np

from msmbg_core.data_structures import (
    FitQualityPeakMetrics,
    FitSummary,
    MSData,
    peak_params,
)
from msmbg_core.fitting.peak_starting_points import update_peak_starting_points
from msmbg_core.fitting.quality import (
    CONVERGENCE_WINDOW,
    ConvergenceMonitor,
    FitQualityMetrics,
    FitQualityMetricsReduced,
    R2FlatnessMonitor,
    calculate_fit_quality_metrics,
)
from msmbg_core.fitting.refiner import is_increasing, refine_iteration
from msmbg_core.math import bi_gaussian_integral, bi_Lorentzian_integral
from msmbg_core.session import Session

logger = logging.getLogger(__name__)


@dataclass
class FitProgress:
    """State of the fit at the start of an iteration, before its refinement step."""

    iteration: int
    weighted_rmse: float
    r_squared: float
    delta_theta: float  # largest parameter move, in error bars (nan until measured)
    r2_flat_gain: float  # relative residual drop per window (nan until measured)
    text: str  # one-line description, as shown by the desktop application


class FitRun:
    """
    One run of the fit on a session. The settings are copied when the run is
    created: changing them afterwards does not affect a fit in progress.
    """

    def __init__(self, session: Session):
        self.session = session
        self.spectrum: MSData = session.spectrum
        self.settings = dataclasses.replace(session.fit)
        self.smoothing_window = session.finding.smoothing_window
        self.baseline_window = session.finding.baseline_window
        self.stop_requested = False
        self.succeeded = False
        self.final_text = ""
        # Data the fit works on (smoothed when settings.use_filtered)
        self.data_x: Optional[np.ndarray] = None
        self.data_y: Optional[np.ndarray] = None
        # Model on data_x at the iteration the fit is suspended at (see model_on_data)
        self._model: Optional[np.ndarray] = None

    def __iter__(self) -> Iterator[FitProgress]:
        return fit_steps(self)

    @property
    def summary(self) -> Optional[FitSummary]:
        return self.spectrum.fit_summary

    def model_on_data(self) -> np.ndarray:
        """
        The current model on data_x. While the fit is suspended at an iteration it
        is the model computed for the metrics of that iteration, not a new evaluation.
        """
        if self._model is not None:
            return self._model
        return self.spectrum.calculate_mbg(self.data_x, fitting=True)

    def residual(self) -> np.ndarray:
        """Fitted data minus the current model, on data_x."""
        return self.data_y - self.model_on_data()

    def model_curve(self) -> tuple[np.ndarray, np.ndarray]:
        """The current model over the working range, for display."""
        x = np.linspace(
            np.min(self.spectrum.working_data[:, 0]),
            np.max(self.spectrum.working_data[:, 0]),
            self.spectrum.working_data.shape[0] // 2,
        )
        return x, self.spectrum.calculate_mbg(x, fitting=True)


def initial_peaks_parameters(
    spectrum: MSData, use_reduced: bool, asymmetry=1.8
) -> None | list[int]:
    # initial_params = []
    working_peak_list = []
    i = 0
    working_peaks: dict[int, peak_params] = {}

    reduce_width_var = use_reduced

    if spectrum.peaks is None:
        logger.info("No peaks are detected. Please run peak detection first")
        return None

    width_l = [spectrum.peaks[peak].width for peak in spectrum.peaks]
    std_width = np.std(width_l)
    med_width = np.median(width_l)

    for peak in spectrum.peaks:

        x0_guess = spectrum.peaks[peak].x0_init

        if spectrum.peaks[peak].do_not_fit:
            spectrum.peaks[peak].fitted = False
            continue

        if (
            x0_guess < spectrum.working_data[:, 0][0]
            or x0_guess > spectrum.working_data[:, 0][-1]
        ):
            logger.info(f"Peak {i} is out of bounds. Skipping")
            i += 1
            continue

        width_init = spectrum.peaks[peak].width
        if reduce_width_var:
            width_init = med_width * 0.8 + 0.2 * width_init

        # Select working data within x0_guess ± width_init
        mask = (spectrum.working_data[:, 0] >= x0_guess - width_init * 2) & (
            spectrum.working_data[:, 0] <= x0_guess + width_init * 2
        )
        working_data_peak = spectrum.working_data[mask]
        if len(working_data_peak) > 1:
            sampling_rate = np.mean(np.diff(working_data_peak[:, 0]))
        else:
            sampling_rate = np.mean(np.diff(spectrum.working_data[:, 0]))

        sigma_L_guess = width_init * 0.7 / 2
        sigma_R_guess = sigma_L_guess * asymmetry
        #     [A_guess, x0_guess, sigma_L_guess, sigma_R_guess, sampling_rate]
        # )
        working_peak_list.append(peak)

        spectrum.peaks[peak].sigma_L_init = float(sigma_L_guess)
        spectrum.peaks[peak].sigma_R_init = float(sigma_R_guess)
        spectrum.peaks[peak].fitted = False
        spectrum.peaks[peak].sampling_rate = float(sampling_rate)

        i += 1

    if working_peak_list == []:
        logger.info(
            "No peaks are within the data range. Please adjust the peak detection parameters"
        )
        return None

    return working_peak_list


def fit_steps(run: "FitRun") -> Iterator[FitProgress]:
    spectrum = run.spectrum
    spectrum.peak_model = "lorentzian" if run.settings.lorentzian else "gaussian"
    spectrum.fit_summary = None
    spectrum.correct_baseline(run.baseline_window)
    working_peak_list = initial_peaks_parameters(spectrum, run.settings.use_reduced)
    run.session.working_peak_list = working_peak_list
    if working_peak_list is None:
        return

    spectrum.laplace_integral_corr = None
    i = 0
    for peak in working_peak_list:
        spectrum.peaks[peak].A_refined = spectrum.peaks[peak].A_init
        spectrum.peaks[peak].x0_refined = spectrum.peaks[peak].x0_init
        spectrum.peaks[peak].sigma_L = spectrum.peaks[peak].sigma_L_init
        spectrum.peaks[peak].sigma_R = spectrum.peaks[peak].sigma_R_init
        spectrum.peaks[peak].se_sigma_L = -1
        spectrum.peaks[peak].se_sigma_R = -1
        spectrum.peaks[peak].se_A = -1
        spectrum.peaks[peak].se_x0 = -1
        spectrum.peaks[peak].se_integral = -1
        spectrum.peaks[peak].se_integral_bootstrap = -1.0
        spectrum.peaks[peak].se_integral_restart = -1.0
        spectrum.peaks[peak].se_x0_bootstrap = -1.0
        spectrum.peaks[peak].se_x0_restart = -1.0
        spectrum.peaks[peak].regression_fct = (0.0, 0.0)
        spectrum.peaks[peak].fit_quality = FitQualityPeakMetrics(0.0, 0.0, 1.0, 0.0)
        spectrum.peaks[peak].marked_bad = None  # automatic again: from the new fit's error
        spectrum.peaks[peak].integral = 0.0
        spectrum.peaks[peak].fitted = False
        spectrum.peaks[peak].laplace_se_integral = -1.0
        spectrum.peaks[peak].laplace_se_x0 = -1.0
        spectrum.peaks[peak].laplace_area_corr = 0.0
        spectrum.peaks[peak].laplace_area_peak = -1
        spectrum.peaks[peak].laplace_corr_left = 0.0
        spectrum.peaks[peak].laplace_corr_right = 0.0
        spectrum.peaks[peak].laplace_left_peak = -1
        spectrum.peaks[peak].laplace_right_peak = -1
        spectrum.peaks[peak].laplace_message = ""
        i += 1

    yield from refine_peak_parameters(run, working_peak_list)
    logger.info("Fitting done with no error")

    update_peak_starting_points(spectrum)
    update_peak_integrals(spectrum)
    run.succeeded = True


def update_peak_integrals(spectrum: MSData) -> None:
    """Integral of every fitted peak, from its fitted amplitude and widths."""
    for p in spectrum.peaks.values():
        if not p.fitted:
            continue
        if spectrum.peak_model == "lorentzian":
            p.integral = bi_Lorentzian_integral(p.A_refined, p.sigma_L, p.sigma_R)
        else:
            p.integral = bi_gaussian_integral(p.A_refined, p.sigma_L, p.sigma_R)


def refine_peak_parameters(run: "FitRun", working_peak_list) -> Iterator[FitProgress]:
    """
    The iterations of the fit, as a generator: one FitProgress per iteration, at the
    point where the fit can be displayed or stopped (run.stop_requested).
    """
    spectrum = run.spectrum
    settings = run.settings
    iterations = settings.max_iterations
    theta_threshold = settings.theta_threshold
    use_filtered = settings.use_filtered
    use_gaussian = settings.use_gaussian
    original_peaks: dict[int, peak_params] = {
        peak: spectrum.peaks[peak] for peak in working_peak_list
    }
    data_x = spectrum.working_data[:, 0]
    data_y = spectrum.baseline_corrected[:, 1]

    iterations_list = [i for i in range(len(working_peak_list))]
    start = time.time()

    if use_filtered:
        window_length = run.smoothing_window
        data_x = spectrum.baseline_corrected[:, 0]
        data_y = np.array(
            spectrum.get_filtered_data(window_length=window_length, baseline=True)
        )

    else:
        data_x = spectrum.baseline_corrected[:, 0]
        data_y = spectrum.baseline_corrected[:, 1]

    ## Iteration loop start here
    ##############################
    k = 0
    sigma_L_mean, sigma_R_mean, sigma_L_std, sigma_R_std = -1, -1, -1, -1
    # theta_threshold: largest allowed move per window, in Laplace error bars
    monitor = ConvergenceMonitor(
        spectrum,
        working_peak_list,
        spectrum.baseline_corrected[:, 0],
        spectrum.baseline_corrected[:, 1],
        threshold=theta_threshold,
    )
    delta_theta = float("nan")
    theta_converged = False
    metric_history = []
    oscillation_detected = False

    current_metric = 0.0
    r_squared = 0.0
    r_squared_convergence = settings.r2_threshold
    flatness = R2FlatnessMonitor(settings.r2_flat_threshold)
    accept_only_improving = bool(settings.accept_only_improving)
    run.data_x, run.data_y = data_x, data_y
    increasing = is_increasing(data_x)
    stop_reason = "max_iter"  # overwritten if another criterion ends the loop
    for k in range(iterations + 1):

        iteration_start = time.time()
        if run.stop_requested:
            logger.info("Fitting stopped by user")
            stop_reason = "user"
            break

        quality_metrics: FitQualityMetricsReduced = calculate_fit_quality_metrics(
            data_x, data_y, spectrum, working_peak_list, rmse_only=True
        )
        if settings.use_reduced:
            sigma_L_mean = quality_metrics.sigma_L_mean
            sigma_R_mean = quality_metrics.sigma_R_mean
            sigma_L_std = quality_metrics.sigma_L_std
            sigma_R_std = quality_metrics.sigma_R_std

        widths = (sigma_L_mean, sigma_R_mean, sigma_L_std, sigma_R_std)
        # Use weighted RMSE for convergence check
        current_metric = quality_metrics.weighted_rmse
        r_squared = quality_metrics.r_squared
        metric_history.append(current_metric)

        if len(metric_history) >= 4:
            recent = metric_history[-4:]
            if (
                recent[0] < recent[1] > recent[2] < recent[3]
                or recent[0] > recent[1] < recent[2] > recent[3]
            ):
                oscillation_detected = True
                print("Oscillation detected in fitting metrics")

        # check for parameter convergence (every CONVERGENCE_WINDOW iterations)
        if monitor.update(k):
            delta_theta = monitor.last_move
            theta_converged = monitor.converged

        text = (
            f"Iter {k}: wRMSE: {current_metric:.4f}, R²: {r_squared:.4f}, largest move: "
            + (
                f"{delta_theta:.2f} error bars / {CONVERGENCE_WINDOW} it."
                if np.isfinite(delta_theta)
                else "measuring..."
            )
            + (
                f", R² gain: {100 * flatness.last_gain:.3g} % / {flatness.window} it."
                if np.isfinite(flatness.last_gain)
                else ""
            )
            + f", iteration time: {time.time() - iteration_start:.2f}s"
        )
        # The fit can be displayed, and stopped, here
        run._model = quality_metrics.model
        yield FitProgress(
            iteration=k,
            weighted_rmse=float(current_metric),
            r_squared=float(r_squared),
            delta_theta=float(delta_theta),
            r2_flat_gain=float(flatness.last_gain),
            text=text,
        )
        run._model = None  # the peaks change from here on
        if run.stop_requested:
            logger.info("Fitting stopped by user")
            stop_reason = "user"
            break
        alpha_convergence = 0.95
        # Check convergence using multiple criteria
        r2_converged = r_squared > r_squared_convergence
        flat_converged = flatness.update(r_squared)
        criteria_met = [
            name
            for name, met in (
                ("theta", theta_converged),
                ("r2", r2_converged),
                ("flat", flat_converged),
            )
            if met
        ]
        if criteria_met:
            stop_reason = "+".join(criteria_met)
            break

        if oscillation_detected:
            alpha_convergence = 0.4
        # elif k < 25:
        #     alpha_convergence = 0.95
        # elif k < 50:
        #     alpha_convergence = 0.7
        # elif k < 100:
        #     alpha_convergence = 0.5
        if flatness.last_gain < 0:
            accept_only_improving = True

        if len(metric_history) >= 5 and oscillation_detected:
            recent = metric_history[-5:]
            if all(recent[i] >= recent[i + 1] for i in range(4)):  # Monotonic decrease
                oscillation_detected = False

        # Shuffle iterations order for next pass
        iterations_list = np.random.permutation(
            iterations_list
        )  # do not use the same order every iteration
        for i in iterations_list:
            peak = working_peak_list[i]
            refine_iteration(
                peak=peak,
                data_x=data_x,
                data_y=data_y,
                spectrum=spectrum,
                original_peak_width=original_peaks[peak].width,
                force_gaussian=use_gaussian,
                widths=widths,
                alpha=alpha_convergence,
                accept_only_improving=accept_only_improving,
                increasing=increasing,
            )

    ##############################
    # End of iteration loop
    ##############################
    full_quality_metrics: FitQualityMetrics = calculate_fit_quality_metrics(
        data_x,
        data_y,
        spectrum,
        working_peak_list,
    )

    chi_squared = full_quality_metrics.chi_squared_reduced

    signal_to_noise = full_quality_metrics.signal_to_noise
    peaks_error = [
        full_quality_metrics.peak_quality[peak].relative_error
        for peak in working_peak_list
        if peak in full_quality_metrics.peak_quality
    ]
    r_squared = full_quality_metrics.r_squared

    time_taken = time.time() - start
    fit_summary = FitSummary(
        stop_reason=stop_reason,
        iterations_done=k,
        max_iterations=iterations,
        delta_theta=float(delta_theta),
        theta_threshold=theta_threshold,
        r_squared=float(r_squared),
        r_squared_threshold=r_squared_convergence,
        weighted_rmse=float(current_metric),
        chi_squared_reduced=float(chi_squared),
        signal_to_noise=float(signal_to_noise),
        aic=float(full_quality_metrics.aic),
        bic=float(full_quality_metrics.bic),
        residual_autocorr=float(full_quality_metrics.residual_autocorr),
        time_taken=time_taken,
        r2_flat_gain=flatness.last_gain,
        r2_flat_threshold=flatness.threshold,
    )
    spectrum.fit_summary = fit_summary
    logger.info(
        f"{stop_reason_text(fit_summary)}: R²={r_squared:.4f}, X²r={chi_squared:.3f}, SNR={signal_to_noise:.1f}, Time: {time_taken:.2f}s"
    )

    median_error = np.median(peaks_error) if peaks_error else float("nan")
    run.final_text = (
        f"{stop_reason_text(fit_summary)} after {k} iterations. wRMSE={current_metric:.4f}, R²={r_squared:.4f}, "
        f"X²r={chi_squared:.3f}, Median peak error={median_error:.4f}, Time: {time_taken:.2f}s"
    )

    for peak in working_peak_list:
        spectrum.peaks[peak].fitted = True
        spectrum.peaks[peak].fit_quality = full_quality_metrics.peak_quality.get(
            peak, FitQualityPeakMetrics(0.0, 0.0, 1.0, 0.0)
        )



CRITERION_TEXT = {
    "theta": "parameters stable",
    "r2": "R² above threshold",
    "flat": "R² no longer improving",
}


def stop_reason_text(fit_summary: FitSummary) -> str:
    reason = fit_summary.stop_reason
    if reason == "max_iter":
        return "Not converged: iteration limit reached"
    if reason == "user":
        return "Stopped by user"
    return "Converged: " + " and ".join(
        CRITERION_TEXT.get(name, name) for name in reason.split("+")
    )
