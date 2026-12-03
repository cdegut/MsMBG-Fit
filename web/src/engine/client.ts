// The typed client of the engine: what the user interface calls. Every method is
// a call to the Python Engine (msmbg_web/engine.py) in the session worker, except
// the error analysis, which this file spreads over the worker pool.
import { WorkerLink } from "./link";
import { Stopped, WorkerPool, defaultPoolSize } from "./pool";
import type {
  AnalysisProgress,
  Change,
  CurveName,
  Curves,
  EngineState,
  FindingSettings,
  FitLive,
  FitResult,
  FitView,
  PeakShapes,
  FitSettings,
  MatchingSeries,
  MatchingSettings,
  MatchingView,
  Peak,
} from "./protocol";

export interface EngineEvents {
  /** Messages of the core, as the desktop application shows in its message box */
  log?: (text: string) => void;
  /** Steps of the first start */
  bootProgress?: (step: string) => void;
  fitProgress?: (live: FitLive) => void;
}

export interface AnalysisOptions {
  /** Refits per phase; the defaults are in EngineState.analysis_defaults. 0 skips a phase. */
  bootstrap?: number;
  restarts?: number;
  /** Pool size, default defaultPoolSize() */
  workers?: number;
  /** Tasks created at a time, default min(2 x workers, 50) as the desktop application */
  batchSize?: number;
  onProgress?: (progress: AnalysisProgress) => void;
  /** Told when a worker could not start: the analysis goes on with the `workers` left */
  onFewerWorkers?: (workers: number, reason: string) => void;
}

type SeriesChanges = Partial<MatchingSeries>;

export class EngineClient {
  /** Resolves when the engine is started. */
  readonly ready: Promise<{ bootMs: number; pyodide: string }>;
  private readonly session: WorkerLink;
  private readonly pool: WorkerPool;
  private analysisStopped = false;
  private analysisRunning = false;

  /** @param baseUrl URL of the site root, where pyodide/ and engine/ are */
  constructor(
    baseUrl: string = new URL(import.meta.env.BASE_URL, document.baseURI).href,
    private readonly events: EngineEvents = {},
  ) {
    const worker = new Worker(new URL("./session.worker.ts", import.meta.url), { type: "module", name: "msmbg-session" });
    this.session = new WorkerLink(worker, baseUrl, (event, payload) => {
      if (event === "log") this.events.log?.(payload as string);
      else if (event === "boot_progress") this.events.bootProgress?.(payload as string);
      else if (event === "fit_progress") this.events.fitProgress?.(payload as FitLive);
    });
    this.ready = this.session.ready;
    this.pool = new WorkerPool(baseUrl);
  }

  private call<T>(method: string, args: unknown[] = [], transfer: Transferable[] = []): Promise<T> {
    return this.session.call<T>(method, args, transfer);
  }

  // ---- files

  /** Start a session from a CSV or Excel file of two columns. */
  loadTable(data: ArrayBuffer, fileName: string, sheet: string | null = null): Promise<Change> {
    return this.call("load_table", [new Uint8Array(data), fileName, sheet], [data]);
  }

  excelSheets(data: ArrayBuffer): Promise<string[]> {
    return this.call("excel_sheets", [new Uint8Array(data.slice(0))]);
  }

  /** Open a saved session (.msmbg, or .pkl of an earlier version). */
  loadSession(data: ArrayBuffer, fileName = ""): Promise<Change> {
    return this.call("load_session", [new Uint8Array(data), fileName], [data]);
  }

  /** The session as the content of a .msmbg file. */
  saveSession(): Promise<Uint8Array> {
    return this.call("save_session");
  }

  // ---- reading

  state(): Promise<EngineState> {
    return this.call("state");
  }

  curves<N extends CurveName>(names: N[]): Promise<Curves<N>> {
    return this.call("curves", [names]);
  }

  peaks(): Promise<Peak[]> {
    return this.call("peaks");
  }

  matching(): Promise<MatchingView> {
    return this.call("matching");
  }

  fitView(): Promise<FitView> {
    return this.call("fit_view");
  }

  peakShapes(sigmas = 4, points = 200): Promise<PeakShapes> {
    return this.call("peak_shapes", [sigmas, points]);
  }

  // ---- peak finding

  setFinding(changes: Partial<FindingSettings>): Promise<Change> {
    return this.call("set_finding", [changes]);
  }

  optimalSmoothingWindow(): Promise<number> {
    return this.call("optimal_smoothing_window");
  }

  /** A detection width from the 2nd derivative spikes (and how many), null without an estimate. */
  estimateDetectionWidth(): Promise<{ width: number; spikes: number } | null> {
    return this.call("estimate_detection_width");
  }

  detectPeaks(): Promise<Change> {
    return this.call("detect_peaks");
  }

  clearDetectedPeaks(): Promise<Change> {
    return this.call("clear_detected_peaks");
  }

  addUserPeak(position: number): Promise<Change & { peak: number }> {
    return this.call("add_user_peak", [position]);
  }

  movePeak(peak: number, x0: number): Promise<Change> {
    return this.call("move_peak", [peak, x0]);
  }

  setPeakWidth(peak: number, width: number): Promise<Change> {
    return this.call("set_peak_width", [peak, width]);
  }

