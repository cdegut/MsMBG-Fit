"""
Error analysis by refitting: parametric bootstrap and random restarts.

The analysis is split so that any kind of worker pool can run it:

    analysis = RefitAnalysis(...)                 # or ErrorAnalysisPlan, below
    tasks = analysis.make_tasks(start, end)       # small, picklable
    result = run_task(task, analysis.context)     # one refit, anywhere
    analysis.add_result(result)
    errors = analysis.collect()

analysis.context holds what every refit shares (the spectrum): send it to each
worker once, not with every task. Nothing here starts a process or a thread.
"""

from __future__ import annotations

import copy
import logging
from copy import deepcopy
from dataclasses import dataclass
from typing import Callable, Dict, Literal, Optional

import numpy as np

from msmbg_core.data_structures import MSData, peak_params
from msmbg_core.fitting.peak_starting_points import update_peak_starting_points
from msmbg_core.fitting.quality import (
    BOOTSTRAP_CONVERGENCE_WINDOW,
    CONVERGENCE_WINDOW,
    R2_EXTRA_FRACTION,
    RESTART_R2_EXTRA_FRACTION,
    ConvergenceMonitor,
    FitQualityMetricsReduced,
    R2FlatnessMonitor,
    calculate_fit_quality_metrics,
    laplace_covariance_analysis,
)
from msmbg_core.fitting.refiner import is_increasing, refine_iteration
from msmbg_core.math import bootstrap_std, combine_errors, correlated_noise
from msmbg_core.session import Session

logger = logging.getLogger(__name__)

# Number of refits, and iteration cap of a bootstrap refit (it starts from the
# fitted solution); a restart refit is capped like the main fit
BOOTSTRAP_SAMPLES = 512
BOOTSTRAP_MAX_ITERATIONS = 500
# A bootstrap refit starts at the solution and can meet the stop criteria at once:
# it runs at least this, or this fraction of the main fit's iterations if larger
BOOTSTRAP_MIN_ITERATIONS = 10
BOOTSTRAP_MIN_FRACTION = 0.1
RESTART_SAMPLES = 16  # one round of refits on a 16-core machine

Method = Literal["bootstrap-parametric", "bootstrap-residual", "initial"]


@dataclass
class PerturbationFitErrorMetrics:
    A: list[float]
    x0: list[float]
    sigma_L: list[float]
    sigma_R: list[float]
    integral: list[float]
    base: list[float]


@dataclass
class RefitContext:
    """What every refit of one analysis shares. Never modified by a refit."""

    spectrum: MSData
    data_x: np.ndarray


@dataclass
class RefitTask:
    """One refit: its starting parameters, its data and its stopping rules."""

    working_peaks: Dict[int, peak_params]
    data_y: np.ndarray
    n_iterations: int
    check_convergence: Literal["wRMSE", "theta-gradient", "both", False]
    theta_threshold: float
    wRMSE_threshold: float
    width_regularization: bool
    it_index: int
    convergence_window: int = CONVERGENCE_WINDOW
    r2_threshold: Optional[float] = None  # stop when R² is above it, as the main fit
    r2_flat_threshold: float = 0.0  # stop when the R² evolution is flat, as the main fit
    r2_extra_fraction: float = R2_EXTRA_FRACTION  # extra iterations once R² reached
    min_iterations: int = 0  # no stopping criterion applies before this
    accept_only_improving: bool = False  # refiner keeps only steps lowering the residual


def run_task(
    task: RefitTask,
    context: RefitContext,
    should_stop: Optional[Callable[[], bool]] = None,
) -> tuple[Dict[int, peak_params], bool, int]:
    """
    Run one refit: (fitted peaks, converged, iterations run). The fitted peaks are
    empty when the refit failed, was rejected or was stopped.
    """
    # The refit changes the peaks only: they are copied, the data are shared
    spectrum = copy.copy(context.spectrum)
    spectrum.peaks = deepcopy(context.spectrum.peaks)
    return quick_fit_model(
        spectrum,
        task.working_peaks,
        context.data_x,
        task.data_y,
        task.n_iterations,
        task.check_convergence,
        task.theta_threshold,
        task.wRMSE_threshold,
        task.width_regularization,
        task.it_index,
        task.convergence_window,
        task.r2_threshold,
        task.r2_flat_threshold,
        task.r2_extra_fraction,
        task.min_iterations,
        task.accept_only_improving,
        should_stop,
    )


