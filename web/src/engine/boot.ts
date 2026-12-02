// Shared by the session worker and the pool workers: start Pyodide and load the
// engine built by web/scripts/build_engine.py.
import type { PyodideInterface } from "pyodide";
import type { PyCallable, PyProxy, PySequence } from "pyodide/ffi";

interface Manifest {
  pyodide: string;
  packages: string[];
  wheels: string[];
  import_packages: string[];
  import_wheels: string[];
  engine: string;
  engine_sha256: string;
}

export interface Booted {
  pyodide: PyodideInterface;
  manifest: Manifest;
  /** msmbg_web.bridge.call */
  call: PyCallable;
}

const LOAD_ATTEMPTS = 4;

const NON_FINITE: Record<string, number> = { NaN: NaN, Infinity: Infinity, "-Infinity": -Infinity };

/** The engine writes NaN and infinities as these strings (strict JSON). */
export function parseEngineJson(text: string): unknown {
  return JSON.parse(text, (_key, value) =>
    typeof value === "string" && value in NON_FINITE ? NON_FINITE[value] : value,
  );
}

/**
 * @param baseUrl   absolute URL of the site root
 * @param imports   also load what reads data files (pandas): session worker only
 * @param progress  called with a short description of each step
 */
export async function boot(
  baseUrl: string,
  imports: boolean,
  progress: (step: string) => void = () => {},
): Promise<Booted> {
  const pyodideUrl = new URL("pyodide/", baseUrl).href;
  const engineUrl = new URL("engine/", baseUrl).href;

  progress("Loading Python");
  const manifest: Manifest = await (await fetch(engineUrl + "manifest.json", { cache: "no-cache" })).json();
  const { loadPyodide } = (await import(/* @vite-ignore */ pyodideUrl + "pyodide.mjs")) as typeof import("pyodide");
  const pyodide = await loadPyodide({ indexURL: pyodideUrl });
  if (pyodide.version !== manifest.pyodide) {
    throw new Error(`Pyodide ${pyodide.version} loaded, the engine was built for ${manifest.pyodide}`);
  }

  progress("Loading numerical libraries");
  const wanted = [
    ...manifest.packages,
    ...manifest.wheels.map((wheel) => pyodideUrl + wheel),
    ...(imports ? [...manifest.import_packages, ...manifest.import_wheels.map((wheel) => pyodideUrl + wheel)] : []),
  ];
  // loadPackage reports a package it could not load to errorCallback and goes on.
  // A download can fail when several workers start together (Chromium then fails
  // to write its cache), so failed packages are asked again: loaded ones are skipped.
  for (let attempt = 1; ; attempt++) {
    const failures: string[] = [];
    await pyodide.loadPackage(wanted, {
      messageCallback: () => {},
      errorCallback: (message: string) => void failures.push(message),
    });
    if (failures.length === 0) break;
    if (attempt === LOAD_ATTEMPTS) throw new Error(`cannot load the numerical libraries: ${failures.join("; ")}`);
    await new Promise((resolve) => setTimeout(resolve, 300 * attempt));
  }

  progress("Starting the engine");
  // The archive is named after its content, so a new build is never read from cache
  const archive = await fetch(`${engineUrl}${manifest.engine}?v=${manifest.engine_sha256.slice(0, 16)}`);
  if (!archive.ok) throw new Error(`cannot load the engine (${archive.status})`);
  pyodide.FS.mkdirTree("/engine");
  pyodide.unpackArchive(await archive.arrayBuffer(), "zip", { extractDir: "/engine" });
  pyodide.runPython(`import sys\nsys.path.insert(0, "/engine")`);
  const call = pyodide.runPython(`import msmbg_web.bridge\nmsmbg_web.bridge.call`) as PyCallable;
  return { pyodide, manifest, call };
}

/** ArrayBuffers of a result, to transfer them instead of copying. */
export function transferables(value: unknown, found: ArrayBuffer[] = []): ArrayBuffer[] {
  if (ArrayBuffer.isView(value)) {
    if (value.buffer instanceof ArrayBuffer && !found.includes(value.buffer)) found.push(value.buffer);
  } else if (Array.isArray(value)) {
    for (const item of value) transferables(item, found);
  } else if (value !== null && typeof value === "object") {
    for (const item of Object.values(value)) transferables(item, found);
  }
  return found;
}

export type CallOutcome = { ok: true; value: unknown } | { ok: false; message: string };

/** Call a method of a Python object through the bridge and convert its result. */
export function callPython(booted: Booted, target: PyProxy, method: string, args: unknown[]): CallOutcome {
  const outcome = booted.call(target, method, args) as PySequence;
  try {
    const kind = outcome.get(0) as string;
    const payload = outcome.get(1) as unknown;
    if (kind === "error") return { ok: false, message: payload as string };
    if (kind === "json") return { ok: true, value: parseEngineJson(payload as string) };
    const proxy = payload as PyProxy;
    try {
      return { ok: true, value: proxy.toJs({ dict_converter: Object.fromEntries, create_pyproxies: false }) };
    } finally {
      proxy.destroy();
    }
  } finally {
    outcome.destroy();
  }
}