  deletePeak(peak: number): Promise<Change> {
    return this.call("delete_peak", [peak]);
  }

  togglePeakUse(peak: number): Promise<Change> {
    return this.call("toggle_peak_use", [peak]);
  }

  /** Mark a peak bad or good; null returns it to the automatic rule. */
  setPeakBad(peak: number, bad: boolean | null): Promise<Change> {
    return this.call("set_peak_bad", [peak, bad]);
  }

  // ---- fit

  setFit(changes: Partial<FitSettings>): Promise<Change> {
    return this.call("set_fit", [changes]);
  }

  /**
   * Run the fit to its end. Progress and the live model arrive through the
   * fitProgress event, about every `sliceMs`.
   */
  runFit(sliceMs = 100): Promise<FitResult> {
    return this.call("fit_run", [sliceMs]);
  }

  /** Ask the running fit to stop; runFit then resolves with what was reached. */
  stopFit(): Promise<void> {
    return this.call("fit_stop");
  }

  // ---- error analysis

  /**
   * Bootstrap and random-restart refits of the current fit, on the worker pool.
   * Resolves with the change once the errors are stored in the peaks, or with
   * null when stopAnalysis was called.
   */
  async runErrorAnalysis(options: AnalysisOptions = {}): Promise<Change | null> {
    if (this.analysisRunning) throw new Error("An error analysis is already running");
    this.analysisRunning = true;
    this.analysisStopped = false;
    try {
      const workers = options.workers ?? defaultPoolSize();
      const batchSize = options.batchSize ?? Math.min(workers * 2, 50);
      const context = await this.call<Uint8Array>("analysis_prepare");
      // Resolves with the first worker ready: the others join the analysis later
      await this.pool.prepare(workers, context, options.onFewerWorkers);
      this.checkStopped();

      for (const phase of ["bootstrap", "restarts"] as const) {
        if (options[phase] === 0) continue;
        const info = await this.call<{ label: string; refits: number }>("analysis_begin", [phase, options[phase] ?? null]);
        await this.runPhase(phase, info, batchSize, options.onProgress);
        await this.call("analysis_end");
      }
      return await this.call<Change>("analysis_store");
    } catch (error) {
      await this.call("analysis_cancel").catch(() => {});
      if (error instanceof Stopped || this.analysisStopped) return null;
      throw error;
    } finally {
      this.analysisRunning = false;
    }
  }

  /** Stop the running error analysis: its workers are terminated at once. */
  stopAnalysis(): void {
    if (!this.analysisRunning) return;
    this.analysisStopped = true;
    this.pool.stop();
  }

  private checkStopped() {
    if (this.analysisStopped) throw new Stopped("The analysis was stopped");
  }

  private async runPhase(
    phase: "bootstrap" | "restarts",
    info: { label: string; refits: number },
    batchSize: number,
    onProgress?: (progress: AnalysisProgress) => void,
  ) {
    const started = performance.now();
    const total = info.refits;
    let finished = 0; // refits whose pool task ended
    let recorded = { count: 0, successful: 0, rejected: 0, text: "" };

    const report = (unfinishedInBatch: number) => {
      const elapsedMs = performance.now() - started;
      onProgress?.({
        phase,
        label: info.label,
        done: recorded.count,
        running: Math.min(unfinishedInBatch, this.pool.size),
        total,
        successful: recorded.successful,
        rejected: recorded.rejected,
        elapsedMs,
        remainingMs: finished > 0 ? (elapsedMs / finished) * (total - finished) : null,
        text: recorded.text,
      });
    };

    for (let start = 0; start < total; start += batchSize) {
      this.checkStopped();
      const tasks = await this.call<Uint8Array[]>("analysis_tasks", [start, Math.min(start + batchSize, total)]);
      let unfinished = tasks.length;
      report(unfinished);
      // Results are recorded in the order of the tasks, whatever the order they
      // finish in: the result of an analysis does not depend on timing
      let chain: Promise<unknown> = Promise.resolve();
      const results = tasks.map((task) => {
        const result = this.pool.run(task).then((value) => {
          finished += 1;
          unfinished -= 1;
          report(unfinished);
          return value;
        });
        chain = chain
          .then(() => result)
          .then((value) => this.call<typeof recorded>("analysis_result", [value], [value.buffer as ArrayBuffer]))
          .then((progress) => {
            recorded = progress;
            report(unfinished);
          });
        return result;
      });
      // When the analysis is stopped every task fails: one failure is reported,
      // the others must not surface as unhandled rejections
      const settled = await Promise.allSettled([...results, chain]);
      const failed = settled.find((outcome) => outcome.status === "rejected");
      if (failed) throw (failed as PromiseRejectedResult).reason;
    }
  }

  // ---- matching

  setMatching(changes: Partial<Omit<MatchingSettings, "series">>): Promise<Change> {
    return this.call("set_matching", [changes]);
  }

  setSeries(series: number, changes: SeriesChanges): Promise<Change> {
    return this.call("set_series", [series, changes]);
  }

  refineSeries(series: number): Promise<Change> {
    return this.call("refine_series", [series]);
  }

  /** For tests: seed the random numbers of the session worker. */
  seed(value: number): Promise<void> {
    return this.call("seed", [value]);
  }
}