def quick_fit_model(
    spectrum: MSData,
    working_peaks: Dict[int, peak_params],
    data_x: np.ndarray,
    data_y: np.ndarray,
    n_iterations=10,
    check_convergence: Literal["wRMSE", "theta-gradient", "both", False] = False,
    theta_threshold: float = 1e-4,
    wRMSE_threshold: float = 1e-4,
    width_regularization: bool = True,
    it_index: int = 0,
    convergence_window: int = CONVERGENCE_WINDOW,
    r2_threshold: Optional[float] = None,
    r2_flat_threshold: float = 0.0,
    r2_extra_fraction: float = R2_EXTRA_FRACTION,
    min_iterations: int = 0,
    accept_only_improving: bool = False,
    should_stop: Optional[Callable[[], bool]] = None,
) -> tuple[Dict[int, peak_params], bool, int]:
    iteration = 0
    try:
        converged = False
        # Create temporary spectrum copy to avoid modifying the original

        for peak in working_peaks:
            spectrum.peaks[peak].A_refined = working_peaks[peak].A_refined
            spectrum.peaks[peak].x0_refined = working_peaks[peak].x0_refined
            spectrum.peaks[peak].sigma_L = working_peaks[peak].sigma_L
            spectrum.peaks[peak].sigma_R = working_peaks[peak].sigma_R
            spectrum.peaks[peak].width = (
                working_peaks[peak].sigma_L + working_peaks[peak].sigma_R
            )

        widths = (-1, -1, -1, -1)
        r2_stop_at: Optional[int] = None  # last iteration once R² reached the threshold
        quality_metrics: Optional[FitQualityMetricsReduced] = None
        # theta_threshold: largest allowed move per window, in Laplace error bars
        monitor = ConvergenceMonitor(
            spectrum,
            list(working_peaks.keys()),
            data_x,
            data_y,
            threshold=theta_threshold,
            window=convergence_window,
        )
        flatness = R2FlatnessMonitor(r2_flat_threshold)
        increasing = is_increasing(data_x)
        for iteration in range(n_iterations):
            if should_stop is not None and should_stop():
                return {}, False, iteration
            random_list = np.random.permutation(list(working_peaks.keys()))
            if width_regularization and quality_metrics:
                widths = (
                    quality_metrics.sigma_L_mean,
                    quality_metrics.sigma_R_mean,
                    quality_metrics.sigma_L_std,
                    quality_metrics.sigma_R_std,
                )

            for peak in random_list:
                refine_iteration(
                    peak=peak,
                    data_x=data_x,
                    data_y=data_y,
                    spectrum=spectrum,
                    original_peak_width=spectrum.peaks[peak].width,
                    force_gaussian=False,
                    widths=widths,
                    accept_only_improving=accept_only_improving,
                    increasing=increasing,
                )

            quality_metrics = calculate_fit_quality_metrics(
                data_x,
                data_y,
                spectrum,
                list(working_peaks.keys()),
                rmse_only=True,
            )

            # The criteria are tracked from the start, but none can end the refit
            # before min_iterations (it must first respond to its own data)
            may_stop = iteration + 1 >= min_iterations

            # Same stopping rule as the main fit: R² above the threshold, then
            # r2_extra_fraction more iterations so that the refit moves towards
            # the optimum instead of stopping on the threshold boundary
            if r2_stop_at is None and r2_threshold is not None and quality_metrics.r_squared > r2_threshold:
                converged = True
                r2_stop_at = iteration + max(1, int(np.ceil(r2_extra_fraction * (iteration + 1))))
            if may_stop and r2_stop_at is not None and iteration >= r2_stop_at:
                break

            # R² no longer improving: more iterations would not change the fit
            if flatness.update(quality_metrics.r_squared) and may_stop:
                converged = True
                break

            if check_convergence:
                rmse_converged = False
                theta_converged = False
                if check_convergence == "wRMSE" or check_convergence == "both":
                    rmse_converged = quality_metrics.weighted_rmse < wRMSE_threshold

                if check_convergence == "theta-gradient" or check_convergence == "both":
                    monitor.update(iteration + 1)
                    theta_converged = monitor.converged

                if check_convergence == "both":
                    criterion_met = bool(rmse_converged and theta_converged)
                elif check_convergence == "wRMSE":
                    criterion_met = rmse_converged
                else:
                    criterion_met = bool(theta_converged)
                # During the iterations after R² was reached, a refit that is not
                # yet stable stays converged (R²) and simply runs on
                if criterion_met and may_stop:
                    converged = True
                    break

        if check_convergence and not converged:
            full_quality_metrics = calculate_fit_quality_metrics(
                data_x,
                data_y,
                spectrum,
                list(working_peaks.keys()),
            )

            print(
                f"Quick fit did not converge in {n_iterations} iterations \n",
                "chi squared:",
                full_quality_metrics.chi_squared_reduced,
                "\n",
                "R²:",
                full_quality_metrics.r_squared,
                "\n",
                "wRMSE:",
                full_quality_metrics.weighted_rmse,
                f"/ {wRMSE_threshold} \n",
                "RMSE:",
                full_quality_metrics.rmse,
                "\n",
            )
            if (
                full_quality_metrics.chi_squared_reduced > 10.0
                or full_quality_metrics.r_squared < 0.8
                or full_quality_metrics.weighted_rmse > wRMSE_threshold * 4
            ):
                print("Very poor fit detected, rejecting results.")
                return {}, False, iteration

        # Store the fitted parameters
        update_peak_starting_points(spectrum)
        for peak in working_peaks:
            A = spectrum.peaks[peak].A_refined
            x0 = spectrum.peaks[peak].x0_refined
            sigma_L = spectrum.peaks[peak].sigma_L
            sigma_R = spectrum.peaks[peak].sigma_R

            # Sanity check: reject obviously bad fits
            if (
                A > 0
                and sigma_L > 0
                and sigma_R > 0
                and not np.isnan(A)
                and not np.isnan(x0)
                and not np.isnan(sigma_L)
                and not np.isnan(sigma_R)
            ):
                working_peaks[peak].A_refined = A
                working_peaks[peak].x0_refined = x0
                working_peaks[peak].sigma_L = sigma_L
                working_peaks[peak].sigma_R = sigma_R
                working_peaks[peak].regression_fct = spectrum.peaks[peak].regression_fct
                working_peaks[peak].integral = spectrum.peaks[peak].integral

        return working_peaks, converged, iteration

    except Exception as e:
        print(f"Quick fit iteration {it_index} failed: {e}")
        return {}, False, iteration


