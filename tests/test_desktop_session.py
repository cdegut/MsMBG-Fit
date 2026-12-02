"""The desktop Open and Save callbacks with both session formats (headless)."""

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

SCRIPT = r"""
import sys
import dearpygui.dearpygui as dpg
import harness
from snapshots import peaks_snapshot

harness.build_app()
from modules import intialise
from modules.data_structures import get_session

intialise.show_dataset_name = lambda *args: None  # no viewport in a headless run

spectrum, rc = harness.session()
out = sys.argv[1]

def opened(path):
    intialise.open_pkl_callback(None, {"file_path_name": path}, rc)
    harness.pump(rc)
    return peaks_snapshot(spectrum), len(spectrum.working_data), dict(rc.mz_lines)

from_pickle = opened("Data1.pkl")
dpg.set_value("fitting_iterations", 321)
dpg.set_value("compare_checkbox_1", True)
dpg.set_value("refinement_width", 150)
intialise.save_pkl_callback(None, {"file_path_name": out + "/s.msmbg"}, rc)
intialise.save_pkl_callback(None, {"file_path_name": out + "/s.pkl"}, rc)

opened("highAsymmetry.pkl")  # another session in between
dpg.set_value("fitting_iterations", 1000)
dpg.set_value("compare_checkbox_1", False)
dpg.set_value("refinement_width", 200)

from_msmbg = opened(out + "/s.msmbg")
assert from_msmbg[2] == from_pickle[2]
assert dpg.get_value("fitting_iterations") == 321
assert dpg.get_value("compare_checkbox_1") is True
assert dpg.get_value("refinement_width") == 150
assert get_session().spectrum is spectrum

# Each load in the desktop application clips the data again, to the whole m/z of
# its sliders, and reruns the Laplace analysis: the session has slightly fewer
# points and slightly different errors than at the first load. Both formats
# must give exactly the same session.
from_new_pickle = opened(out + "/s.pkl")
assert from_msmbg[:2] == from_new_pickle[:2], "the two formats give different sessions"

intialise.open_pkl_callback(None, {"file_path_name": "ExempleData1.csv"}, rc)
assert "Could not open" in dpg.get_value("message_box"), dpg.get_value("message_box")
assert spectrum.peaks, "a refused file must leave the session untouched"
print("ok")
"""


def test_open_and_save_callbacks(tmp_path):
    done = subprocess.run(
        [sys.executable, "-c", SCRIPT, str(tmp_path)],
        cwd=REPO,
        env={**__import__("os").environ, "PYTHONPATH": f"{REPO}:{REPO / 'tests'}"},
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0 and "ok" in done.stdout, done.stdout + done.stderr
