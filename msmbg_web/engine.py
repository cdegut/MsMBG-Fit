"""The session facade: see the package documentation."""

from __future__ import annotations

import dataclasses
import io
import pickle
import time
from typing import Any, Dict, Iterator, List, Optional

import numpy as np

from msmbg_core import finding, matching, report
from msmbg_core.data_structures import HIGH_ERROR_THRESHOLD
from msmbg_core.fitting.quality import CONVERGENCE_WINDOW, R2_FLAT_WINDOW
from msmbg_core.fitting.error_analysis import (
    BOOTSTRAP_SAMPLES,
    RESTART_SAMPLES,
    ErrorAnalysisPlan,
    RefitAnalysis,
    RefitContext,
)
from msmbg_core.fitting.mbg_fit import FitProgress, FitRun, stop_reason_text, update_peak_integrals
from msmbg_core.fitting.quality import laplace_covariance_analysis
from msmbg_core.session import Session
from msmbg_core.session_file import SessionFileError, read_session, session_bytes, to_json

# Resources a user interface can fetch. Every call that changes the session
# returns the names of those that changed.
DATA = "data"  # clipped data, baseline, smoothed curves, 2nd derivative
PEAKS = "peaks"
FIT = "fit"  # fit summary, model and residual curves
MATCHING = "matching"
SETTINGS = "settings"
ALL = [DATA, PEAKS, FIT, MATCHING, SETTINGS]

CURVES = (
    "original_x",
    "original_y",
    "x",
    "y",
    "baseline",
    "corrected",
    "smoothed",
    "smoothed_corrected",
    "derivative2nd",
    "model",
    "residual",
)

ANALYSIS_PHASES = ("bootstrap", "restarts")


class EngineError(ValueError):
    """A request that cannot be done, with a message for the user."""


def _update(target: Any, changes: Dict[str, Any], what: str) -> List[str]:
    """Set fields of a settings dataclass, refusing unknown names. Returns the changed ones."""
    names = {f.name for f in dataclasses.fields(target)}
    changed = []
    for name, value in changes.items():
        if name not in names or name == "series":
            raise EngineError(f"unknown {what} setting: {name}")
        if getattr(target, name) != value:
            setattr(target, name, value)
            changed.append(name)
    return changed