def pack_parameters(peaks_dict: dict[int, peak_params]) -> np.ndarray:
    """Flatten all peak parameters into a single 1D array."""
    theta = []
    for pid in sorted(peaks_dict.keys()):
        p = peaks_dict[pid]
        theta.extend([p.A_refined, p.x0_refined, p.sigma_L, p.sigma_R])
    return np.array(theta, dtype=float)


def _make_bootstrap_task(
    method: Literal["bootstrap-parametric", "bootstrap-residual"],
    b: int,
    spectrum: MSData,
    working_peak_list: list[int],
    data_x: np.ndarray,
    rescale: float,
    residuals: np.ndarray,
    y_fitted: np.ndarray,
    sigma_hat: float,
    micro_iteration: int,
    check_convergence: Literal["wRMSE", "theta-gradient", "both", False],
    theta_threshold: float,
    wRMSE_threshold: float,
):
    working_peaks: Dict[int, peak_params] = {}
    if method == "bootstrap-residual" or method == "bootstrap-parametric":
        noise_scale_A = 0.01 * rescale
        noise_scale_X0 = 0.02 * rescale
        noise_scale_w = 0.02 * rescale

        if method == "bootstrap-parametric":
            # Same spectrum as the residual, not white: neighbouring points of
            # the residual are correlated, white noise would understate the errors
            task_data_y = y_fitted + correlated_noise(residuals)

        else:  # residual bootstrap
            bootstrap_indices = np.random.choice(
                len(residuals), size=len(residuals), replace=True
            )
            resampled_residuals = residuals[bootstrap_indices]
            task_data_y = y_fitted + resampled_residuals

        for peak in working_peak_list:
            search_width = spectrum.peaks[peak].sigma_L + spectrum.peaks[peak].sigma_R
            working_peaks[peak] = peak_params(
                A_refined=spectrum.peaks[peak].A_refined
                * (1 + np.random.randn() * noise_scale_A),
                x0_refined=spectrum.peaks[peak].x0_refined
                + (np.random.randn() * search_width * noise_scale_X0),
                sigma_L=spectrum.peaks[peak].sigma_L
                * (1 + np.random.randn() * noise_scale_w),
                sigma_R=spectrum.peaks[peak].sigma_R
                * (1 + np.random.randn() * noise_scale_w),
            )
        task = RefitTask(
            working_peaks=working_peaks,
            data_y=task_data_y,
            n_iterations=micro_iteration,
            check_convergence=check_convergence,
            theta_threshold=theta_threshold,
            wRMSE_threshold=wRMSE_threshold,
            width_regularization=True,
            it_index=b,
            # Starts from the fitted solution: settles quickly, short window
            convergence_window=BOOTSTRAP_CONVERGENCE_WINDOW,
        )

        return task


