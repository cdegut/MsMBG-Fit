"""Rules of the GUI-free core (docs/WEB_PORT_ROADMAP.md, section 4)."""

import ast
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
CORE = REPO / "msmbg_core"
FORBIDDEN = {"dearpygui", "multiprocessing", "concurrent", "js", "pyodide", "modules"}
LEGACY_SESSIONS = ["Data1.pkl", "data2.pkl", "Sharp.pkl", "highAsymmetry.pkl"]


def imported_modules(path: Path) -> set[str]:
    found = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            found |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module.split(".")[0])
    return found


@pytest.mark.parametrize(
    "path", sorted(CORE.rglob("*.py")), ids=lambda p: str(p.relative_to(REPO))
)
def test_core_has_no_forbidden_import(path):
    assert not imported_modules(path) & FORBIDDEN


def test_core_imports_without_the_gui():
    """Importing every core module must not load DearPyGUI or the desktop code."""
    names = [
        ".".join(p.relative_to(REPO).with_suffix("").parts)
        for p in sorted(CORE.rglob("*.py"))
        if p.name != "__init__.py"
    ]
    code = (
        "import importlib, sys\n"
        f"[importlib.import_module(n) for n in {names!r}]\n"
        "bad = [m for m in sys.modules if m.split('.')[0] in ('dearpygui', 'modules')]\n"
        "assert not bad, bad\n"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("name", LEGACY_SESSIONS)
def test_legacy_pickle_sessions_still_load(name):
    """Sessions saved before the move name 'modules.data_structures' in the pickle."""
    from msmbg_core.data_structures import MSData, peak_params

    spectrum = MSData()
    spectrum.load_from_file(str(REPO / name))
    assert len(spectrum.original_data) > 0
    assert spectrum.peaks
    assert all(type(p) is peak_params for p in spectrum.peaks.values())
    assert len(spectrum.baseline_corrected) == len(spectrum.working_data)


def test_settings_defaults_match_the_desktop_widgets():
    """The settings dataclasses start from the same values as the DearPyGUI widgets."""
    import harness

    harness.build_app()
    import dearpygui.dearpygui as dpg

    from msmbg_core.settings import FindingSettings, FitSettings, MatchingSettings

    finding, fit, matching = FindingSettings(), FitSettings(), MatchingSettings()
    widgets = {
        "smoothing_window": 10 ** dpg.get_value("smoothing_window"),
        "baseline_correction_checkbox": finding.baseline_correction,
        "baseline_window": finding.baseline_window,
        "peak_detection_threshold": finding.detection_threshold,
        "threshold_x100": finding.detection_threshold_x100,
        "peak_detection_width": finding.detection_width,
        "peak_detection_distance": finding.detection_distance,
        "use_2nd_derivative_checkbox": finding.use_2nd_derivative,
        "use_lorentzian_checkbox": fit.lorentzian,
        "fitting_iterations": fit.max_iterations,
        "theta_threshold_selector": fit.theta_threshold,
        "fitting_r2": fit.r2_threshold,
        "fitting_r2_flat": fit.r2_flat_percent,
        "use_filtered": fit.use_filtered,
        "use_gaussian": fit.use_gaussian,
        "use_reduced": fit.use_reduced,
        "accept_only_improving": fit.accept_only_improving,
        "nb_peak_series": matching.nb_series,
        "block_width": matching.block_width,
        "refinement_width": matching.refinement_width,
        "hide_bad_peaks": matching.hide_bad_peaks,
        "molecular_weight_0": matching.series[0].molecular_weight,
        "charges_0": matching.series[0].charges,
        "nb_peak_show_0": matching.series[0].nb_peaks,
        "compare_checkbox_0": matching.series[0].compare,
        "compare_set_0": matching.series[0].compare_set,
    }
    assert finding.smoothing_window == pytest.approx(widgets.pop("smoothing_window"))
    for tag, value in widgets.items():
        assert dpg.get_value(tag) == pytest.approx(value), tag
