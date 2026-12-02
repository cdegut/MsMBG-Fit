"""
Session files.

A `.msmbg` file is a zip archive holding

- `session.json`: format version, settings, peaks, fit summary, matching inputs
  and the Laplace correlation of the integrals;
- `original_data.npy`: the spectrum as loaded, an (n, 2) array of m/z and
  intensity.

Clipped data, baseline and baseline corrected data are not stored: they are
recomputed on load. (`working_data.npy` is added only for a session whose clipped
data cannot be rebuilt from two clipping bounds.)

Sessions saved by earlier versions are pickles of MSData (`.pkl`). They are read
with an unpickler that only accepts the classes such a file contains.
"""

from __future__ import annotations

import dataclasses
import io
import json
import math
import pickle
import zipfile
from typing import Any, BinaryIO, Callable, Dict, Optional, Tuple, Union

import numpy as np

from msmbg_core.data_structures import (
    FitQualityPeakMetrics,
    FitSummary,
    MatchedWith,
    MSData,
    peak_params,
    upgrade_fit_summary,
    upgrade_peak_params,
)
from msmbg_core.matching import series_lines
from msmbg_core.session import Session
from msmbg_core.settings import MAX_MATCHING_SERIES, MatchingSeries

FORMAT = "msmbg"
VERSION = 1

# Changes of format: {version: function turning a document of that version into
# the next one}. Add an entry, and increase VERSION, when session.json changes in a
# way that reading with defaults cannot absorb (a renamed or re-scaled field).
# Fields that are only added need nothing: a missing field takes its default.
UPGRADES: Dict[int, Callable[[dict], dict]] = {}

FileOrPath = Union[str, "os.PathLike[str]", BinaryIO]  # noqa: F821

NON_FINITE = {"NaN": math.nan, "Infinity": math.inf, "-Infinity": -math.inf}

# MSData attributes stored as they are
SPECTRUM_VALUES = (
    "peak_model",
    "baseline_toggle",
    "baseline_window",
    "matching_data",
    "peak_detection_parameters",
    "smoothing_window",
    "block_width",
    "matching_series",
)


class SessionFileError(ValueError):
    """The file is not a session this version can read."""


# ---- JSON encoding


def to_json(value: Any) -> Any:
    """
    Turn a value into what strict JSON can hold: dataclasses become objects, NumPy
    values plain numbers and lists, and NaN and infinities the strings of NON_FINITE.
    """
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: to_json(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, dict):
        return {str(k): to_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_json(v) for v in value]
    if isinstance(value, np.ndarray):
        return to_json(value.tolist())
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        value = float(value)
        if math.isnan(value):
            return "NaN"
        if math.isinf(value):
            return "Infinity" if value > 0 else "-Infinity"
        return value
    if value is None or isinstance(value, str):
        return value
    raise TypeError(f"cannot store a {type(value).__name__} in a session file")


def from_json(value: Any) -> Any:
    """Inverse of to_json for plain values (non-finite numbers come back as floats)."""
    if isinstance(value, dict):
        return {k: from_json(v) for k, v in value.items()}
    if isinstance(value, list):
        return [from_json(v) for v in value]
    if isinstance(value, str) and value in NON_FINITE:
        return NON_FINITE[value]
    return value


def _fill(target: Any, saved: dict) -> Any:
    """Set the fields of a dataclass instance that `saved` holds; others keep their default."""
    for f in dataclasses.fields(target):
        if f.name in saved:
            setattr(target, f.name, saved[f.name])
    return target


def _peak_from_json(saved: dict) -> peak_params:
    saved = dict(saved)
    quality = saved.pop("fit_quality", None) or {}
    matched = saved.pop("matched_with", None) or []
    peak = _fill(peak_params(), saved)
    peak.start_end = tuple(peak.start_end)
    peak.regression_fct = tuple(peak.regression_fct)
    _fill(peak.fit_quality, quality)
    # Files of early versions hold plain numbers here: they are kept as they are
    peak.matched_with = [MatchedWith(**m) if isinstance(m, dict) else m for m in matched]
    return peak


def _fit_summary_from_json(saved: Optional[dict]) -> Optional[FitSummary]:
    if saved is None:
        return None
    fields = {f.name: f for f in dataclasses.fields(FitSummary)}
    required = [
        name
        for name, f in fields.items()
        if f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING
    ]
    if not all(name in saved for name in required):
        return None
    return FitSummary(**{name: saved[name] for name in fields if name in saved})


# ---- clipping bounds


def clip_bounds(spectrum: MSData) -> Optional[Tuple[float, float]]:
    """
    Bounds (left, right) such that clipping the original data to them gives the
    working data, or None when no pair of bounds does (the working data is not
    what clipping the original data produces).
    """
    original, working = spectrum.original_data, spectrum.working_data
    if len(working) == 0 or len(original) == 0:
        return None
    x = original[:, 0]
    low, high = float(np.min(working[:, 0])), float(np.max(working[:, 0]))
    below, above = x[x < low], x[x > high]
    left = float(np.max(below)) if len(below) else low - 1.0
    right = float(np.min(above)) if len(above) else high + 1.0
    rebuilt = original[(x > left) & (x < right)]
    if rebuilt.shape == working.shape and np.array_equal(rebuilt, working):
        return left, right
    return None