def _make_initial_refit_task(
    data_y: np.ndarray,
    b: int,
    spectrum: MSData,
    working_peak_list: list[int],
    data_x: np.ndarray,
    micro_iteration: int,
    check_convergence: Literal["wRMSE", "theta-gradient", "both", False],
    theta_threshold: float,
    wRMSE_threshold: float,
):
    working_peaks: Dict[int, peak_params] = {}
    noise_scale_A = 0.2
    noise_scale_X0 = 0.1
    noise_scale_w = 0.2  # this is the critical value
    max_z = 2.5  # draws are capped so that rare extreme starts do not dominate the spread
    neighbour_gap_fraction = 0.4  # an apex moves at most this fraction of the gap to a neighbour

    task_data_y = data_y.copy()

    def z():
        return float(np.clip(np.random.randn(), -max_z, max_z))

    # Apex bounds keep the peaks in order: a swap of two close peaks would mix
    # their integrals in the spread
    by_position = sorted(working_peak_list, key=lambda p: spectrum.peaks[p].x0_init)
    positions = [spectrum.peaks[p].x0_init for p in by_position]
    x0_bounds = {}
    for i, peak in enumerate(by_position):
        low = (
            positions[i] - neighbour_gap_fraction * (positions[i] - positions[i - 1])
            if i > 0
            else -np.inf
        )
        high = (
            positions[i] + neighbour_gap_fraction * (positions[i + 1] - positions[i])
            if i < len(positions) - 1
            else np.inf
        )
        x0_bounds[peak] = (low, high)

    for peak in working_peak_list:
        p = spectrum.peaks[peak]
        # Same reference as the other parameters: the starting widths
        search_width = p.sigma_L_init + p.sigma_R_init
        noise_scale_X0_applied = (
            noise_scale_X0 * 2.0 if p.user_added else noise_scale_X0
        )  # be harder on user added peaks
        # Log-normal jitter: symmetric in ratio (x0.6 as likely as x1.6) and positive
        working_peaks[peak] = peak_params(
            A_refined=p.A_init * np.exp(z() * noise_scale_A),
            x0_refined=float(
                np.clip(
                    p.x0_init + z() * search_width * noise_scale_X0_applied,
                    *x0_bounds[peak],
                )
            ),
            sigma_L=p.sigma_L_init * np.exp(z() * noise_scale_w),
            sigma_R=p.sigma_R_init * np.exp(z() * noise_scale_w),
        )
    task = RefitTask(
        working_peaks=working_peaks,
        data_y=task_data_y,
        n_iterations=micro_iteration,
        check_convergence=check_convergence,
        theta_threshold=theta_threshold,
        wRMSE_threshold=wRMSE_threshold,
        width_regularization=True,
        it_index=b,
        r2_extra_fraction=RESTART_R2_EXTRA_FRACTION,
    )

    return task


