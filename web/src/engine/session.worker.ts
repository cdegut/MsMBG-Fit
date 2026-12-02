/// <reference lib="webworker" />
// The session worker: holds the Python Engine (one session) and answers calls.
// The fit runs here as a loop that gives control back between slices, so that a
// Stop request is received while it runs.
import type { PyCallable, PyProxy } from "pyodide/ffi";
import { boot, callPython, transferables, type Booted } from "./boot";
import type { CallMessage, FromWorker, ToWorker } from "./protocol";

declare const self: DedicatedWorkerGlobalScope;

let booted: Booted | null = null;
let engine: PyProxy | null = null;

function post(message: FromWorker, transfer: Transferable[] = []) {
  self.postMessage(message, transfer);
}

function event(name: "log" | "fit_progress" | "boot_progress" | "fatal", payload: unknown, transfer: Transferable[] = []) {
  post({ type: "event", event: name, payload }, transfer);
}

function invoke(method: string, args: unknown[] = []) {
  return callPython(booted!, engine!, method, args);
}

const nextTask = () => new Promise<void>((resolve) => setTimeout(resolve, 0));

/** Run a whole fit, posting progress and the live model after each slice. */
async function runFit(message: CallMessage) {
  const budgetMs = (message.args[0] as number | undefined) ?? 100;
  const started = invoke("fit_start");
  if (!started.ok) return post({ type: "result", id: message.id, ok: false, kind: "user", message: started.message });
  for (;;) {
    const step = invoke("fit_step", [budgetMs]);
    if (!step.ok) throw new Error(step.message);
    const value = step.value as { done: boolean; progress: unknown; max_iterations: number };
    if (value.done) return post({ type: "result", id: message.id, ok: true, value });
    const live = invoke("fit_live");
    if (live.ok) {
      event(
        "fit_progress",
        { progress: value.progress, max_iterations: value.max_iterations, live: live.value },
        transferables(live.value),
      );
    }
    await nextTask(); // a pending fit_stop message is handled here
  }
}

async function handle(message: ToWorker) {
  if (message.type === "init") {
    const started = performance.now();
    booted = await boot(message.baseUrl, true, (step) => event("boot_progress", step));
    const pyodide = booted.pyodide;
    engine = pyodide.runPython(`import msmbg_web\nmsmbg_web.Engine()`) as PyProxy;
    const forward = pyodide.runPython(`msmbg_web.bridge.forward_log`) as PyCallable;
    forward((text: string) => event("log", text));
    forward.destroy();
    return post({ type: "ready", bootMs: Math.round(performance.now() - started), pyodide: pyodide.version });
  }
  if (!booted || !engine) throw new Error("the engine is not started");
  if (message.method === "fit_run") return runFit(message);
  const outcome = invoke(message.method, message.args);
  if (!outcome.ok) return post({ type: "result", id: message.id, ok: false, kind: "user", message: outcome.message });
  post({ type: "result", id: message.id, ok: true, value: outcome.value }, transferables(outcome.value));
}

self.onmessage = (received: MessageEvent<ToWorker>) => {
  const message = received.data;
  handle(message).catch((error: unknown) => {
    const text = error instanceof Error ? error.message : String(error);
    if (message.type === "call") post({ type: "result", id: message.id, ok: false, kind: "internal", message: text });
    else event("fatal", text);
  });
};
