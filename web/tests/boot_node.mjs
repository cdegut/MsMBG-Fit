// Starts the built engine (web/public) in Pyodide under Node, the way a browser
// worker does: runtime, packages of the manifest, then the engine archive.
import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
export const REPO = path.resolve(WEB, "..");
const PYODIDE = path.join(WEB, "public", "pyodide");
const ENGINE = path.join(WEB, "public", "engine");

export function manifest() {
  return JSON.parse(readFileSync(path.join(ENGINE, "manifest.json"), "utf8"));
}

/**
 * @param {{ imports?: boolean }} options  imports: also load the packages that read
 *   data files (pandas), as the session worker does and pool workers do not.
 */
export async function bootEngine({ imports = true } = {}) {
  const { loadPyodide } = await import(path.join(PYODIDE, "pyodide.mjs"));
  const info = manifest();
  const started = performance.now();
  const pyodide = await loadPyodide({ indexURL: PYODIDE + path.sep, stdout: () => {}, stderr: () => {} });
  const quiet = { messageCallback: () => {} };
  await pyodide.loadPackage(info.packages, quiet);
  for (const wheel of info.wheels) await pyodide.loadPackage(path.join(PYODIDE, wheel), quiet);
  if (imports) {
    await pyodide.loadPackage(info.import_packages, quiet);
    for (const wheel of info.import_wheels) await pyodide.loadPackage(path.join(PYODIDE, wheel), quiet);
  }
  pyodide.FS.mkdirTree("/engine");
  pyodide.unpackArchive(new Uint8Array(readFileSync(path.join(ENGINE, info.engine))), "zip", { extractDir: "/engine" });
  pyodide.runPython(`import sys\nsys.path.insert(0, "/engine")`);
  return { pyodide, manifest: info, bootMs: Math.round(performance.now() - started) };
}

/** Copy files of the repository into the Pyodide file system. */
export function copyIntoPyodide(pyodide, files, target) {
  pyodide.FS.mkdirTree(target);
  for (const file of files) {
    const destination = path.posix.join(target, file.split(path.sep).join("/"));
    pyodide.FS.mkdirTree(path.posix.dirname(destination));
    pyodide.FS.writeFile(destination, new Uint8Array(readFileSync(path.join(REPO, file))));
  }
}

/** The test drivers, scenarios, golden files and example data, under /repo. */
export function copyTestFiles(pyodide) {
  const tests = ["compare.py", "core_driver.py", "scenarios.py", "snapshots.py", "web_driver.py"];
  const golden = readdirSync(path.join(REPO, "tests", "golden")).filter((f) => f.endsWith(".json"));
  const data = readdirSync(REPO).filter((f) => f.endsWith(".csv"));
  copyIntoPyodide(
    pyodide,
    [...tests.map((f) => path.join("tests", f)), ...golden.map((f) => path.join("tests", "golden", f)), ...data],
    "/repo",
  );
  pyodide.runPython(`import os, sys\nsys.path.insert(0, "/repo/tests")\nos.chdir("/repo")`);
}