class RefitAnalysis:
    """
    One series of refits (bootstrap or random restarts) of the current fit:
    builds the tasks, gathers their results and turns them into standard errors.
    Refits stop like the main fit: parameters stable (theta_threshold), R² above
    r2_threshold, or R² evolution flat (r2_flat_threshold), but not before
    min_iterations.
    """

    def __init__(
        self,
        spectrum: MSData,
        working_peak_list: list[int],
        data_x: np.ndarray,
        data_y: np.ndarray,
        macro_iteration=100,
        micro_iteration=10,
        method: Method = "bootstrap-parametric",
        check_convergence: Literal["wRMSE", "theta-gradient", "both", False] = False,
        wRMSE_threshold: float = 100.0,
        theta_threshold: float = 1e-4,
        r2_threshold: Optional[float] = None,
        r2_flat_threshold: float = 0.0,
        min_iterations: int = 0,
        accept_only_improving: bool = False,
    ):
        self.spectrum = spectrum
        self.working_peak_list = working_peak_list
        self.data_x, self.data_y = data_x, data_y
        self.n_refits = macro_iteration
        self.micro_iteration = micro_iteration
        self.method: Method = method
        self.check_convergence = check_convergence
        self.wRMSE_threshold = wRMSE_threshold
        self.theta_threshold = theta_threshold
        self.r2_threshold = r2_threshold
        self.r2_flat_threshold = r2_flat_threshold
        self.min_iterations = min_iterations
        self.accept_only_improving = accept_only_improving
        self.context = RefitContext(spectrum=spectrum, data_x=data_x)

        # Fitted values and residuals of the fit being analysed
        self.y_fitted = spectrum.calculate_mbg(data_x, fitting=True)
        self.residuals = data_y - self.y_fitted
        mad = np.median(np.abs(self.residuals - np.median(self.residuals)))
        self.sigma_hat = 1.4826 * mad

        self.perturbation_results: dict[int, PerturbationFitErrorMetrics] = {
            peak: PerturbationFitErrorMetrics(
                A=[], x0=[], sigma_L=[], sigma_R=[], integral=[], base=[]
            )
            for peak in working_peak_list
        }
        # Refits finished / converged / rejected so far
        self.count = 0
        self.successful = 0
        self.rejected = 0
        self.iterations: list[int] = []  # iterations run by each finished refit

        logger.info(f"Starting bootstrap with {macro_iteration} resamples...")

    @property
    def label(self) -> str:
        return "Refit with randomisation" if self.method == "initial" else "Bootstrap"

    def preview_noise(self) -> Optional[np.ndarray]:
        """
        An example of the data a parametric bootstrap refit works on (None for the
        other methods). It draws from the random stream, as the refits do.
        """
        if self.method != "bootstrap-parametric":
            return None
        return correlated_noise(self.residuals) + self.y_fitted

    def make_tasks(self, start: int, end: int) -> list[RefitTask]:
        """Tasks of the refits number start to end - 1."""
        tasks = []
        for b in range(start, end):
            if self.method in ("bootstrap-parametric", "bootstrap-residual"):
                task = _make_bootstrap_task(
                    spectrum=self.spectrum,
                    working_peak_list=self.working_peak_list,
                    data_x=self.data_x,
                    method=self.method,
                    b=b,
                    y_fitted=self.y_fitted,
                    wRMSE_threshold=self.wRMSE_threshold,
                    residuals=self.residuals,
                    sigma_hat=float(self.sigma_hat),
                    rescale=1.0,
                    micro_iteration=self.micro_iteration,
                    check_convergence=self.check_convergence,
                    theta_threshold=self.theta_threshold,
                )
            else:
                task = _make_initial_refit_task(
                    spectrum=self.spectrum,
                    working_peak_list=self.working_peak_list,
                    data_x=self.data_x,
                    data_y=self.data_y,
                    b=b,
                    micro_iteration=self.micro_iteration,
                    check_convergence=self.check_convergence,
                    wRMSE_threshold=self.wRMSE_threshold,
                    theta_threshold=self.theta_threshold,
                )

            task.r2_threshold = self.r2_threshold
            task.r2_flat_threshold = self.r2_flat_threshold
            task.min_iterations = min(self.min_iterations, self.micro_iteration)
            task.accept_only_improving = self.accept_only_improving
            tasks.append(task)
        return tasks

    def add_result(self, result: tuple[Dict[int, peak_params], bool, int]) -> None:
        """Record the result of run_task."""
        fitted_peaks, converged, iteration = result
        self.count += 1
        if converged:
            self.successful += 1
        self.iterations.append(iteration)

        if fitted_peaks == {}:
            self.rejected += 1
            return  # failed fit
        for peak in fitted_peaks:
            results = self.perturbation_results[peak]
            results.A.append(fitted_peaks[peak].A_refined)
            results.x0.append(fitted_peaks[peak].x0_refined)
            results.sigma_L.append(fitted_peaks[peak].sigma_L)
            results.sigma_R.append(fitted_peaks[peak].sigma_R)
            results.integral.append(fitted_peaks[peak].integral)
            results.base.append(
                -fitted_peaks[peak].regression_fct[1] / fitted_peaks[peak].regression_fct[0]
            )

    def progress_text(self) -> str:
        return (
            f"{self.label}: {self.count}/{self.n_refits} "
            f"({self.successful} converged, {self.rejected} rejected)"
        )

    def collect(self) -> dict:
        """Standard errors per peak (None for a peak with too few successful refits)."""
        final_result = {}
        for peak in self.working_peak_list:
            results = self.perturbation_results[peak]
            if len(results.A) < self.n_refits * 0.5:
                logger.info(
                    f"Warning: Peak {peak} had only {len(results.A)} successful fits"
                )
                final_result[peak] = None
                continue

            # The uncertainty of a parameter is the spread of its resampled values
            # (not the standard error of their mean, which shrinks with more resamples)
            final_result[peak] = {
                "A": bootstrap_std(results.A),
                "x0": bootstrap_std(results.x0),
                "sigma_L": bootstrap_std(results.sigma_L),
                "sigma_R": bootstrap_std(results.sigma_R),
                "integral": bootstrap_std(results.integral),
                "n_samples": len(results.A),
                "base": bootstrap_std(results.base),
            }

        logger.info(
            f"{'Random restarts' if self.method == 'initial' else 'Bootstrap'} complete: "
            f"{self.count - self.rejected}/{self.n_refits} fits used "
            f"({self.successful} converged, {self.rejected} rejected)"
        )
        return final_result


