"""
Golden-master tests: the whole workflow (pre-processing, peak detection, fit,
Laplace and bootstrap errors, matching) must keep producing the recorded results.

A failure here means numerical behaviour changed. During the web port
(docs/WEB_PORT_ROADMAP.md) that is a bug in the refactor. After an intended change
of the algorithm, review the differences, then record new files with

    uv run pytest --update-golden
"""

import pytest

from compare import CORE_RTOL, differences
from scenarios import SCENARIOS

STAGES = [
    "preprocess",
    "peaks_found",
    "fit",
    "error_analysis",
    "matching",
    "matching_refined",
]

CASES = [
    (name, stage)
    for name, scenario in SCENARIOS.items()
    for stage in STAGES
    if stage in ("preprocess", "peaks_found", "fit")
    or (stage == "error_analysis" and scenario["error_analysis"])
    or (stage.startswith("matching") and scenario["matching"])
]


@pytest.mark.parametrize("name,stage", CASES, ids=[f"{n}-{s}" for n, s in CASES])
def test_golden(scenario_result, name, stage):
    actual, golden = scenario_result(name)
    found = differences(actual[stage], golden[stage], stage)
    assert not found, f"{len(found)} differences, first ones:\n" + "\n".join(found[:25])


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_scenario_is_meaningful(scenario_result, name):
    """Guards against a golden file recorded from a run that did nothing."""
    actual, _ = scenario_result(name)
    assert actual["peaks_found"], "no peak detected"
    fitted = [p for p in actual["fit"]["peaks"].values() if p["fitted"]]
    assert fitted, "no peak fitted"
    assert actual["fit"]["summary"]["iterations_done"] > 0
    assert all(p["laplace_se_integral"] > 0 for p in fitted), "Laplace analysis missing"
    if "error_analysis" in actual:
        errors = actual["error_analysis"]["peaks"].values()
        assert all(p["se_integral_bootstrap"] > 0 for p in errors), "bootstrap missing"
        assert all(p["se_integral_restart"] > 0 for p in errors), "restarts missing"
    if "matching" in actual:
        assert actual["matching"]["matched_with"], "no peak matched"
        ratios = [s["texts"]["Integral_ratio"] for s in actual["matching"]["series"].values()]
        assert all("using" in r for r in ratios), "integral ratio not computed"


def test_every_stopping_criterion_is_covered(scenario_result):
    reasons = {scenario_result(name)[0]["fit"]["summary"]["stop_reason"] for name in SCENARIOS}
    assert reasons == {"max_iter", "theta", "r2", "flat"}


# ---- the same scenarios on the GUI-free core

import core_driver  # noqa: E402

DESKTOP_ONLY = {"stop_status", "status"}
CORE_CASES = [
    (name, stage)
    for name in SCENARIOS
    for stage in core_driver.STAGES
    if stage in ("preprocess", "peaks_found", "fit")
    or (stage == "error_analysis" and SCENARIOS[name]["error_analysis"])
    or (stage.startswith("matching") and SCENARIOS[name]["matching"])
]


@pytest.fixture(scope="module")
def core_result():
    cache: dict[str, dict] = {}

    def get(name: str) -> dict:
        if name not in cache:
            cache[name] = core_driver.run_scenario(SCENARIOS[name])
        return cache[name]

    return get


@pytest.mark.parametrize("name,stage", CORE_CASES, ids=[f"core-{n}-{s}" for n, s in CORE_CASES])
def test_core_reproduces_golden(core_result, scenario_result, name, stage):
    _, golden = scenario_result(name)
    # Texts read back from desktop widgets have no equivalent in the core
    expected = {k: v for k, v in golden[stage].items() if k not in DESKTOP_ONLY}
    # Tighter than the desktop comparison: on one machine the core must reproduce
    # the golden files almost exactly, and a loose tolerance would hide a driver
    # that does not feed the core the same inputs as the widgets do
    found = differences(core_result(name)[stage], expected, stage, rtol=CORE_RTOL)
    assert not found, f"{len(found)} differences, first ones:\n" + "\n".join(found[:25])
