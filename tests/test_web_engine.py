"""
The browser facade (msmbg_web) driven as the web application drives it, in ordinary
Python: the results must be those of the golden files.
"""

import io
import zipfile
from pathlib import Path

import numpy as np
import pytest

from compare import CORE_RTOL, differences
from msmbg_web import Engine, EngineError
from scenarios import SCENARIOS
from web_driver import STAGES, expected_stage, run_scenario

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def web_result():
    cache = {}

    def get(name):
        if name not in cache:
            cache[name] = run_scenario(SCENARIOS[name])
        return cache[name]

    return get


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_facade_reproduces_golden(web_result, scenario_result, name):
    _, golden = scenario_result(name)
    actual = web_result(name)
    found = []
    for stage in STAGES:
        if stage in golden:
            found += differences(actual[stage], expected_stage(golden, stage), stage, rtol=CORE_RTOL)
    assert not found, f"{len(found)} differences, first ones:\n" + "\n".join(found[:25])


def test_session_export_and_reload(web_result):
    engine = web_result("exemple1_region")["engine"]
    data = engine.save_session()
    assert zipfile.is_zipfile(io.BytesIO(data))
    other = Engine()
    assert set(other.load_session(data, "s.msmbg")["changed"]) == {
        "data", "peaks", "fit", "matching", "settings"
    }
    assert other.matching()["blocks"] == engine.matching()["blocks"]
    assert other.state()["settings"] == engine.state()["settings"]
    assert np.array_equal(other.curves(["corrected"])["corrected"], engine.curves(["corrected"])["corrected"])


def test_revisions_and_changed_resources():
    engine = Engine()
    assert engine.state()["has_data"] is False
    first = engine.load_table((REPO / "synthetic_bi_gaussian.csv").read_bytes(), "a.csv")
    change = engine.set_finding({"smoothing_window": 50.0})
    assert change["revision"] == first["revision"] + 1 and "data" in change["changed"]
    assert "peaks" not in change["changed"]
    assert engine.set_finding({"detection_width": 12})["changed"] == ["settings"]
    curves = engine.curves(["x", "y", "smoothed", "derivative2nd", "baseline"])
    assert all(c.dtype == np.float64 and c.size == curves["x"].size for c in curves.values())


def test_requests_that_cannot_be_done_are_refused_with_a_message():
    engine = Engine()
    with pytest.raises(EngineError, match="No data"):
        engine.detect_peaks()
    with pytest.raises(EngineError, match="two columns"):
        engine.load_table(b"a,b,c\n1,2,3\n4,5,6\n7,8,9\n", "x.csv")
    with pytest.raises(EngineError, match="numbers"):
        engine.load_table(b"mz,i\n1,a\n2,b\n3,c\n4,d\n", "x.csv")
    with pytest.raises(EngineError, match="no data"):
        engine.load_table(b"mz,i\n1,2\n", "x.csv")
    with pytest.raises(EngineError):
        engine.load_session(b"not a session")
    engine.load_table((REPO / "synthetic_bi_gaussian.csv").read_bytes(), "a.csv")
    with pytest.raises(EngineError, match="unknown"):
        engine.set_fit({"no_such_setting": 1})
    with pytest.raises(EngineError, match="does not exist"):
        engine.delete_peak(12345)
    with pytest.raises(EngineError, match="No fitted peaks"):
        engine.analysis_prepare()
    # A fit that cannot start (no peak) ends at its first step, without a summary
    engine.fit_start()
    step = engine.fit_step()
    assert step["done"] and not step["succeeded"] and engine.state()["fit_summary"] is None

    scenario = SCENARIOS["synthetic_single"]
    engine.load_table((REPO / scenario["file"]).read_bytes(), scenario["file"])
    detection = scenario["detection"]
    engine.set_finding(
        {
            "smoothing_window": float(scenario["smoothing"]),
            "detection_threshold": detection["threshold"],
            "detection_width": detection["width"],
            "detection_distance": detection["distance"],
        }
    )
    engine.detect_peaks()
    assert engine.peaks()
    engine.fit_start()
    with pytest.raises(EngineError, match="fit is running"):
        engine.detect_peaks()
    assert engine.fit_step(budget_ms=0)["progress"]["iteration"] == 0
    assert not engine.fit_step(budget_ms=0)["done"]
    engine.fit_stop()
    assert engine.fit_step()["done"]
    assert engine.state()["fit_summary"]["stop_reason"] == "user"