class ErrorAnalysisPlan:
    """
    The complete error analysis of a fitted session: Laplace errors, then a
    parametric bootstrap, then random restarts, combined per peak.

        plan = ErrorAnalysisPlan.prepare(session)      # None when nothing is fitted
        bootstrap = plan.bootstrap()                   # a RefitAnalysis: run it
        restarts = plan.restarts()                     # another one: run it
        plan.store(bootstrap.collect(), restarts.collect())
    """

    def __init__(self, session: Session, working_peak_list: list[int]):
        self.session = session
        self.spectrum = session.spectrum
        self.settings = session.fit
        self.working_peak_list = working_peak_list
        self.data_x = self.spectrum.baseline_corrected[:, 0]
        self.data_y = self.spectrum.baseline_corrected[:, 1]

        # Laplace errors of the current fit, combined with the bootstrap in store()
        laplace_covariance_analysis(self.spectrum)
        quality_metrics: FitQualityMetricsReduced = calculate_fit_quality_metrics(
            self.data_x, self.data_y, self.spectrum, working_peak_list, rmse_only=True
        )
        self.weighted_rmse = quality_metrics.weighted_rmse

    @classmethod
    def prepare(cls, session: Session) -> Optional["ErrorAnalysisPlan"]:
        spectrum = session.spectrum
        working_peak_list = session.working_peak_list
        if not working_peak_list:
            # Fit loaded from a file: no fit ran in this session
            working_peak_list = [
                peak
                for peak in spectrum.peaks
                if spectrum.peaks[peak].fitted and not spectrum.peaks[peak].do_not_fit
            ]
            session.working_peak_list = working_peak_list
        if not working_peak_list:
            logger.info("No fitted peaks: run the fitting first")
            return None
        return cls(session, working_peak_list)

    def _r2_threshold(self) -> float:
        summary = self.spectrum.fit_summary
        return summary.r_squared if summary is not None else self.settings.r2_threshold

    def bootstrap(self, samples: Optional[int] = None) -> RefitAnalysis:
        summary = self.spectrum.fit_summary
        return RefitAnalysis(
            spectrum=self.spectrum,
            working_peak_list=self.working_peak_list,
            data_x=self.data_x,
            data_y=self.data_y,
            method="bootstrap-parametric",
            macro_iteration=BOOTSTRAP_SAMPLES if samples is None else samples,
            micro_iteration=BOOTSTRAP_MAX_ITERATIONS,
            check_convergence="theta-gradient",
            wRMSE_threshold=self.weighted_rmse * 1.05,
            # Refits stop with the same convergence test as the main fit
            theta_threshold=self.settings.theta_threshold,
            r2_threshold=self._r2_threshold(),
            r2_flat_threshold=self.settings.r2_flat_threshold,
            accept_only_improving=bool(self.settings.accept_only_improving),
            min_iterations=max(
                BOOTSTRAP_MIN_ITERATIONS,
                int(
                    np.ceil(
                        BOOTSTRAP_MIN_FRACTION
                        * (summary.iterations_done if summary is not None else 0)
                    )
                ),
            ),
        )

    def restarts(self, samples: Optional[int] = None) -> RefitAnalysis:
        return RefitAnalysis(
            spectrum=self.spectrum,
            working_peak_list=self.working_peak_list,
            data_x=self.data_x,
            data_y=self.data_y,
            method="initial",
            macro_iteration=RESTART_SAMPLES if samples is None else samples,
            micro_iteration=self.settings.max_iterations,
            check_convergence="theta-gradient",
            wRMSE_threshold=self.weighted_rmse * 1.1,
            theta_threshold=self.settings.theta_threshold,
            r2_threshold=self._r2_threshold(),
            r2_flat_threshold=self.settings.r2_flat_threshold,
            accept_only_improving=bool(self.settings.accept_only_improving),
        )

    def store(self, error_bootstrap: dict, errors_random_start: Optional[dict]) -> None:
        """
        Store the standard errors in the peaks. Final error = largest of bootstrap,
        Laplace and random restarts (see combine_errors).
        """
        spectrum = self.spectrum
        for peak in self.working_peak_list:
            p = spectrum.peaks[peak]
            err_bs = error_bootstrap.get(peak)
            err_rs = errors_random_start.get(peak) if errors_random_start else None
            if err_bs is None and err_rs is None:
                continue

            def component(errors, key):
                if errors is None or not np.isfinite(errors[key]):
                    return -1.0
                return float(errors[key])

            p.se_integral_bootstrap = component(err_bs, "integral")
            p.se_integral_restart = component(err_rs, "integral")
            p.se_x0_bootstrap = component(err_bs, "x0")
            p.se_x0_restart = component(err_rs, "x0")
            laplace_integral = (
                p.laplace_se_integral * p.integral if p.laplace_se_integral > 0 else -1.0
            )

            p.se_integral = combine_errors(
                [p.se_integral_bootstrap, laplace_integral], p.se_integral_restart
            )
            p.se_x0 = combine_errors(
                [p.se_x0_bootstrap, p.laplace_se_x0], p.se_x0_restart
            )
            for key in ("A", "sigma_L", "sigma_R", "base"):
                setattr(
                    p,
                    f"se_{key}",
                    combine_errors([component(err_bs, key)], component(err_rs, key)),
                )
