// Messages between the page and the engine workers, and the shapes of what the
// Python engine returns (msmbg_web/engine.py). Nothing here computes anything.

export type Resource = "data" | "peaks" | "fit" | "matching" | "settings";

/** Returned by every call that changes the session. */
export interface Change {
  revision: number;
  changed: Resource[];
}

export interface FindingSettings {
  clip_left: number | null;
  clip_right: number | null;
  smoothing_window: number;
  baseline_correction: boolean;
  baseline_window: number;
  detection_threshold: number;
  detection_threshold_x100: boolean;
  detection_width: number;
  detection_distance: number;
  use_2nd_derivative: boolean;
}

export interface FitSettings {
  lorentzian: boolean;
  max_iterations: number;
  theta_threshold: number;
  r2_threshold: number;
  r2_flat_percent: number;
  use_filtered: boolean;
  use_gaussian: boolean;
  use_reduced: boolean;
  accept_only_improving: boolean;
}

export interface MatchingSeries {
  molecular_weight: number;
  charges: number;
  nb_peaks: number;
  compare: boolean;
  compare_set: number;
}

export interface MatchingSettings {
  nb_series: number;
  block_width: number;
  refinement_width: number;
  hide_bad_peaks: boolean;
  series: MatchingSeries[];
}

export interface FitSummary {
  stop_reason: string;
  iterations_done: number;
  max_iterations: number;
  delta_theta: number;
  theta_threshold: number;
  r_squared: number;
  r_squared_threshold: number;
  weighted_rmse: number;
  chi_squared_reduced: number;
  signal_to_noise: number;
  aic: number;
  bic: number;
  residual_autocorr: number;
  time_taken: number;
  r2_flat_gain: number;
  r2_flat_threshold: number;
}

export interface EngineState {
  revision: number;
  file_name: string;
  has_data: boolean;
  points: number;
  original_points: number;
  range: [number, number] | null;
  settings: { finding: FindingSettings; fit: FitSettings; matching: MatchingSettings };
  peak_model: "gaussian" | "lorentzian";
  fit_summary: FitSummary | null;
  fit_stop_text: string;
  fit_running: boolean;
  analysis_running: boolean;
  analysis_defaults: { bootstrap: number; restarts: number };
}

export interface MatchedWith {
  set: number;
  charge: number;
  mw: number;
  ratio: number;
}

/** A peak (msmbg_core.data_structures.peak_params) with its id. */
export interface Peak {
  id: number;
  is_bad: boolean;
  A_init: number;
  x0_init: number;
  width: number;
  A_refined: number;
  x0_refined: number;
  sigma_L: number;
  sigma_R: number;
  se_A: number;
  se_x0: number;
  se_sigma_L: number;
  se_sigma_R: number;
  fitted: boolean;
  integral: number;
  se_integral: number;
  start_end: [number, number];
  regression_fct: [number, number];
  se_base: number;
  do_not_fit: boolean;
  user_added: boolean;
  matched_with: MatchedWith[];
  fit_quality: { snr: number; peak_rmse: number; relative_error: number; r_squared: number };
  marked_bad: boolean | null;
  se_integral_bootstrap: number;
  se_integral_restart: number;
  se_x0_bootstrap: number;
  se_x0_restart: number;
  laplace_se_integral: number;
  laplace_se_x0: number;
  laplace_corr_left: number;
  laplace_corr_right: number;
  laplace_left_peak: number;
  laplace_right_peak: number;
  laplace_area_corr: number;
  laplace_area_peak: number;
  laplace_message: string;
  [other: string]: unknown;
}

export interface MatchingView {
  blocks: {
    peak: number;
    position: number;
    is_bad: boolean;
    matches: MatchedWith[];
    labels: { series: number; charge: number; x: number; y: number; stack: number }[];
  }[];
  lines: { series: number; charge: number; mz: number; height: number; matched: boolean }[];
  quality: Record<string, { peaks: number; rmsd: number; score: number; widths: [number, number] }>;
  modes: Record<string, number | null>;
  /** texts[series][name], names as in the desktop Matching tab */
  texts: Record<string, Record<string, string>>;
  mz_lines: Record<string, [number, number][]>;
  report: Record<
    string,
    {
      molecular_weight: number;
      rows: {
        peak: number;
        charge: number;
        mz: number;
        x0: number;
        base: number;
        integral: number;
        se_integral: number;
      }[];
    }
  >;
}

/** What the Fitting tab shows beyond the peaks (msmbg_core/report.py). */
export interface FitView {
  /** Fitted peaks by increasing apex */
  rows: { id: number; start: number; share: number; flags: [string, string][]; has_error_components: boolean }[];
  residual: { max_pct: number; max_mz: number; max_positive: boolean; unexplained_pct: number } | null;
  /** "": nothing fitted; "done": final errors; "laplace": lower bound only */
  analysis_status: "" | "done" | "laplace";
  high_error_threshold: number;
  convergence_window: number;
  r2_flat_window: number;
}

/** Curves of the fitted peaks: `x` and `y` hold `x.length / ids.length` values per peak. */
export interface PeakShapes {
  ids: Float64Array;
  x: Float64Array;
  y: Float64Array;
}

export type CurveName =
  | "original_x"
  | "original_y"
  | "x"
  | "y"
  | "baseline"
  | "corrected"
  | "smoothed"
  | "smoothed_corrected"
  | "derivative2nd"
  | "model"
  | "residual";

export type Curves<N extends string = CurveName> = Record<N, Float64Array>;

export interface FitProgress {
  iteration: number;
  weighted_rmse: number;
  r_squared: number;
  delta_theta: number;
  r2_flat_gain: number;
  text: string;
}

export interface FitLive {
  progress: FitProgress | null;
  max_iterations: number;
  /** The model of the running fit on its own x, and its residual on the fitted data */
  live: { x: Float64Array; model: Float64Array; data_x: Float64Array; residual: Float64Array };
}

export interface FitResult extends Change {
  done: true;
  succeeded: boolean;
  text: string;
  progress: FitProgress | null;
  max_iterations: number;
}

export interface AnalysisProgress {
  phase: "bootstrap" | "restarts";
  label: string;
  /** Refits of this phase: recorded, running and in total */
  done: number;
  running: number;
  total: number;
  successful: number;
  rejected: number;
  elapsedMs: number;
  /** Estimated time left for this phase, once a refit has finished */
  remainingMs: number | null;
  text: string;
}

// ---- wire format

export interface InitMessage {
  type: "init";
  /** Absolute URL of the site root, where pyodide/ and engine/ are */
  baseUrl: string;
}

export interface CallMessage {
  type: "call";
  id: number;
  method: string;
  args: unknown[];
}

export type ToWorker = InitMessage | CallMessage;

export interface ReadyMessage {
  type: "ready";
  bootMs: number;
  pyodide: string;
}

export interface ResultMessage {
  type: "result";
  id: number;
  ok: true;
  value: unknown;
}

export interface ErrorMessage {
  type: "result";
  id: number;
  ok: false;
  /** user: a refusal with a message for the user; internal: a bug */
  kind: "user" | "internal";
  message: string;
}

export interface EventMessage {
  type: "event";
  event: "log" | "fit_progress" | "boot_progress" | "fatal";
  payload: unknown;
}

export type FromWorker = ReadyMessage | ResultMessage | ErrorMessage | EventMessage;

/** A refusal by the engine, with a message meant for the user. */
export class EngineError extends Error {
  override name = "EngineError";
}