# ---- writing


def session_document(session: Session) -> dict:
    """The content of session.json for a session."""
    spectrum = session.spectrum
    correlation = spectrum.laplace_integral_corr
    return {
        "format": FORMAT,
        "version": VERSION,
        "clip": clip_bounds(spectrum),
        "spectrum": {name: getattr(spectrum, name) for name in SPECTRUM_VALUES},
        "peaks": spectrum.peaks,
        "fit_summary": spectrum.fit_summary,
        "laplace_integral_corr": (
            None
            if correlation is None
            else {"peaks": correlation["peaks"], "matrix": correlation["matrix"]}
        ),
        "settings": {
            "finding": session.finding,
            "fit": session.fit,
            "matching": session.matching,
        },
        "working_peak_list": session.working_peak_list,
        "mz_lines": session.mz_lines,
    }


def _npy(array: np.ndarray) -> bytes:
    buffer = io.BytesIO()
    np.save(buffer, np.asarray(array, dtype=float), allow_pickle=False)
    return buffer.getvalue()


def save_session(session: Session, file: FileOrPath) -> None:
    """Write a session to a `.msmbg` file (a path or a binary file object)."""
    document = to_json(session_document(session))
    with zipfile.ZipFile(file, "w") as archive:

        def write(name: str, content: Union[str, bytes]):
            # A fixed date: saving the same session twice gives the same file
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, content)

        write("session.json", json.dumps(document, indent=1, allow_nan=False))
        write("original_data.npy", _npy(session.spectrum.original_data))
        if document["clip"] is None and len(session.spectrum.working_data) > 0:
            write("working_data.npy", _npy(session.spectrum.working_data))


def session_bytes(session: Session) -> bytes:
    """A session as the bytes of a `.msmbg` file (for a browser download)."""
    buffer = io.BytesIO()
    save_session(session, buffer)
    return buffer.getvalue()


# ---- reading


def upgrade_document(document: dict) -> dict:
    """Bring session.json of an earlier format version to the current one."""
    if document.get("format") != FORMAT:
        raise SessionFileError("not an MsMBG-Fit session file")
    version = document.get("version")
    if not isinstance(version, int) or version < 1:
        raise SessionFileError(f"unknown session format version: {version!r}")
    if version > VERSION:
        raise SessionFileError(
            f"this session was saved by a newer version of MsMBG-Fit "
            f"(format {version}, this version reads up to {VERSION})"
        )
    while version < VERSION:
        document = UPGRADES[version](document)
        version += 1
        document["version"] = version
    return document


def _read_npy(archive: zipfile.ZipFile, name: str) -> np.ndarray:
    return np.load(io.BytesIO(archive.read(name)), allow_pickle=False)


def load_session(file: FileOrPath, into: Optional[Session] = None) -> Session:
    """
    Read a `.msmbg` file. With `into`, the content replaces that of an existing
    session, which keeps its identity (and so does its spectrum object).
    """
    try:
        with zipfile.ZipFile(file) as archive:
            names = set(archive.namelist())
            if "session.json" not in names or "original_data.npy" not in names:
                raise SessionFileError("not an MsMBG-Fit session file")
            document = json.loads(archive.read("session.json"))
            original = _read_npy(archive, "original_data.npy")
            working = _read_npy(archive, "working_data.npy") if "working_data.npy" in names else None
    except zipfile.BadZipFile as error:
        raise SessionFileError("not an MsMBG-Fit session file") from error

    document = from_json(upgrade_document(document))
    loaded = Session()
    spectrum = loaded.spectrum

    for name in SPECTRUM_VALUES:
        if name in document.get("spectrum", {}):
            setattr(spectrum, name, document["spectrum"][name])
    spectrum.peaks = {
        int(peak): _peak_from_json(saved) for peak, saved in document.get("peaks", {}).items()
    }
    spectrum.fit_summary = _fit_summary_from_json(document.get("fit_summary"))
    correlation = document.get("laplace_integral_corr")
    if correlation is not None:
        spectrum.laplace_integral_corr = {
            "peaks": [int(p) for p in correlation["peaks"]],
            "matrix": np.array(correlation["matrix"], dtype=float),
        }

    # Data: the clipped data and the baseline are rebuilt from the original data
    spectrum.original_data = original
    clip = document.get("clip")
    if working is not None:
        spectrum.working_data = working
    elif clip is not None:
        x = original[:, 0]
        spectrum.working_data = original[(x > clip[0]) & (x < clip[1])]
    else:
        spectrum.working_data = original
    spectrum.correct_baseline(spectrum.baseline_window)

    settings = document.get("settings", {})
    _fill(loaded.finding, settings.get("finding", {}))
    _fill(loaded.fit, settings.get("fit", {}))
    matching = dict(settings.get("matching", {}))
    series = matching.pop("series", [])
    _fill(loaded.matching, matching)
    for k, saved in enumerate(series[:MAX_MATCHING_SERIES]):
        _fill(loaded.matching.series[k], saved)

    working_peak_list = document.get("working_peak_list", [])
    loaded.working_peak_list = (
        None if working_peak_list is None else [int(p) for p in working_peak_list]
    )
    loaded.mz_lines = {
        int(k): [(int(z), float(mz)) for z, mz in lines]
        for k, lines in document.get("mz_lines", {}).items()
    }
    return _deliver(loaded, into)