class Engine:
    def __init__(self):
        self.session = Session()
        self.revision = 0
        self.file_name = ""
        self._fit: Optional[FitRun] = None
        self._fit_steps: Optional[Iterator[FitProgress]] = None
        self._fit_progress: Optional[FitProgress] = None
        self._matching_texts: Dict[tuple, str] = {}
        self._matching: Optional[matching.MatchingResult] = None
        self._plan: Optional[ErrorAnalysisPlan] = None
        self._analysis: Optional[RefitAnalysis] = None
        self._analysis_results: Dict[str, Optional[dict]] = {}

    # ------------------------------------------------------------ helpers

    @property
    def spectrum(self):
        return self.session.spectrum

    def _changed(self, *resources: str) -> dict:
        self.revision += 1
        return {"revision": self.revision, "changed": list(dict.fromkeys(resources))}

    def _require_data(self):
        if len(self.spectrum.original_data) <= 2:
            raise EngineError("No data loaded")

    def _require_idle(self):
        if self._fit is not None:
            raise EngineError("A fit is running")
        if self._plan is not None:
            raise EngineError("An error analysis is running")

    def _peak(self, peak) -> int:
        peak = int(peak)
        if peak not in self.spectrum.peaks:
            raise EngineError(f"Peak {peak} does not exist")
        return peak

    def _refresh_matching(self):
        result = matching.compute_matching(self.session)
        self._matching = result
        if result is not None:
            self._matching_texts.update(result.texts)

    def _reset_views(self):
        self._fit = self._fit_steps = self._fit_progress = None
        self._plan = self._analysis = None
        self._analysis_results = {}
        self._matching_texts = {}
        self._matching = None

    def seed(self, value: int) -> None:
        """Seed the random numbers (noise of the fit and of the refits): for tests."""
        np.random.seed(int(value))

    # ------------------------------------------------------------ files

    def excel_sheets(self, data: bytes) -> List[str]:
        """Sheet names of an Excel file."""
        import pandas as pd

        try:
            return [str(name) for name in pd.ExcelFile(io.BytesIO(data)).sheet_names]
        except ImportError as error:
            raise EngineError("Excel files cannot be read in this build") from error
        except Exception as error:
            raise EngineError(f"This Excel file cannot be read: {error}") from error

    def load_table(self, data: bytes, file_name: str, sheet: Optional[str] = None) -> dict:
        """Start a new session from a CSV or Excel file of two columns: m/z and intensity."""
        import pandas as pd

        self._require_idle()
        extension = file_name.lower().rsplit(".", 1)[-1]
        try:
            if extension in ("xlsx", "xls"):
                table = pd.read_excel(io.BytesIO(data), **({} if sheet is None else {"sheet_name": sheet}))
            else:
                table = pd.read_csv(io.BytesIO(data))
        except ImportError as error:
            raise EngineError("Excel files cannot be read in this build") from error
        except Exception as error:
            raise EngineError(f"This file cannot be read as a table: {error}") from error

        table = table.dropna(axis=1, how="all").dropna()
        if table.shape[1] != 2:
            raise EngineError(
                f"Expected two columns (m/z and intensity), found {table.shape[1]}"
            )
        if not all(pd.api.types.is_numeric_dtype(kind) for kind in table.dtypes):
            raise EngineError("Both columns must hold numbers only (one header line is allowed)")
        if len(table) <= 2:
            raise EngineError("The file holds no data")

        self.session = Session()
        self._reset_views()
        # As the window title of the desktop application: the file and its sheet
        self.file_name = file_name + (f" [{sheet}]" if sheet else "")
        self.spectrum.initialise_dataframe(table.astype(float))
        # As the desktop application: the smoothing starts from the spectrum default
        self.session.finding.smoothing_window = float(self.spectrum.smoothing_window)
        return self._changed(*ALL)

    def load_session(self, data: bytes, file_name: str = "") -> dict:
        """Open a saved session (`.msmbg`, or `.pkl` of an earlier version)."""
        self._require_idle()
        try:
            loaded = read_session(io.BytesIO(data))
        except SessionFileError as error:
            raise EngineError(f"Could not open the session: {error}") from error
        if len(loaded.spectrum.original_data) == 0:
            raise EngineError("This file contains no spectrum data (empty session saved?)")
        self.session = loaded
        self._reset_views()
        self.file_name = file_name
        if loaded.spectrum.fit_summary is not None or any(
            p.fitted for p in loaded.spectrum.peaks.values()
        ):
            laplace_covariance_analysis(loaded.spectrum)
        self._refresh_matching()
        return self._changed(*ALL)

    def save_session(self) -> bytes:
        """The session as the bytes of a `.msmbg` file."""
        return session_bytes(self.session)

    # ------------------------------------------------------------ state

    def state(self) -> dict:
        """Everything but curves, peaks and matching: small, fetched after each change."""
        spectrum = self.spectrum
        original = spectrum.original_data
        has_data = len(original) > 2
        summary = spectrum.fit_summary
        return to_json(
            {
                "revision": self.revision,
                "file_name": self.file_name,
                "has_data": has_data,
                "points": len(spectrum.working_data),
                "original_points": len(original),
                "range": [float(np.min(original[:, 0])), float(np.max(original[:, 0]))]
                if has_data
                else None,
                "settings": {
                    "finding": self.session.finding,
                    "fit": self.session.fit,
                    "matching": self.session.matching,
                },
                "peak_model": spectrum.peak_model,
                "fit_summary": summary,
                "fit_stop_text": stop_reason_text(summary) if summary is not None else "",
                "fit_running": self._fit is not None,
                "analysis_running": self._plan is not None,
                "analysis_defaults": {"bootstrap": BOOTSTRAP_SAMPLES, "restarts": RESTART_SAMPLES},
            }
        )

    def curves(self, names: List[str]) -> Dict[str, np.ndarray]:
        """Curves as float64 arrays. All but original_* and model_x are on `x`."""
        spectrum, settings = self.spectrum, self.session.finding
        out: Dict[str, np.ndarray] = {}
        for name in names:
            if name not in CURVES:
                raise EngineError(f"unknown curve: {name}")
            if name == "original_x":
                values = spectrum.original_data[:, 0]
            elif name == "original_y":
                values = spectrum.original_data[:, 1]
            elif name == "x":
                values = spectrum.working_data[:, 0]
            elif name == "y":
                values = spectrum.working_data[:, 1]
            elif name == "baseline":
                values = spectrum.baseline[:, 1]
            elif name == "corrected":
                values = spectrum.baseline_corrected[:, 1]
            elif len(spectrum.working_data) <= 2:
                values = []
            elif name == "smoothed":
                values = finding.smoothed(spectrum, settings)
            elif name == "smoothed_corrected":
                values = finding.smoothed(spectrum, settings, baseline=True)
            elif name == "derivative2nd":
                values = finding.second_derivative(spectrum, settings) or []
            else:
                model = spectrum.calculate_mbg(spectrum.baseline_corrected[:, 0])
                values = model if name == "model" else spectrum.baseline_corrected[:, 1] - model
            out[name] = np.ascontiguousarray(values, dtype=np.float64)
        return out

    def peaks(self) -> List[dict]:
        """The peaks, each with its id and whether it counts as bad."""
        out = []
        for peak, params in self.spectrum.peaks.items():
            entry = to_json(params)
            entry["id"] = int(peak)
            entry["is_bad"] = params.is_bad
            out.append(entry)
        return out

    def fit_view(self) -> dict:
        """What the Fitting tab shows beyond the peaks: table rows, residual size, status."""
        spectrum = self.spectrum
        return to_json(
            {
                "rows": report.peak_rows(spectrum),
                "residual": report.residual_metrics(spectrum),
                "analysis_status": report.error_analysis_status(spectrum),
                "high_error_threshold": HIGH_ERROR_THRESHOLD,
                "convergence_window": CONVERGENCE_WINDOW,
                "r2_flat_window": R2_FLAT_WINDOW,
            }
        )

    def peak_shapes(self, sigmas: float = 4.0, points: int = 200) -> Dict[str, np.ndarray]:
        """Curves of the fitted peaks: `ids`, and `x` and `y` holding `points` values per peak."""
        ids, x, y = report.peak_shapes(self.spectrum, float(sigmas), int(points))
        return {
            "ids": np.array(ids, dtype=np.float64),
            "x": np.ascontiguousarray(x.ravel(), dtype=np.float64),
            "y": np.ascontiguousarray(y.ravel(), dtype=np.float64),
        }

    # ------------------------------------------------------------ peak finding

    def set_finding(self, changes: Dict[str, Any]) -> dict:
        """Change Peak Finding settings; the data are clipped and corrected again as needed."""
        self._require_idle()
        settings = self.session.finding
        changed = _update(settings, changes, "peak finding")
        if not changed or len(self.spectrum.original_data) <= 2:
            return self._changed(SETTINGS)
        resources = [SETTINGS]
        if {"clip_left", "clip_right"} & set(changed):
            finding.clip(self.spectrum, settings)
        if {"clip_left", "clip_right", "baseline_correction", "baseline_window"} & set(changed):
            finding.correct_baseline(self.spectrum, settings)
            resources += [DATA, FIT]
        elif "smoothing_window" in changed:
            self.spectrum.smoothing_window = settings.smoothing_window
            resources.append(DATA)
        return self._changed(*resources)

    def optimal_smoothing_window(self) -> float:
        self._require_data()
        return float(finding.optimal_smoothing_window(self.spectrum))

    def estimate_detection_width(self) -> Optional[dict]:
        """
        A detection width (and distance) from the width of the 2nd derivative
        spikes: `width`, and the number of `spikes` it comes from. None when the
        data give no estimate.
        """
        self._require_data()
        estimate = finding.estimate_detection_width(self.spectrum)
        if estimate is None:
            return None
        return {"width": int(estimate[0]), "spikes": int(estimate[1])}

    def detect_peaks(self) -> dict:
        self._require_data()
        self._require_idle()
        finding.detect_peaks(self.spectrum, self.session.finding)
        self._refresh_matching()
        return self._changed(PEAKS, FIT, MATCHING)

    def clear_detected_peaks(self) -> dict:
        self._require_idle()
        finding.clear_detected_peaks(self.spectrum)
        self._refresh_matching()
        return self._changed(PEAKS, FIT, MATCHING)

    def add_user_peak(self, position: float) -> dict:
        self._require_data()
        self._require_idle()
        peak = finding.add_user_peak(self.spectrum, self.session.finding, float(position))
        return {**self._changed(PEAKS), "peak": int(peak)}

    def move_peak(self, peak: int, x0: float) -> dict:
        self._require_idle()
        finding.move_peak(self.spectrum, self.session.finding, self._peak(peak), float(x0))
        return self._changed(PEAKS)

    def set_peak_width(self, peak: int, width: float) -> dict:
        self._require_idle()
        finding.set_peak_width(self.spectrum, self._peak(peak), width)
        return self._changed(PEAKS)

    def delete_peak(self, peak: int) -> dict:
        self._require_idle()
        finding.delete_peak(self.spectrum, self._peak(peak))
        self._refresh_matching()
        return self._changed(PEAKS, FIT, MATCHING)

    def toggle_peak_use(self, peak: int) -> dict:
        self._require_idle()
        finding.toggle_peak_use(self.spectrum, self._peak(peak))
        return self._changed(PEAKS)

    def set_peak_bad(self, peak: int, bad: Optional[bool]) -> dict:
        """Mark a peak bad or good; None returns it to the automatic rule."""
        self.spectrum.peaks[self._peak(peak)].marked_bad = None if bad is None else bool(bad)
        self._refresh_matching()
        return self._changed(PEAKS, MATCHING)

    # ------------------------------------------------------------ fit

    def set_fit(self, changes: Dict[str, Any]) -> dict:
        _update(self.session.fit, changes, "fit")
        return self._changed(SETTINGS)

    def fit_start(self) -> dict:
        """Start a fit. It advances with fit_step and ends by itself or after fit_stop."""
        self._require_data()
        self._require_idle()
        self._fit = FitRun(self.session)
        self._fit_steps = iter(self._fit)
        self._fit_progress = None
        return self._changed(FIT)

    def fit_step(self, budget_ms: float = 100.0) -> dict:
        """
        Run fit iterations for about `budget_ms`. Returns the progress and, when the
        fit has ended, `done` with the resources that changed.
        """
        if self._fit is None:
            raise EngineError("No fit is running")
        deadline = time.perf_counter() + budget_ms / 1000.0
        done = False
        while True:
            try:
                self._fit_progress = next(self._fit_steps)
            except StopIteration:
                done = True
                break
            if time.perf_counter() >= deadline:
                break

        progress = self._fit_progress
        out: dict = {
            "done": done,
            "progress": None if progress is None else to_json(progress),
            "max_iterations": self._fit.settings.max_iterations,
        }
        if done:
            run, self._fit, self._fit_steps = self._fit, None, None
            if run.summary is not None:
                laplace_covariance_analysis(self.spectrum)
            self._refresh_matching()
            out.update(self._changed(PEAKS, FIT, MATCHING))
            out["succeeded"] = bool(run.succeeded)
            out["text"] = run.final_text
        return out

    def fit_stop(self) -> None:
        """Ask the running fit to stop: the next fit_step ends it."""
        if self._fit is not None:
            self._fit.stop_requested = True

    def fit_live(self) -> Dict[str, np.ndarray]:
        """
        The running fit, for display: its model and its residual on the fitted data
        (`x` and `data_x` are both the m/z of these data).
        """
        if self._fit is None:
            raise EngineError("No fit is running")
        run = self._fit
        if run.data_x is None:  # the fit could not start
            empty = np.zeros(0)
            return {"x": empty, "model": empty, "data_x": empty, "residual": empty}
        model = run.model_on_data()
        data_x = np.ascontiguousarray(run.data_x, dtype=np.float64)
        return {
            "x": data_x,
            "model": np.ascontiguousarray(model, dtype=np.float64),
            "data_x": data_x,
            "residual": np.ascontiguousarray(run.data_y - model, dtype=np.float64),
        }

    def update_peak_integrals(self) -> dict:
        update_peak_integrals(self.spectrum)
        return self._changed(PEAKS)

    # ------------------------------------------------------------ error analysis
    #
    #   context = analysis_prepare()              -> send to every pool worker
    #   for phase in ("bootstrap", "restarts"):
    #       info = analysis_begin(phase, samples)
    #       for each batch: tasks = analysis_tasks(start, end)   -> pool
    #                       analysis_result(result) for each, in task order
    #       analysis_end()
    #   analysis_store()        (or analysis_cancel() at any time)

    def analysis_prepare(self) -> bytes:
        """Start an error analysis of the current fit. Returns the context of its refits."""
        self._require_data()
        self._require_idle()
        plan = ErrorAnalysisPlan.prepare(self.session)
        if plan is None:
            raise EngineError("No fitted peaks: run the fit first")
        self._plan = plan
        self._analysis_results = {}
        # The two phases share one context: the fitted spectrum
        context = RefitContext(spectrum=plan.spectrum, data_x=plan.data_x)
        return pickle.dumps(context, protocol=pickle.HIGHEST_PROTOCOL)

    def analysis_begin(self, phase: str, samples: Optional[int] = None) -> dict:
        if self._plan is None:
            raise EngineError("No error analysis is running")
        if phase not in ANALYSIS_PHASES:
            raise EngineError(f"unknown analysis phase: {phase}")
        self._analysis_phase = phase
        self._analysis = getattr(self._plan, phase)(samples)
        return {"phase": phase, "label": self._analysis.label, "refits": self._analysis.n_refits}

    def analysis_tasks(self, start: int, end: int) -> List[bytes]:
        """The refits `start` to `end` of the current phase, to run in any order."""
        analysis = self._require_analysis()
        analysis.preview_noise()  # one draw per batch, as the desktop application
        return [
            pickle.dumps(task, protocol=pickle.HIGHEST_PROTOCOL)
            for task in analysis.make_tasks(start, end)
        ]

    def analysis_result(self, result: bytes) -> dict:
        """Record a finished refit. Call in the order of the tasks of a batch."""
        analysis = self._require_analysis()
        analysis.add_result(pickle.loads(result))
        return {
            "count": analysis.count,
            "successful": analysis.successful,
            "rejected": analysis.rejected,
            "refits": analysis.n_refits,
            "text": analysis.progress_text(),
        }

    def analysis_end(self) -> None:
        analysis = self._require_analysis()
        self._analysis_results[self._analysis_phase] = analysis.collect()
        self._analysis = None

    def analysis_store(self) -> dict:
        """Store the errors of the finished phases in the peaks."""
        if self._plan is None or "bootstrap" not in self._analysis_results:
            raise EngineError("The error analysis is not finished")
        self._plan.store(
            self._analysis_results["bootstrap"], self._analysis_results.get("restarts")
        )
        self._plan = self._analysis = None
        self._refresh_matching()
        return self._changed(PEAKS, MATCHING)

    def analysis_cancel(self) -> None:
        self._plan = self._analysis = None
        self._analysis_results = {}

    def _require_analysis(self) -> RefitAnalysis:
        if self._analysis is None:
            raise EngineError("No analysis phase is running")
        return self._analysis

    # ------------------------------------------------------------ matching

    def set_matching(self, changes: Dict[str, Any]) -> dict:
        _update(self.session.matching, changes, "matching")
        self._refresh_matching()
        return self._changed(SETTINGS, MATCHING)

    def set_series(self, k: int, changes: Dict[str, Any]) -> dict:
        """Change a series (molecular weight, charges, number of peaks, comparison)."""
        series = self._series(k)
        _update(series, changes, "series")
        matching.update_series_lines(self.session, int(k))
        self._refresh_matching()
        return self._changed(SETTINGS, MATCHING)

    def refine_series(self, k: int) -> dict:
        self._series(k)
        if int(k) not in self.session.mz_lines:
            matching.update_series_lines(self.session, int(k))
        matching.refine_series(self.session, int(k))
        self._refresh_matching()
        return self._changed(SETTINGS, MATCHING)

    def _series(self, k):
        series = self.session.matching.series
        if not 0 <= int(k) < len(series):
            raise EngineError(f"Series {k} does not exist")
        return series[int(k)]

    def matching(self) -> dict:
        """The matching of the fitted peaks with the series, ready to draw."""
        if self._matching is None:
            self._refresh_matching()
        result = self._matching
        texts: Dict[str, Dict[str, str]] = {}
        for (name, k), text in self._matching_texts.items():
            texts.setdefault(str(k), {})[name] = text
        return to_json(
            {
                "blocks": [] if result is None else result.blocks,
                "lines": [] if result is None else result.lines,
                "quality": {} if result is None else result.quality,
                "modes": {} if result is None else result.modes,
                "texts": texts,
                "mz_lines": self.session.mz_lines,
                "report": {
                    group: {"molecular_weight": mw, "rows": rows}
                    for group, (mw, rows) in matching.matched_peaks_report(self.spectrum).items()
                },
            }
        )
