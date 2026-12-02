import json
import subprocess
import sys
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
GOLDEN = TESTS / "golden"


def pytest_addoption(parser):
    parser.addoption(
        "--update-golden",
        action="store_true",
        help="Rewrite tests/golden/*.json from the current code instead of comparing.",
    )


_cache: dict[str, dict] = {}


def run_scenario_isolated(name: str, tmp_dir: Path) -> dict:
    """
    Run one scenario in its own interpreter: the application keeps its state in
    module-level singletons and in one DearPyGUI context, so scenarios must not share
    a process.
    """
    if name not in _cache:
        out = tmp_dir / f"{name}.json"
        done = subprocess.run(
            [sys.executable, str(TESTS / "harness.py"), name, str(out)],
            capture_output=True,
            text=True,
            cwd=TESTS.parent,
        )
        if done.returncode != 0:
            raise RuntimeError(f"Scenario {name} failed:\n{done.stdout}\n{done.stderr}")
        _cache[name] = json.loads(out.read_text())
    return _cache[name]


@pytest.fixture(scope="session")
def scenario_result(tmp_path_factory, request):
    tmp_dir = tmp_path_factory.mktemp("scenarios")
    update = request.config.getoption("--update-golden")

    def get(name: str) -> tuple[dict, dict]:
        """(snapshot from the current code, golden snapshot)"""
        actual = run_scenario_isolated(name, tmp_dir)
        golden_file = GOLDEN / f"{name}.json"
        if update:
            golden_file.write_text(json.dumps(actual, indent=1, sort_keys=True) + "\n")
        return actual, json.loads(golden_file.read_text())

    return get