def _deliver(loaded: Session, into: Optional[Session]) -> Session:
    if into is None:
        return loaded
    # Keep the spectrum object: user interfaces hold references to it
    into.spectrum.__dict__.clear()
    into.spectrum.__dict__.update(loaded.spectrum.__dict__)
    for f in dataclasses.fields(Session):
        if f.name != "spectrum":
            setattr(into, f.name, getattr(loaded, f.name))
    return into


# ---- sessions saved as pickles by earlier versions

_PICKLE_CLASSES = {
    "MSData": MSData,
    "peak_params": peak_params,
    "FitQualityPeakMetrics": FitQualityPeakMetrics,
    "FitSummary": FitSummary,
    "MatchedWith": MatchedWith,
}
_PICKLE_NUMPY = {
    ("multiarray", "_reconstruct"),
    ("multiarray", "scalar"),
    ("numpy", "ndarray"),
    ("numpy", "dtype"),
}


class _SessionUnpickler(pickle.Unpickler):
    """Only builds what a saved session contains: its data classes and NumPy arrays."""

    def find_class(self, module: str, name: str):
        last = module.split(".")[-1]
        # The data classes moved: modules.data_structures, then msmbg_core.data_structures
        if last == "data_structures" and name in _PICKLE_CLASSES:
            return _PICKLE_CLASSES[name]
        if module.split(".")[0] == "numpy" and (last, name) in _PICKLE_NUMPY:
            return super().find_class(module, name)
        raise SessionFileError(f"this file is not a saved session (it refers to {module}.{name})")


def load_pickle_session(file: FileOrPath, into: Optional[Session] = None) -> Session:
    """Read a session saved as a pickle (`.pkl`) by an earlier version."""
    if hasattr(file, "read"):
        saved = _SessionUnpickler(file).load()
    else:
        with open(file, "rb") as f:
            saved = _SessionUnpickler(f).load()
    if not isinstance(saved, MSData):
        raise SessionFileError("this file is not a saved session")

    loaded = Session()
    spectrum = loaded.spectrum
    # Files saved by older versions miss newer attributes: fall back to defaults
    for name, default in MSData().__dict__.items():
        setattr(spectrum, name, getattr(saved, name, default))
    spectrum.peaks = {peak: upgrade_peak_params(p) for peak, p in spectrum.peaks.items()}
    spectrum.fit_summary = upgrade_fit_summary(spectrum.fit_summary)
    # Sessions can be saved with a baseline computed on a different clipping
    spectrum.ensure_baseline_consistent()
    settings_from_spectrum(loaded)
    return _deliver(loaded, into)


def settings_from_spectrum(session: Session) -> None:
    """
    Fill the settings from the copies MSData keeps (all that a pickle holds). The
    fit options and stopping criteria are not in a pickle: they keep their defaults.
    """
    spectrum = session.spectrum
    finding, matching = session.finding, session.matching
    bounds = clip_bounds(spectrum)
    if bounds is not None:
        finding.clip_left, finding.clip_right = bounds
    finding.smoothing_window = float(spectrum.smoothing_window)
    finding.baseline_correction = bool(spectrum.baseline_toggle)
    finding.baseline_window = spectrum.baseline_window
    detection = spectrum.peak_detection_parameters
    finding.detection_threshold = detection.get("threshold", finding.detection_threshold)
    finding.detection_width = detection.get("width", finding.detection_width)
    finding.detection_distance = detection.get("distance", finding.detection_distance)
    finding.use_2nd_derivative = detection.get("use_2nd_derivative", finding.use_2nd_derivative)
    session.fit.lorentzian = spectrum.peak_model == "lorentzian"

    matching.nb_series = spectrum.matching_series
    matching.block_width = spectrum.block_width
    session.mz_lines = {}
    for k, entry in enumerate(spectrum.matching_data[:MAX_MATCHING_SERIES]):
        if not entry:
            continue
        matching.series[k] = MatchingSeries(*entry[:3])
        session.mz_lines[k] = series_lines(*entry[:3])


def read_session(file: FileOrPath, into: Optional[Session] = None) -> Session:
    """Read a session file of either format, told apart by content."""
    if hasattr(file, "read"):
        data = file.read()
    else:
        with open(file, "rb") as f:
            data = f.read()
    if zipfile.is_zipfile(io.BytesIO(data)):
        return load_session(io.BytesIO(data), into)
    try:
        return load_pickle_session(io.BytesIO(data), into)
    except (pickle.UnpicklingError, EOFError, AttributeError, IndexError, KeyError) as error:
        raise SessionFileError("this file is not a saved session") from error
