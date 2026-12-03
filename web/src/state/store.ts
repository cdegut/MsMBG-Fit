// The state of the page. The session itself lives in the engine worker: this
// store holds the last copy of what the engine returned, and what is only display.
import { useEffect, useState } from "react";
import { create } from "zustand";
import { EngineClient } from "../engine/client";
import {
  EngineError,
  type AnalysisProgress,
  type Change,
  type CurveName,
  type Curves,
  type EngineState,
  type FitLive,
  type MatchingView,
  type Peak,
  type Resource,
} from "../engine/protocol";

export type TabName = "home" | "finding" | "fitting" | "matching";

export interface Job {
  kind: "fit" | "analysis" | "busy";
  title: string;
  text: string;
  /** 0 to 1, null when unknown */
  fraction: number | null;
  stop?: () => void;
}

interface Store {
  boot: { status: "starting" | "ready" | "failed"; step: string };
  state: EngineState | null;
  peaks: Peak[];
  matching: MatchingView | null;
  /** Bumped when a resource changes in the engine: curves are fetched again */
  revisions: Record<Resource, number>;
  log: string[];
  job: Job | null;
  /** The last refusal of the engine, shown until dismissed */
  error: string | null;
  tab: TabName;
  fitLive: FitLive | null;
  analysis: AnalysisProgress | null;
  /** Number of pool workers for the error analysis; null = automatic */
  poolSize: number | null;
  set: (partial: Partial<Store>) => void;
}

export const useStore = create<Store>((set) => ({
  boot: { status: "starting", step: "Starting" },
  state: null,
  peaks: [],
  matching: null,
  revisions: { data: 0, peaks: 0, fit: 0, matching: 0, settings: 0 },
  log: [],
  job: null,
  error: null,
  tab: "home",
  fitLive: null,
  analysis: null,
  poolSize: null,
  set,
}));

const MAX_LOG_LINES = 500;

export function log(text: string) {
  useStore.setState((store) => ({ log: [...store.log, text].slice(-MAX_LOG_LINES) }));
}

export const engine = new EngineClient(undefined, {
  log,
  bootProgress: (step) => useStore.setState({ boot: { status: "starting", step } }),
  fitProgress: (fitLive) => {
    useStore.setState((store) => ({
      fitLive,
      job:
        store.job?.kind === "fit"
          ? {
              ...store.job,
              text: fitLive.progress?.text ?? "",
              fraction: fitLive.progress ? fitLive.progress.iteration / Math.max(fitLive.max_iterations, 1) : null,
            }
          : store.job,
    }));
  },
});

engine.ready.then(
  async ({ bootMs, pyodide }) => {
    log(`Engine ready in ${(bootMs / 1000).toFixed(1)} s (Pyodide ${pyodide})`);
    useStore.setState({ boot: { status: "ready", step: "" }, state: await engine.state() });
  },
  (error: Error) => useStore.setState({ boot: { status: "failed", step: error.message } }),
);

/** Fetch again what a call changed. */
export async function applyChange(change: Change): Promise<void> {
  const changed = new Set(change.changed);
  const [state, peaks, matching] = await Promise.all([
    engine.state(),
    changed.has("peaks") ? engine.peaks() : null,
    changed.has("matching") ? engine.matching() : null,
  ]);
  useStore.setState((store) => {
    const revisions = { ...store.revisions };
    for (const resource of change.changed) revisions[resource] = change.revision;
    return { state, revisions, ...(peaks ? { peaks } : {}), ...(matching ? { matching } : {}) };
  });
}

/**
 * Run an engine call from the interface: apply the change it returns, and show a
 * refusal of the engine (EngineError) to the user instead of throwing.
 */
export async function act<T>(call: () => Promise<T>): Promise<T | undefined> {
  try {
    const result = await call();
    if (result && typeof result === "object" && "changed" in result && "revision" in result) {
      await applyChange(result as unknown as Change);
    }
    return result;
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    log(error instanceof EngineError ? message : `Error: ${message}`);
    useStore.setState({ error: message });
    return undefined;
  }
}

