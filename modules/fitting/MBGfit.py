from modules.data_structures import (
    FitQualityPeakMetrics,
    FitSummary,
    MSData,
    peak_params,
    get_global_msdata_ref,
    get_session,
)
import dearpygui.dearpygui as dpg
from modules.finding_callback import finding_settings, get_smoothing_window
from modules.fitting.fitting_quality import (
    advanced_statistical_analysis,
    calculate_fit_quality_metrics,
    laplace_covariance_analysis,
)
from modules.math import combine_errors
from modules.fitting.peak_starting_points import update_peak_starting_points
import numpy as np
from modules.utils import log
from modules.rendercallback import RenderCallback, get_global_render_callback_ref
from modules.fitting.draw_MBG import show_MBG
from msmbg_core.fitting.mbg_fit import (  # noqa: F401  (re-exported)
    CRITERION_TEXT,
    FitRun,
    stop_reason_text,
)
from msmbg_core.settings import FitSettings
from msmbg_core.fitting import error_analysis as core_error_analysis
from msmbg_core.fitting.error_analysis import ErrorAnalysisPlan


def fit_settings() -> FitSettings:
    """Copy the widgets of the Fitting tab into the session settings."""
    settings = get_session().fit
    settings.lorentzian = dpg.get_value("use_lorentzian_checkbox")
    settings.max_iterations = dpg.get_value("fitting_iterations")
    settings.theta_threshold = dpg.get_value("theta_threshold_selector")
    settings.r2_threshold = dpg.get_value("fitting_r2")
    settings.r2_flat_percent = dpg.get_value("fitting_r2_flat")
    settings.use_filtered = dpg.get_value("use_filtered")
    settings.use_gaussian = dpg.get_value("use_gaussian")
    settings.use_reduced = dpg.get_value("use_reduced")
    settings.accept_only_improving = dpg.get_value("accept_only_improving")
    return settings


def MBG_fit(render_callback: RenderCallback):
    """Run the fit of the session, showing every iteration in the Fitting tab."""
    spectrum = get_global_msdata_ref()
    finding_settings()
    fit_settings()
    run = FitRun(get_session())
    for progress in run:
        render_callback.execute()
        if dpg.get_value("stop_fitting_button") or render_callback.stop_fitting:
            dpg.set_item_label("stop_fitting_button", "Stopping...")
            run.stop_requested = True
        show_MBG(spectrum, True)
        if dpg.get_value("show_residual_checkbox"):
            dpg.set_value("residual", [run.data_x.tolist(), run.residual().tolist()])
        dpg.set_value("Fitting_indicator_text", progress.text)
    if run.succeeded:
        dpg.set_value("Fitting_indicator_text", run.final_text)


def r2_flat_threshold() -> float:
    """R² flatness setting of the UI, as a fraction (the UI shows %)."""
    return dpg.get_value("fitting_r2_flat") / 100.0


def run_advanced_statistical_analysis():
    """Bootstrap and random restarts of the session's fit, on the process pool."""
    render_callback = get_global_render_callback_ref()
    fit_settings()
    plan = ErrorAnalysisPlan.prepare(get_session())
    if plan is None:
        return

    error_bootstrap = advanced_statistical_analysis(plan.bootstrap(), render_callback)
    if error_bootstrap is False:
        return

    errors_random_start = advanced_statistical_analysis(plan.restarts(), render_callback)
    if errors_random_start is False and dpg.get_value("stop_fitting_button"):
        return  # stopped by the user: keep the previous errors

    plan.store(error_bootstrap, errors_random_start)


def update_peak_params(peak_list, popt, spectrum: MSData):
    i = 0
    for peak in peak_list:
        A_fit, x0_fit, sigma_L_fit, sigma_R_fit = popt[i * 4 : (i + 1) * 4]
        spectrum.peaks[peak].A_refined = A_fit
        spectrum.peaks[peak].x0_refined = x0_fit
        spectrum.peaks[peak].sigma_L = sigma_L_fit
        spectrum.peaks[peak].sigma_R = sigma_R_fit
        spectrum.peaks[peak].fitted = True
        i += 1
