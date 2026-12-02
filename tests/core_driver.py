"""
Replays the golden scenarios on msmbg_core alone: no DearPyGUI, no global state.

It follows tests/harness.py step by step and must produce the same snapshots. Only
the stages already extracted from the desktop application are covered; STAGES grows
with each sub-phase of Phase 1 (docs/WEB_PORT_ROADMAP.md).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from msmbg_core import finding, matching
from msmbg_core.fitting.error_analysis import ErrorAnalysisPlan, run_task
from msmbg_core.fitting.mbg_fit import FitRun
from msmbg_core.fitting.quality import laplace_covariance_analysis
from msmbg_core.session import Session
from snapshots import array_summary, peaks_snapshot, plain

REPO = Path(__file__).resolve().parent.parent


def widget_float(value: float) -> float:
    """DearPyGUI float inputs hold single precision: 0.991 is read back as 0.99099999666."""
    return float(np.float32(value))

STAGES = ["preprocess", "peaks_found", "fit", "error_analysis", "matching", "matching_refined"]


def run_scenario(scenario: dict) -> dict:
    session = Session()
    spectrum, settings = session.spectrum, session.finding
    snapshot: dict = {}
    np.random.seed(scenario["seed"])

    # ---- load. The desktop application then clips to its integer sliders, set to
    # the range of the data: the first and last points are dropped.
    spectrum.initialise_dataframe(pd.read_csv(REPO / scenario["file"]))
    settings.smoothing_window = 10 ** widget_float(np.log10(spectrum.smoothing_window))
    settings.clip_left = int(min(spectrum.working_data[:, 0]))
    settings.clip_right = int(max(spectrum.working_data[:, 0]))
    finding.clip(spectrum, settings)
    finding.correct_baseline(spectrum, settings)

    # ---- pre-processing
    if scenario["clip"] is not None:
        settings.clip_left, settings.clip_right = scenario["clip"]
        finding.clip(spectrum, settings)
    settings.baseline_window = scenario["baseline"]["window"]
    settings.baseline_correction = scenario["baseline"]["on"]
    finding.correct_baseline(spectrum, settings)
    finding.smoothed(spectrum, settings)
    # The desktop slider holds log10 of the window, in single precision
    settings.smoothing_window = 10 ** widget_float(np.log10(scenario["smoothing"]))
    finding.smoothed(spectrum, settings)
    finding.second_derivative(spectrum, settings)

    auto = {}
    if scenario["auto_tools"]:
        auto["optimal_smoothing_window"] = finding.optimal_smoothing_window(spectrum)
        width, _ = finding.estimate_detection_width(spectrum)
        auto["peak_detection_width"] = width
        auto["peak_detection_distance"] = width

    snapshot["preprocess"] = {
        "smoothing_window": settings.smoothing_window,
        "auto_tools": auto,
        "original": array_summary(spectrum.original_data[:, 1]),
        "working_x": array_summary(spectrum.working_data[:, 0]),
        "working_y": array_summary(spectrum.working_data[:, 1]),
        "baseline": array_summary(spectrum.baseline[:, 1]),
        "corrected": array_summary(spectrum.baseline_corrected[:, 1]),
        "smoothed": array_summary(finding.smoothed(spectrum, settings)),
        "smoothed_corrected": array_summary(
            finding.smoothed(spectrum, settings, baseline=True)
        ),
        "derivative2nd": array_summary(finding.second_derivative(spectrum, settings)),
        "sampling_rate": spectrum.guess_sampling_rate(),
    }

    # ---- peak detection
    detection = scenario["detection"]
    settings.detection_threshold = detection["threshold"]
    settings.detection_threshold_x100 = detection["x100"]
    settings.detection_width = detection["width"]
    settings.detection_distance = detection["distance"]
    settings.use_2nd_derivative = detection["use_2nd_derivative"]
    finding.detect_peaks(spectrum, settings)

    for user_peak in scenario["user_peaks"]:
        # As in the headless desktop run: created at 0, then dragged into place
        peak = finding.add_user_peak(spectrum, settings, 0.0)
        finding.move_peak(spectrum, settings, peak, user_peak["x0"])
        finding.set_peak_width(spectrum, peak, user_peak["width"])
    snapshot["peaks_found"] = peaks_snapshot(spectrum)

    # ---- fit, then the Laplace analysis the desktop application runs after it
    fit = scenario["fit"]
    session.fit.max_iterations = fit["iterations"]
    session.fit.theta_threshold = widget_float(fit["theta_threshold"])
    session.fit.r2_threshold = widget_float(fit["r2"])
    session.fit.r2_flat_percent = widget_float(fit["r2_flat"])
    session.fit.use_filtered = fit["use_filtered"]
    session.fit.use_gaussian = fit["use_gaussian"]
    session.fit.use_reduced = fit["use_reduced"]
    session.fit.accept_only_improving = fit["accept_only_improving"]
    session.fit.lorentzian = fit["lorentzian"]
    run = FitRun(session)
    for _ in run:
        pass
    if run.summary is not None:
        laplace_covariance_analysis(spectrum)

    x = spectrum.baseline_corrected[:, 0]
    summary = plain(spectrum.fit_summary)
    if summary is not None:
        summary.pop("time_taken")
    correlation = spectrum.laplace_integral_corr
    snapshot["fit"] = {
        "summary": summary,
        "working_peak_list": plain(session.working_peak_list),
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
    }

    # ---- error analysis, refits run one after the other as in the desktop tests
    analysis_settings = scenario["error_analysis"]
    if analysis_settings is not None:
        plan = ErrorAnalysisPlan.prepare(session)
        bootstrap = run_refits(plan.bootstrap(analysis_settings["bootstrap"]))
        restarts = run_refits(plan.restarts(analysis_settings["restarts"]))
        plan.store(bootstrap, restarts)
        snapshot["error_analysis"] = {"peaks": peaks_snapshot(spectrum)}

    # ---- matching. The desktop application recomputes the matching each time the
    # lines of a series change; texts that a computation does not set keep their value
    match = scenario["matching"]
    if match is not None:
        texts: dict = {}

        def compute():
            texts.update(matching.compute_matching(session).texts)

        settings = session.matching
        settings.nb_series = match["nb_series"]
        compute()
        settings.block_width = match["block_width"]
        settings.refinement_width = match["refinement_width"]
        settings.hide_bad_peaks = match["hide_bad_peaks"]
        for k, series in enumerate(match["series"]):
            settings.series[k].molecular_weight = series["mw"]
            settings.series[k].charges = series["charges"]
            settings.series[k].nb_peaks = series["nb_peaks"]
            matching.update_series_lines(session, k)
            compute()
        for k in match["compare"]:
            settings.series[k].compare = True
        compute()
        snapshot["matching"] = matching_snapshot(session, texts)
        for k in match["refine"]:
            matching.refine_series(session, k)
            compute()
        snapshot["matching_refined"] = matching_snapshot(session, texts)

    return snapshot


TEXT_NAMES = (
    "series_quality_score",
    "series_quality_rmsd",
    "series_quality_modes",
    "series_quality_width",
    "MW_diff",
    "Integral_ratio",
)


def matching_snapshot(session: Session, texts: dict) -> dict:
    spectrum = session.spectrum
    return {
        "matching_data": plain(spectrum.matching_data),
        "series": {
            str(k): {
                "molecular_weight": session.matching.series[k].molecular_weight,
                "mz_lines": plain(session.mz_lines[k]),
                "texts": {name: texts.get((name, k), "") for name in TEXT_NAMES},
            }
            for k in sorted(session.mz_lines)
        },
        "matched_with": {
            str(peak): plain(params.matched_with)
            for peak, params in spectrum.peaks.items()
            if params.matched_with
        },
    }


def run_refits(analysis, batch_size: int = 32) -> dict:
    """Run a RefitAnalysis in this process, in batches as the desktop pool does."""
    for start in range(0, analysis.n_refits, batch_size):
        analysis.preview_noise()  # the desktop draws one per batch
        tasks = analysis.make_tasks(start, min(start + batch_size, analysis.n_refits))
        for task in tasks:
            analysis.add_result(run_task(task, analysis.context))
    return analysis.collect()
