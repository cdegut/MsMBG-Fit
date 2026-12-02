"""
Replays the golden scenarios through the browser facade (msmbg_web), as the web
application drives it. Used by the tests in ordinary Python and inside Pyodide
(web/tests), so it imports neither pytest nor anything of the desktop application.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from core_driver import TEXT_NAMES, widget_float
from msmbg_core.session_file import from_json
from msmbg_web import Engine, pool

REPO = Path(__file__).resolve().parent.parent
STAGES = ("peaks_found", "fit", "error_analysis", "matching", "matching_refined")


def peaks_snapshot(engine: Engine) -> dict:
    out = {}
    for entry in from_json(engine.peaks()):
        out[str(entry.pop("id"))] = entry
    return out


def matching_snapshot(engine: Engine) -> dict:
    state, match = engine.state(), engine.matching()
    series = state["settings"]["matching"]["series"]
    return {
        "matching_data": [
            [series[k]["molecular_weight"], series[k]["charges"], series[k]["nb_peaks"]]
            if str(k) in match["mz_lines"]
            else []
            for k in range(len(series))
        ],
        "series": {
            k: {
                "molecular_weight": series[int(k)]["molecular_weight"],
                "mz_lines": lines,
                "texts": {name: match["texts"].get(k, {}).get(name, "") for name in TEXT_NAMES},
            }
            for k, lines in match["mz_lines"].items()
        },
        "matched_with": {
            str(p["id"]): p["matched_with"] for p in engine.peaks() if p["matched_with"]
        },
    }


def run_refits(engine: Engine, phase: str, samples: int, batch_size: int = 32):
    """What the worker pool does, in one process: tasks and results cross as bytes."""
    refits = engine.analysis_begin(phase, samples)["refits"]
    for start in range(0, refits, batch_size):
        for task in engine.analysis_tasks(start, min(start + batch_size, refits)):
            progress = engine.analysis_result(pool.run(task))
    engine.analysis_end()
    return progress


def run_scenario(scenario: dict) -> dict:
    engine = Engine()
    snapshot = {}
    np.random.seed(scenario["seed"])
    name = scenario["file"]
    assert engine.load_table((REPO / name).read_bytes(), name)["changed"]

    # The desktop application, whose results the golden files hold, first clips to
    # the whole m/z of its sliders and stores its smoothing in single precision
    x = engine.curves(["x"])["x"]
    engine.set_finding({"clip_left": int(x.min()), "clip_right": int(x.max())})
    if scenario["clip"] is not None:
        engine.set_finding(dict(zip(("clip_left", "clip_right"), scenario["clip"])))
    detection = scenario["detection"]
    engine.set_finding(
        {
            "baseline_window": scenario["baseline"]["window"],
            "baseline_correction": scenario["baseline"]["on"],
            "smoothing_window": 10 ** widget_float(np.log10(scenario["smoothing"])),
            "detection_threshold": detection["threshold"],
            "detection_threshold_x100": detection["x100"],
            "detection_width": detection["width"],
            "detection_distance": detection["distance"],
            "use_2nd_derivative": detection["use_2nd_derivative"],
        }
    )
    assert "peaks" in engine.detect_peaks()["changed"]
    for user_peak in scenario["user_peaks"]:
        peak = engine.add_user_peak(0.0)["peak"]
        engine.move_peak(peak, user_peak["x0"])
        engine.set_peak_width(peak, user_peak["width"])
    snapshot["peaks_found"] = peaks_snapshot(engine)

    fit = scenario["fit"]
    engine.set_fit(
        {
            "max_iterations": fit["iterations"],
            "theta_threshold": widget_float(fit["theta_threshold"]),
            "r2_threshold": widget_float(fit["r2"]),
            "r2_flat_percent": widget_float(fit["r2_flat"]),
            **{
                key: fit[key]
                for key in ("use_filtered", "use_gaussian", "use_reduced", "accept_only_improving", "lorentzian")
            },
        }
    )
    engine.fit_start()
    steps = 0
    while True:
        step = engine.fit_step(budget_ms=20)
        steps += 1
        if step["done"]:
            break
        assert engine.fit_live()["model"].size > 0
    assert steps > 1 and step["succeeded"]
    state = from_json(engine.state())
    summary = state["fit_summary"]
    summary.pop("time_taken")
    curves = engine.curves(["corrected", "model", "residual"])
    assert np.array_equal(curves["corrected"] - curves["model"], curves["residual"])
    snapshot["fit"] = {"summary": summary, "peaks": peaks_snapshot(engine)}

    analysis = scenario["error_analysis"]
    if analysis is not None:
        pool.set_context(engine.analysis_prepare())
        run_refits(engine, "bootstrap", analysis["bootstrap"])
        run_refits(engine, "restarts", analysis["restarts"])
        engine.analysis_store()
        snapshot["error_analysis"] = {"peaks": peaks_snapshot(engine)}

    match = scenario["matching"]
    if match is not None:
        engine.set_matching({"nb_series": match["nb_series"]})
        engine.set_matching(
            {key: match[key] for key in ("block_width", "refinement_width", "hide_bad_peaks")}
        )
        for k, series in enumerate(match["series"]):
            engine.set_series(
                k,
                {
                    "molecular_weight": series["mw"],
                    "charges": series["charges"],
                    "nb_peaks": series["nb_peaks"],
                },
            )
        for k in match["compare"]:
            engine.set_series(k, {"compare": True})
        snapshot["matching"] = matching_snapshot(engine)
        for k in match["refine"]:
            engine.refine_series(k)
        snapshot["matching_refined"] = matching_snapshot(engine)

    snapshot["engine"] = engine
    return snapshot


def expected_stage(golden: dict, stage: str):
    """The part of a golden stage that the facade driver reproduces."""
    expected = golden[stage]
    if stage == "fit":
        return {key: expected[key] for key in ("summary", "peaks")}
    if stage == "error_analysis":
        return {"peaks": expected["peaks"]}
    return expected
