/// <reference lib="webworker" />
// A pool worker: runs refits of the error analysis (msmbg_web.pool). It does not
// load pandas and holds no session.
import type { PyProxy } from "pyodide/ffi";
import { boot, callPython, transferables, type Booted } from "./boot";
import type { FromWorker, ToWorker } from "./protocol";

declare const self: DedicatedWorkerGlobalScope;

/** Python starts in a few seconds from files the browser already holds */
const BOOT_TIMEOUT_MS = 120_000;

let booted: Booted | null = null;
let pool: PyProxy | null = null;

function post(message: FromWorker, transfer: Transferable[] = []) {
  self.postMessage(message, transfer);
}

async function handle(message: ToWorker) {
  if (message.type === "init") {
    const started = performance.now();
    booted = await boot(message.baseUrl, false, undefined, BOOT_TIMEOUT_MS);
    pool = booted.pyodide.runPython(`import msmbg_web.pool\nmsmbg_web.pool`) as PyProxy;
    return post({ type: "ready", bootMs: Math.round(performance.now() - started), pyodide: booted.pyodide.version });
  }
  if (!booted || !pool) throw new Error("the pool worker is not started");
  const outcome = callPython(booted, pool, message.method, message.args);
  if (!outcome.ok) return post({ type: "result", id: message.id, ok: false, kind: "user", message: outcome.message });
  post({ type: "result", id: message.id, ok: true, value: outcome.value }, transferables(outcome.value));
}

self.onmessage = (received: MessageEvent<ToWorker>) => {
  const message = received.data;
  handle(message).catch((error: unknown) => {
    const text = error instanceof Error ? error.message : String(error);
    if (message.type === "call") post({ type: "result", id: message.id, ok: false, kind: "internal", message: text });
    else post({ type: "event", event: "fatal", payload: text });
  });
};