def test_pool_side_does_not_need_pandas():
    import subprocess, sys

    code = (
        "import sys\n"
        "import msmbg_web.pool, msmbg_core.session_file, msmbg_core.matching\n"
        "assert 'pandas' not in sys.modules, 'pandas was imported'\n"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


def test_bridge_result_kinds():
    """What crosses to JavaScript: JSON text, binary objects, or a message for the user."""
    import json

    from msmbg_web import bridge, pool

    engine = Engine()
    kind, text = bridge.call(engine, "state", [])
    assert kind == "json" and json.loads(text)["has_data"] is False
    assert bridge.call(engine, "detect_peaks", []) == ("error", "No data loaded")
    data = (REPO / "synthetic_bi_gaussian.csv").read_bytes()
    kind, text = bridge.call(engine, "load_table", [data, "a.csv"])
    assert kind == "json" and "data" in json.loads(text)["changed"]
    kind, curves = bridge.call(engine, "curves", [["x", "y"]])
    assert kind == "binary" and curves["x"].dtype == np.float64
    assert bridge.call(engine, "save_session", [])[0] == "binary"
    assert bridge.call(engine, "fit_stop", []) == ("json", "null")
    with pytest.raises(AttributeError):
        bridge.call(engine, "_changed", [])
    with pytest.raises(AttributeError):
        bridge.call(pool, "pickle", [])
    messages = []
    bridge.forward_log(messages.append)
    engine.detect_peaks()
    engine.fit_start()
    while not engine.fit_step()["done"]:
        pass
    assert messages


def test_excel_import_with_sheet_selection():
    import pandas as pd

    table = pd.read_csv(REPO / "synthetic_bi_gaussian.csv")
    book = io.BytesIO()
    with pd.ExcelWriter(book, engine="openpyxl") as writer:
        pd.DataFrame({"note": ["not a spectrum"]}).to_excel(writer, sheet_name="notes", index=False)
        table.to_excel(writer, sheet_name="spectrum", index=False)
    engine = Engine()
    assert engine.excel_sheets(book.getvalue()) == ["notes", "spectrum"]
    with pytest.raises(EngineError, match="two columns"):
        engine.load_table(book.getvalue(), "book.xlsx", "notes")
    engine.load_table(book.getvalue(), "book.xlsx", "spectrum")
    assert engine.state()["original_points"] == len(table.dropna())
    assert engine.state()["file_name"] == "book.xlsx [spectrum]"
    with pytest.raises(EngineError, match="cannot be read"):
        engine.excel_sheets(b"not a workbook")


def test_fit_view_and_peak_shapes(web_result):
    engine = web_result("exemple1_region")["engine"]
    view = engine.fit_view()
    fitted = [p for p in engine.peaks() if p["fitted"]]
    assert [row["id"] for row in view["rows"]] == [p["id"] for p in sorted(fitted, key=lambda p: p["x0_refined"])]
    assert abs(sum(row["share"] for row in view["rows"]) - 100) < 1e-9
    assert view["residual"]["max_pct"] > 0 and view["analysis_status"] == "laplace"
    shapes = engine.peak_shapes(4, 50)
    assert shapes["x"].size == shapes["ids"].size * 50 == shapes["y"].size
    by_id = {p["id"]: p for p in fitted}
    first = by_id[int(shapes["ids"][0])]
    assert np.isclose(shapes["y"][:50].max(), first["A_refined"], rtol=0.02)


def test_bridge_reports_repeated_mz_as_a_refusal():
    """Data the smoother refuses give a message for the user, not a traceback."""
    from msmbg_web import bridge

    engine = Engine()
    rows = ["100.0,1", "100.1,5", "100.1,9", "100.2,4", "100.3,1", "100.4,2", "100.5,1"]
    bridge.call(engine, "load_table", ["\n".join(rows).encode(), "repeated.csv"])
    kind, message = bridge.call(engine, "curves", [["smoothed"]])
    assert kind == "error"
    assert "not strictly increasing" in message


def test_what_the_interface_reports():
    """Values the tabs show in messages and during a fit."""
    engine = Engine()
    engine.seed(1)
    engine.load_table((REPO / "synthetic_multi_bi_gaussian.csv").read_bytes(), "multi.csv")
    engine.set_finding({"detection_threshold": 1, "detection_width": 2, "detection_distance": 2})

    estimate = engine.estimate_detection_width()
    assert estimate is None or (estimate["width"] >= 1 and estimate["spikes"] >= 1)

    engine.detect_peaks()
    assert len(engine.peaks()) > 1

    engine.set_fit({"max_iterations": 60})
    engine.fit_start()
    engine.fit_step(budget_ms=1)
    live = engine.fit_live()
    assert live["model"].shape == live["x"].shape
    assert live["residual"].shape == live["data_x"].shape and live["residual"].size > 0
    while not engine.fit_step(budget_ms=50)["done"]:
        pass


def test_empty_session_is_refused():
    data = Engine().save_session()
    with pytest.raises(EngineError, match="no spectrum data"):
        Engine().load_session(data, "empty.msmbg")
