"""
Headless driver of the current DearPyGUI application, for the golden tests.

It builds the same windows as main.py without showing a viewport, then drives the
application the way a user does: widget values are set with dpg.set_value and the
callbacks are called directly. Nothing here reimplements the science: every number
comes out of the application code.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

TESTS = Path(__file__).resolve().parent
REPO = TESTS.parent
if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

import dearpygui.dearpygui as dpg  # noqa: E402

_built = False


def build_app():
    """Create the DearPyGUI context and the application windows (as main.main does)."""
    global _built
    if _built:
        return
    from modules.dpg_style import create_styles
    from modules.finding_dpg import finding_window
    from modules.fitting.dpg_fitting import fitting_window
    from modules.intialise import (
        file_dialog,
        file_dialog_load_saved_data,
        file_dialog_save_data,
    )
    from modules.matching_dpg import matching_window
    from modules.rendercallback import get_global_render_callback_ref

    dpg.create_context()
    render_callback = get_global_render_callback_ref()
    create_styles()
    file_dialog(render_callback)
    file_dialog_load_saved_data(render_callback)
    file_dialog_save_data(render_callback)
    with dpg.window(label="Control", tag="Control"):
        with dpg.child_window(height=40):
            dpg.add_text(tag="message_box")
        with dpg.tab_bar(tag="tab_bar"):
            with dpg.tab(label="Home"):
                dpg.add_loading_indicator(tag="file_loading_indicator", show=False)
            with dpg.tab(label="Peak Finding"):
                finding_window(render_callback)
            with dpg.tab(label="Fitting and deconvolution"):
                fitting_window(render_callback)
            with dpg.tab(label="Matching"):
                matching_window(render_callback)
    dpg.bind_theme("light")
    _built = True


def session():
    from modules.data_structures import get_global_msdata_ref
    from modules.rendercallback import get_global_render_callback_ref

    return get_global_msdata_ref(), get_global_render_callback_ref()


from snapshots import array_summary, peaks_snapshot, plain  # noqa: E402


def text(tag: str):
    return dpg.get_value(tag) if dpg.does_item_exist(tag) else None


# ---------------------------------------------------------------- driver


class _SerialExecutor:
    """
    In-process stand-in for ProcessPoolExecutor: refits run one after the other on
    the caller's random stream, which makes the error analysis reproducible
    (worker processes each have their own random state).
    """

    def __init__(self, max_workers=None, initializer=None, initargs=()):
        if initializer is not None:
            initializer(*initargs)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        import modules.fitting.fitting_quality as fq

        fq._worker_stop_event = None
        return False

    def submit(self, fn, *args, **kwargs):
        from concurrent.futures import Future

        future = Future()
        try:
            future.set_result(fn(*args, **kwargs))
        except BaseException as error:  # reported through the future, as a pool does
            future.set_exception(error)
        return future


def pump(render_callback, frames: int = 30):
    """Stand-in for the render loop: lets the debounced baseline update happen."""
    for _ in range(frames):
        render_callback.execute()


def run_scenario(scenario: dict) -> dict:
    build_app()
    from modules import finding, finding_dpg, matching, matching_dpg
    from modules.finding_callback import get_smoothing_window, set_smoothing_window
    from modules.fitting import MBGfit, dpg_callbacks, fitting_quality
    from modules.intialise import finalise_loading

    spectrum, rc = session()
    snapshot: dict = {}
    np.random.seed(scenario["seed"])

    # ---- load
    finalise_loading(pd.read_csv(REPO / scenario["file"]), rc)
    pump(rc)

    # ---- pre-processing (Peak Finding tab, top half)
    if scenario["clip"] is not None:
        dpg.set_value("L_data_clipping", scenario["clip"][0])
        dpg.set_value("R_data_clipping", scenario["clip"][1])
        finding_dpg.data_clipper()
    dpg.set_value("baseline_window", scenario["baseline"]["window"])
    if scenario["baseline"]["on"]:
        dpg.set_value("baseline_correction_checkbox", True)
        finding_dpg.toggle_baseline()
    spectrum.request_baseline_update()
    pump(rc)
    dpg.set_value("show_smoothed_data_checkbox", True)
    finding_dpg.show_smoothed_data()
    dpg.set_value("show_derivative2nd_checkbox", True)
    set_smoothing_window(scenario["smoothing"])
    finding_dpg.filter_data()

    auto = {}
    if scenario["auto_tools"]:
        # The numbers behind the "auto" buttons. auto_window_callback itself is not
        # called: it applies log10 twice before setting the slider (and fails when
        # the optimum is 1), see docs/WEB_PORT_ROADMAP.md, hand-off notes.
        auto["optimal_smoothing_window"] = spectrum.get_smoothing_window()
        finding_dpg.estimate_optimal_width_callback()
        auto["peak_detection_width"] = dpg.get_value("peak_detection_width")
        auto["peak_detection_distance"] = dpg.get_value("peak_detection_distance")

    window = get_smoothing_window()
    snapshot["preprocess"] = {
        "smoothing_window": window,
        "auto_tools": auto,
        "original": array_summary(spectrum.original_data[:, 1]),
        "working_x": array_summary(spectrum.working_data[:, 0]),
        "working_y": array_summary(spectrum.working_data[:, 1]),
        "baseline": array_summary(spectrum.baseline[:, 1]),
        "corrected": array_summary(spectrum.baseline_corrected[:, 1]),
        "smoothed": array_summary(spectrum.get_filtered_data(window)),
        "smoothed_corrected": array_summary(
            spectrum.get_filtered_data(window, baseline=True)
        ),
        "derivative2nd": array_summary(spectrum.get_2nd_derivative(window)),
        "sampling_rate": spectrum.guess_sampling_rate(),
    }

    # ---- peak detection
    detection = scenario["detection"]
    dpg.set_value("peak_detection_threshold", detection["threshold"])
    dpg.set_value("threshold_x100", detection["x100"])
    dpg.set_value("peak_detection_width", detection["width"])
    dpg.set_value("peak_detection_distance", detection["distance"])
    dpg.set_value("use_2nd_derivative_checkbox", detection["use_2nd_derivative"])
    finding.peaks_finder_callback(None, None, rc)

    for user_peak in scenario["user_peaks"]:
        before = set(spectrum.peaks)
        finding.add_peak()
        (peak,) = set(spectrum.peaks) - before
        # Drag the line to its place, then edit the width in the table
        finding.drag_peak_last_call = 0.0
        dpg.set_value(f"drag_line_{peak}", user_peak["x0"])
        finding.drag_peak_callback(f"drag_line_{peak}", None, (spectrum, peak))
        finding.update_peak_width_callback(None, user_peak["width"], (rc, peak))
    snapshot["peaks_found"] = peaks_snapshot(spectrum)

    # ---- fit
    fit = scenario["fit"]
    dpg.set_value("fitting_iterations", fit["iterations"])
    dpg.set_value("theta_threshold_selector", fit["theta_threshold"])
    dpg.set_value("fitting_r2", fit["r2"])
    dpg.set_value("fitting_r2_flat", fit["r2_flat"])
    dpg.set_value("use_filtered", fit["use_filtered"])
    dpg.set_value("use_gaussian", fit["use_gaussian"])
    dpg.set_value("use_reduced", fit["use_reduced"])
    dpg.set_value("accept_only_improving", fit["accept_only_improving"])
    dpg.set_value("use_lorentzian_checkbox", fit["lorentzian"])
    dpg_callbacks.toggle_lorentzian_peak_model(None, fit["lorentzian"])
    dpg_callbacks.run_fitting_callback(None, None, rc)

    x = spectrum.baseline_corrected[:, 0]
    summary = plain(spectrum.fit_summary)
    if summary is not None:
        summary.pop("time_taken")
    correlation = spectrum.laplace_integral_corr
    snapshot["fit"] = {
        "summary": summary,
        "working_peak_list": plain(rc.working_peak_list),
        "peaks": peaks_snapshot(spectrum),
        "mbg": array_summary(spectrum.calculate_mbg(x)),
        "residual": array_summary(
            spectrum.baseline_corrected[:, 1] - spectrum.calculate_mbg(x)
        ),
        "laplace_integral_corr": (
            None
            if correlation is None
            else {
                "peaks": plain(correlation["peaks"]),
                "matrix": plain(correlation["matrix"]),
            }
        ),
        "stop_status": {
            block: text(f"stop_{block}_status") for block in ("iter", "theta", "r2", "flat")
        },
    }

    # ---- error analysis (bootstrap + random restarts), reduced and serial
    analysis = scenario["error_analysis"]
    if analysis is not None:
        from msmbg_core.fitting import error_analysis

        error_analysis.BOOTSTRAP_SAMPLES = analysis["bootstrap"]
        error_analysis.RESTART_SAMPLES = analysis["restarts"]
        fitting_quality.ProcessPoolExecutor = _SerialExecutor
        # Tasks are created one batch at a time, and each batch draws a noise
        # preview from the random stream: fix the batch size, whatever the machine
        fitting_quality.default_workers = lambda: 16
        dpg_callbacks.run_advanced_statistical_analysis_callback()
        snapshot["error_analysis"] = {
            "peaks": peaks_snapshot(spectrum),
            "status": text("error_analysis_status"),
        }

    # ---- matching
    match = scenario["matching"]
    if match is not None:
        dpg.set_value("nb_peak_series", match["nb_series"])
        matching_dpg.peak_series_callback("nb_peak_series", None, rc)
        dpg.set_value("block_width", match["block_width"])
        dpg.set_value("refinement_width", match["refinement_width"])
        dpg.set_value("hide_bad_peaks", match["hide_bad_peaks"])
        for k, series in enumerate(match["series"]):
            dpg.set_value(f"molecular_weight_{k}", series["mw"])
            dpg.set_value(f"charges_{k}", series["charges"])
            dpg.set_value(f"nb_peak_show_{k}", series["nb_peaks"])
            matching.draw_mz_lines(None, None, k)
        for k in match["compare"]:
            dpg.set_value(f"compare_checkbox_{k}", True)
        matching.redraw_blocks()
        snapshot["matching"] = matching_snapshot(spectrum, rc)
        for k in match["refine"]:
            matching.refine_matching(None, None, k)
        snapshot["matching_refined"] = matching_snapshot(spectrum, rc)

    return snapshot


def matching_snapshot(spectrum, rc) -> dict:
    per_series = {}
    for k in sorted(rc.mz_lines):
        per_series[str(k)] = {
            "molecular_weight": dpg.get_value(f"molecular_weight_{k}"),
            "mz_lines": plain(rc.mz_lines[k]),
            "texts": {
                name: text(f"{name}_{k}")
                for name in (
                    "series_quality_score",
                    "series_quality_rmsd",
                    "series_quality_modes",
                    "series_quality_width",
                    "MW_diff",
                    "Integral_ratio",
                )
            },
        }
    return {
        "matching_data": plain(spectrum.matching_data),
        "series": per_series,
        "matched_with": {
            str(peak): plain(params.matched_with)
            for peak, params in spectrum.peaks.items()
            if params.matched_with
        },
    }


if __name__ == "__main__":
    import json

    from scenarios import SCENARIOS

    name, out = sys.argv[1], sys.argv[2]
    result = run_scenario(SCENARIOS[name])
    Path(out).write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