/**
 * Changes of settings that arrive faster than the engine applies them (a slider
 * being dragged): one call runs at a time, and the changes that arrive meanwhile
 * are merged into the next one. The promise resolves once all of them are applied.
 */
export function merged<T extends object>(call: (changes: Partial<T>) => Promise<unknown>) {
  let waiting: Partial<T> | null = null;
  let draining: Promise<void> | null = null;
  const drain = async () => {
    while (waiting) {
      const next = waiting;
      waiting = null;
      await call(next);
    }
  };
  return (changes: Partial<T>): Promise<void> => {
    waiting = { ...waiting, ...changes };
    draining ??= drain().finally(() => (draining = null));
    return draining;
  };
}

/**
 * Curves of the engine, fetched again when one of `resources` changes. Returns the
 * previous curves while new ones load, null before the first load.
 */
export function useCurves<N extends CurveName>(names: N[], resources: Resource[], enabled = true): Curves<N> | null {
  const [curves, setCurves] = useState<Curves<N> | null>(null);
  const revision = useStore((store) => resources.map((resource) => store.revisions[resource]).join("."));
  const key = names.join(",");
  useEffect(() => {
    if (!enabled) return;
    let current = true;
    engine.curves(names).then(
      (loaded) => current && setCurves(loaded),
      (error: unknown) => {
        if (!current) return;
        setCurves(null);
        // A refusal (data that cannot be smoothed, for example) is shown once
        if (error instanceof EngineError && useStore.getState().error !== error.message) {
          log(error.message);
          useStore.setState({ error: error.message });
        }
      },
    );
    return () => {
      current = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, revision, enabled]);
  return enabled ? curves : null;
}

export async function runFit(): Promise<void> {
  useStore.setState({
    fitLive: null,
    job: { kind: "fit", title: "Fitting", text: "Starting", fraction: 0, stop: () => void engine.stopFit() },
  });
  try {
    const result = await act(() => engine.runFit());
    if (result) log(result.text || (result.succeeded ? "Fit done" : "The fit did not run"));
  } finally {
    useStore.setState({ job: null, fitLive: null });
  }
}

function duration(ms: number): string {
  const seconds = Math.round(ms / 1000);
  return `${Math.floor(seconds / 60)} min ${String(seconds % 60).padStart(2, "0")} s`;
}

export async function runErrorAnalysis(bootstrap?: number, restarts?: number): Promise<void> {
  const workers = useStore.getState().poolSize ?? undefined;
  useStore.setState({
    analysis: null,
    job: { kind: "analysis", title: "Error analysis", text: "Starting the workers", fraction: null, stop: () => engine.stopAnalysis() },
  });
  try {
    const change = await act(() =>
      engine.runErrorAnalysis({
        bootstrap,
        restarts,
        workers,
        onFewerWorkers: (count, reason) => log(`A worker could not start (${reason.split("\n")[0].slice(0, 200)}): going on with ${count}.`),
        onProgress: (progress) => {
          const left = progress.remainingMs === null ? "" : `, about ${duration(progress.remainingMs)} left`;
          useStore.setState((store) => ({
            analysis: progress,
            job: store.job && {
              ...store.job,
              title: progress.label,
              // The text of the engine ("Bootstrap: n/N (x converged, y rejected)"), then the timing
              text: `${progress.text ? `${progress.text} - ` : ""}${progress.done}/${progress.total} done, ${progress.running} running, ${duration(progress.elapsedMs)}${left}`,
              fraction: progress.done / Math.max(progress.total, 1),
            },
          }));
        },
      }),
    );
    if (change === null) log("Error analysis stopped: previous errors kept.");
    else if (change) log("Error analysis done: table ± are the final errors.");
  } finally {
    useStore.setState({ job: null });
  }
}

/** Offer bytes or text as a file download. */
export function download(content: Uint8Array | string, fileName: string, type = "application/octet-stream") {
  const url = URL.createObjectURL(new Blob([content as BlobPart], { type }));
  const link = document.createElement("a");
  link.href = url;
  link.download = fileName;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
