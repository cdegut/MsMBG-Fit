"""
Build the browser engine: everything the web application needs to run the Python
core, copied into web/public/ as static files.

    uv run python web/scripts/build_engine.py [--from DIR] [--offline]

Output (not tracked by git):

- web/public/pyodide/   the pinned Pyodide runtime and the wheels the core needs
- web/public/engine/    engine.zip (the msmbg_core and msmbg_web packages) and
                        manifest.json (what a worker must load, in order)

Every downloaded file is checked against a pinned SHA-256: those of the Pyodide
packages come from pyodide-lock.json, itself pinned below. Downloads are kept in
web/.cache/. `--from DIR` looks for the files in a local directory first (a Pyodide
distribution already on disk); `--offline` fails instead of downloading.

Only the Python standard library is used, so that any Python 3.11+ can run this.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent
REPO = WEB.parent

PYODIDE_VERSION = "314.0.8"
PYODIDE_URL = f"https://cdn.jsdelivr.net/pyodide/v{PYODIDE_VERSION}/full/"

# The Pyodide runtime
RUNTIME = {
    "pyodide.mjs": "1bb8cc14f9405aaa7cd4e00c12edd0a8539de9cc026618d6ee5a9663f367dc70",
    "pyodide.asm.mjs": "22514b8be6980e28a02c8b1d6387ce8dfe666fc4edf8d547cff5dce29ff4d972",
    "pyodide.asm.wasm": "e14d49ceca9b4a0e274ea918f3a898de2d3880b6e5573a6cfe1a2267ecc70329",
    "python_stdlib.zip": "2bd3394a145bfbbe5bbc9d9d6ab9136abbb986c6fef6c142b3a2962227aa5c28",
    "pyodide-lock.json": "5dc2fc119108bc148c7457dc86e7675b5c87e1cafd420b9c34c1eaef7b36c010",
}

# Packages of the Pyodide distribution, loaded by name. Their dependencies are
# added from pyodide-lock.json. libopenblas is a shared library SciPy links to; the
# lock file does not list it as a dependency.
CORE_PACKAGES = ["numpy", "scipy", "libopenblas"]
# Only the session worker reads data files: pool workers do not load these
IMPORT_PACKAGES = ["pandas", "xlrd"]  # xlrd reads .xls

# Wheels that are not part of the Pyodide distribution: {file: (source, sha256)}.
# A source is a URL, or a path relative to the repository.
EXTRA_WHEELS = {
    "pybaselines-1.2.1-py3-none-any.whl": (
        "https://files.pythonhosted.org/packages/3d/66/"
        "f044d53935b142d47ce2a65b8c4f51fdb5ca85ee1035fb2b7857971b122e/"
        "pybaselines-1.2.1-py3-none-any.whl",
        "d8f224a0b5ac4cdcef861bc60533131c37255b4d1193f18a410bc37fe5217c73",
    ),
    # Built from the upstream Rust source with `pyodide build` (spikes/pyodide/REPORT.md)
    "whittaker_eilers-0.2.0-cp37-abi3-pyemscripten_2026_0_wasm32.whl": (
        "web/vendor/whittaker_eilers-0.2.0-cp37-abi3-pyemscripten_2026_0_wasm32.whl",
        "e0e4388094a49534452f971ce8ec9ce85975704010998dd0f2a4b49b424f45c0",
    ),
}

# Excel import (.xlsx), for the session worker only
IMPORT_WHEELS = {
    "et_xmlfile-2.0.0-py3-none-any.whl": (
        "https://files.pythonhosted.org/packages/c1/8b/"
        "5fe2cc11fee489817272089c4203e679c63b570a5aaeb18d852ae3cbba6a/"
        "et_xmlfile-2.0.0-py3-none-any.whl",
        "7a91720bc756843502c3b7504c77b8fe44217c85c537d85037f0f536151b2caa",
    ),
    "openpyxl-3.1.5-py2.py3-none-any.whl": (
        "https://files.pythonhosted.org/packages/c0/da/"
        "977ded879c29cbd04de313843e76868e6e13408a94ed6b987245dc7c8506/"
        "openpyxl-3.1.5-py2.py3-none-any.whl",
        "5282c12b107bffeef825f4617dc029afaf41d0ea60823bbb665ef3079dc79de2",
    ),
}

# Python packages of this repository that make the engine
ENGINE_PACKAGES = ["msmbg_core", "msmbg_web"]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


class Fetcher:
    """Finds a pinned file in the cache, a local directory or at its URL."""

    def __init__(self, cache: Path, local: Path | None, offline: bool):
        self.cache, self.local, self.offline = cache, local, offline
        cache.mkdir(parents=True, exist_ok=True)

    def get(self, name: str, source: str, expected: str) -> Path:
        cached = self.cache / name
        if cached.exists() and sha256(cached) == expected:
            return cached
        candidates = [self.local / name] if self.local else []
        if not source.startswith("https://"):
            candidates.append(REPO / source)
        for candidate in candidates:
            if candidate.exists() and sha256(candidate) == expected:
                shutil.copyfile(candidate, cached)
                return cached
        if not source.startswith("https://"):
            raise SystemExit(f"{source}: missing, or not the pinned file")
        if self.offline:
            raise SystemExit(f"{name}: not available locally (offline build)")
        print(f"  downloading {name}")
        partial = cached.with_suffix(cached.suffix + ".part")
        with urllib.request.urlopen(source, timeout=120) as response, open(partial, "wb") as f:
            shutil.copyfileobj(response, f)
        if sha256(partial) != expected:
            partial.unlink()
            raise SystemExit(f"{name}: the downloaded file does not have the pinned SHA-256")
        partial.replace(cached)
        return cached


def with_dependencies(names: list[str], packages: dict) -> list[str]:
    """`names` and everything they depend on, dependencies first."""
    ordered: list[str] = []

    def add(name: str):
        if name in ordered:
            return
        for dependency in packages[name]["depends"]:
            add(dependency)
        ordered.append(name)

    for name in names:
        add(name)
    return ordered


def engine_archive(target: Path) -> str:
    """Zip the engine packages, with fixed dates so that the same code gives the same file."""
    files = sorted(
        path
        for package in ENGINE_PACKAGES
        for path in (REPO / package).rglob("*.py")
        if "__pycache__" not in path.parts
    )
    if not any(path.parts[-2:] == (package, "__init__.py") for package in ENGINE_PACKAGES for path in files):
        raise SystemExit("engine packages not found")
    with zipfile.ZipFile(target, "w") as archive:
        for path in files:
            info = zipfile.ZipInfo(path.relative_to(REPO).as_posix(), date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, path.read_bytes())
    return sha256(target)


def build(local: Path | None, offline: bool) -> dict:
    fetch = Fetcher(WEB / ".cache" / f"pyodide-{PYODIDE_VERSION}", local, offline)
    pyodide_dir = WEB / "public" / "pyodide"
    engine_dir = WEB / "public" / "engine"
    for directory in (pyodide_dir, engine_dir):
        shutil.rmtree(directory, ignore_errors=True)
        directory.mkdir(parents=True)

    print(f"Pyodide {PYODIDE_VERSION} runtime")
    for name, digest in RUNTIME.items():
        shutil.copyfile(fetch.get(name, PYODIDE_URL + name, digest), pyodide_dir / name)

    lock = json.loads((pyodide_dir / "pyodide-lock.json").read_text())["packages"]
    core = with_dependencies(CORE_PACKAGES, lock)
    importing = [p for p in with_dependencies(IMPORT_PACKAGES, lock) if p not in core]
    print("Packages:", ", ".join(core + importing))
    for name in core + importing:
        file_name = lock[name]["file_name"]
        shutil.copyfile(
            fetch.get(file_name, PYODIDE_URL + file_name, lock[name]["sha256"]),
            pyodide_dir / file_name,
        )

    print("Extra wheels:", ", ".join([*EXTRA_WHEELS, *IMPORT_WHEELS]))
    for name, (source, digest) in {**EXTRA_WHEELS, **IMPORT_WHEELS}.items():
        shutil.copyfile(fetch.get(name, source, digest), pyodide_dir / name)

    engine_hash = engine_archive(engine_dir / "engine.zip")
    manifest = {
        "pyodide": PYODIDE_VERSION,
        # Loaded with pyodide.loadPackage, in this order
        "packages": core,
        "wheels": list(EXTRA_WHEELS),
        # Loaded as well by the worker that reads data files
        "import_packages": importing,
        "import_wheels": list(IMPORT_WHEELS),
        "engine": "engine.zip",
        "engine_sha256": engine_hash,
    }
    (engine_dir / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")

    size = sum(f.stat().st_size for d in (pyodide_dir, engine_dir) for f in d.iterdir())
    print(f"Engine built in web/public/: {size / 1e6:.1f} MB, engine {engine_hash[:12]}")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--from", dest="local", type=Path, help="local directory holding Pyodide files")
    parser.add_argument("--offline", action="store_true", help="never download")
    arguments = parser.parse_args()
    if sys.version_info < (3, 11):
        raise SystemExit("Python 3.11 or newer is required")
    build(arguments.local, arguments.offline)


if __name__ == "__main__":
    main()
