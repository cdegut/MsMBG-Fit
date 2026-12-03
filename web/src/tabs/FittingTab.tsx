// Fitting and deconvolution: the fit, its stopping criteria and summary, the peak
// table and the error analysis. Carries over modules/fitting/dpg_fitting.py and
// the display part of dpg_callbacks.py.
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Checkbox, NumberInput, Panel } from "../components/controls";
import { MAX_POOL_WORKERS, defaultPoolSize } from "../engine/pool";
import type { FitSettings, FitSummary, FitView, Peak, PeakShapes } from "../engine/protocol";
import { SpectrumPlot, type Line, type Overlay, type SpectrumPlotHandle } from "../plot/SpectrumPlot";
import { act, engine, runErrorAnalysis, runFit, useCurves, useStore } from "../state/store";
import { ERROR_COLORS, ERROR_COLOR_MAX, PLOT, errorColor, quality, withAlpha } from "../theme";

const STOP_REASON_SHORT: Record<string, string> = {
  max_iter: "iteration limit (not converged)",
  theta: "parameters stable",
  r2: "R²",
  flat: "R² flat",
  user: "user",
};

function stopReasonShort(reason: string): string {
  return STOP_REASON_SHORT[reason] ?? reason.split("+").map((name) => STOP_REASON_SHORT[name] ?? name).join(" + ");
}

const LAPLACE_ONLY =
  "Laplace only (white noise, a lower bound: usually 2-3x too small because neighbouring points of the residual are correlated). " +
  "Run the final error analysis: its bootstrap uses correlated noise and it includes random restarts.";

function withSe(value: number, se: number, digits = 2): string {
  return value.toFixed(digits) + (se > 0 ? ` ± ${se.toFixed(digits)}` : "");
}

function breakdown(total: number, bootstrap: number, laplace: number, restart: number, show: (value: number) => string): string {
  const part = (value: number) => (value > 0 ? show(value) : "n/a");
  return `± ${show(total)} = max(bootstrap ${part(bootstrap)}, Laplace ${part(laplace)}, restarts ${part(restart)})`;
}

type SortKey = "good" | "peak" | "apex" | "start" | "sigma_L" | "sigma_R" | "integral" | "share" | "rel_error" | "snr" | "area_corr";

const COLUMNS: [string, SortKey | null][] = [
  ["", null],
  ["Good", "good"],
  ["Peak", "peak"],
  ["Apex m/z", "apex"],
  ["Start m/z", "start"],
  ["Sigma L", "sigma_L"],
  ["Sigma R", "sigma_R"],
  ["Integral", "integral"],
  ["Share %", "share"],
  ["Rel. error", "rel_error"],
  ["SNR", "snr"],
  ["Area corr. L / R", "area_corr"],
  ["Flags", null],
];

function useFitView(): FitView | null {
  const [view, setView] = useState<FitView | null>(null);
  const revision = useStore((store) => `${store.revisions.peaks}.${store.revisions.fit}.${store.revisions.data}`);
  useEffect(() => {
    let current = true;
    engine.fitView().then((loaded) => current && setView(loaded), () => {});
    return () => {
      current = false;
    };
  }, [revision]);
  return view;
}

function usePeakShapes(): PeakShapes | null {
  const [shapes, setShapes] = useState<PeakShapes | null>(null);
  const revision = useStore((store) => `${store.revisions.peaks}.${store.revisions.fit}.${store.revisions.data}`);
  useEffect(() => {
    let current = true;
    engine.peakShapes(4, 200).then((loaded) => current && setShapes(loaded), () => {});
    return () => {
      current = false;
    };
  }, [revision]);
  return shapes;
}

function Criterion({ label, title, hit, warn, status, children }: { label: string; title?: string; hit: boolean; warn?: boolean; status: string; children: ReactNode }) {
  const tone = hit ? (warn ? "warn" : "good") : "";
  return (
    <tr>
      <td className={tone} title={title}>
        {label}
      </td>
      <td>{children}</td>
      <td className={tone || "hint"}>{hit ? `>> ${status}  <- stopped the fit` : status}</td>
    </tr>
  );
}

function StopCriteria({ fit, summary, view, busy }: { fit: FitSettings; summary: FitSummary | null; view: FitView | null; busy: boolean }) {
  const set = (changes: Partial<FitSettings>) => act(() => engine.setFit(changes));
  const window = view?.convergence_window ?? 50;
  const flatWindow = view?.r2_flat_window ?? 50;
  const criteria = summary ? summary.stop_reason.split("+") : [];
  let label = `Stop at: ${fit.max_iterations} it. | moves < ${fit.theta_threshold} SE / ${window} it. | R² > ${fit.r2_threshold}`;
  if (fit.r2_flat_percent > 0) label += ` | R² gain < ${fit.r2_flat_percent} % / ${flatWindow} it.`;
  if (summary) label += `  ->  stopped by ${stopReasonShort(summary.stop_reason)}`;
  return (
    <details className="criteria">
      <summary>{label}</summary>
      <table>
        <tbody>
          <Criterion
            label="Max iterations:"
            hit={summary?.stop_reason === "max_iter"}
            warn
            status={summary ? `used ${summary.iterations_done} / ${summary.max_iterations}` : ""}
          >
            <NumberInput testid="max-iterations" value={fit.max_iterations} integer min={50} max={5000} step={1} disabled={busy} onCommit={(value) => set({ max_iterations: value })} />
          </Criterion>
          <Criterion
            label={`OR moves below (error bars / ${window} it.):`}
            title={`Converged when the parameters averaged over the last ${window} iterations differ from the average over the ${window} before by less than this fraction of their Laplace error bar, for every peak's integral, apex and widths.`}
            hit={criteria.includes("theta")}
            status={summary ? (Number.isFinite(summary.delta_theta) ? `largest move: ${summary.delta_theta.toFixed(2)} error bars` : "largest move: not measured yet") : ""}
          >
            <NumberInput testid="theta-threshold" value={fit.theta_threshold} min={0.01} step={0.05} disabled={busy} onCommit={(value) => set({ theta_threshold: value })} />
          </Criterion>
          <Criterion label="OR R² above:" hit={criteria.includes("r2")} status={summary ? `last R²: ${summary.r_squared.toFixed(4)}` : ""}>
            <NumberInput testid="r2-threshold" value={fit.r2_threshold} min={0.8} max={1} step={0.001} disabled={busy} onCommit={(value) => set({ r2_threshold: value })} />
          </Criterion>
          <Criterion
            label={`OR R² flat (residual gain % / ${flatWindow} it.):`}
            title={`Converged when the tangent of the R² evolution is flat: at the slope of log(1 - R²) over the last ${flatWindow} iterations, the unexplained part of the data would shrink by less than this percentage in ${flatWindow} more iterations. Also used by the error analysis refits. 0 disables it.`}
            hit={criteria.includes("flat")}
            status={summary ? (Number.isFinite(summary.r2_flat_gain) ? `last gain: ${(100 * summary.r2_flat_gain).toPrecision(3)} % / ${flatWindow} it.` : "last gain: not measured yet") : ""}
          >
            <NumberInput testid="r2-flat" value={fit.r2_flat_percent} min={0} step={0.05} disabled={busy} onCommit={(value) => set({ r2_flat_percent: value })} />
          </Criterion>
        </tbody>
      </table>
    </details>
  );
}

function FitSummaryLine({ summary, view }: { summary: FitSummary | null; view: FitView | null }) {
  const metrics = view?.residual;
  return (
    <div className="row fit-summary" data-testid="fit-summary">
      {metrics && (
        <>
          <span
            className={quality(metrics.max_pct, 5, 10, false)}
            title={
              "Largest local residual, relative to the highest data point. " +
              (metrics.max_positive ? "Data above the model: signal not explained by any peak (missing species?)" : "Model above the data: a peak is too large or too wide")
            }
          >
            Max residual {metrics.max_pct.toFixed(1)}% of base peak @ {metrics.max_mz.toFixed(0)} m/z
          </span>
          <span className={quality(metrics.unexplained_pct, 5, 10, false)} title="Positive residual area (data above the model) as a fraction of the total signal">
            Unexplained signal {metrics.unexplained_pct.toFixed(1)}%
          </span>
        </>
      )}
      {summary === null ? (
        <span className="hint">No other fit statistics for this session yet.</span>
      ) : (
        <>
          <span className={quality(summary.r_squared, summary.r_squared_threshold, 0.95)} title="Global coefficient of determination">
            R² {summary.r_squared.toFixed(4)}
          </span>
          <span title="RMSE with 5x weight on peak regions (used for convergence)">wRMSE {summary.weighted_rmse.toPrecision(4)}</span>
          <span title="Reduced chi-squared, noise estimated from baseline regions. ~1 means residuals are at noise level">X²r {summary.chi_squared_reduced.toFixed(3)}</span>
          <span title="Mean signal / noise std">SNR {summary.signal_to_noise.toFixed(1)}</span>
          <span title="Akaike information criterion (lower is better, compare fits of the same data)">AIC {summary.aic.toFixed(0)}</span>
          <span title="Bayesian information criterion (lower is better, compare fits of the same data)">BIC {summary.bic.toFixed(0)}</span>
          <span className="hint">
            {summary.iterations_done} it. in {summary.time_taken.toFixed(1)}s
          </span>
        </>
      )}
    </div>
  );
}

interface TableProps {
  peaks: Peak[];
  view: FitView | null;
  busy: boolean;
  onZoom: (peak: Peak) => void;
}

function PeakTable({ peaks, view, busy, onZoom }: TableProps) {
  const [sort, setSort] = useState<{ key: SortKey; ascending: boolean }>({ key: "apex", ascending: true });
  const byId = new Map(peaks.map((peak) => [peak.id, peak]));
  const rows = (view?.rows ?? []).flatMap((row) => {
    const peak = byId.get(row.id);
    return peak && peak.fitted ? [{ row, peak }] : [];
  });
  const value = ({ row, peak }: (typeof rows)[number]): number =>
    ({
      good: peak.is_bad ? 0 : 1,
      peak: peak.id,
      apex: peak.x0_refined,
      start: row.start,
      sigma_L: peak.sigma_L,
      sigma_R: peak.sigma_R,
      integral: peak.integral,
      share: row.share,
      rel_error: peak.fit_quality.relative_error,
      snr: Number.isFinite(peak.fit_quality.snr) ? peak.fit_quality.snr : 1e12,
      area_corr: peak.laplace_area_corr,
    })[sort.key];
  rows.sort((a, b) => (sort.ascending ? value(a) - value(b) : value(b) - value(a)));

  return (
    <div className="table-wrap">
      <table data-testid="peak-table">
        <thead>
          <tr>
            {COLUMNS.map(([label, key]) => (
              <th
                key={label}
                className={key ? "sortable" : undefined}
                onClick={key ? () => setSort({ key, ascending: sort.key === key ? !sort.ascending : true }) : undefined}
              >
                {label}
                {key && sort.key === key ? (sort.ascending ? " ▲" : " ▼") : ""}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map(({ row, peak }) => {
            const q = peak.fit_quality;
            const sePct = peak.se_integral > 0 && peak.integral > 0 ? (peak.se_integral / peak.integral) * 100 : null;
            const sides: [string, number, number][] = [
              ["left", peak.laplace_left_peak, peak.laplace_corr_left],
              ["right", peak.laplace_right_peak, peak.laplace_corr_right],
            ];
            return (
              <tr key={peak.id} className={peak.is_bad ? "bad-peak" : undefined}>
                <td>
                  <button className="swatch" style={{ background: errorColor(q.relative_error) }} title="Zoom to this peak" onClick={() => onZoom(peak)} />
                </td>
                <td>
                  <input
                    type="checkbox"
                    checked={!peak.is_bad}
                    disabled={busy}
                    title={`Good peak: used in matching (series assignment, integral ratios). Unticked (bad) peaks are hidden there when 'Hide bad peaks' is on. Unticked by default when the relative error is above ${view?.high_error_threshold ?? 0.15}; your choice is kept until the next fit.`}
                    onChange={(event) => void act(() => engine.setPeakBad(peak.id, !event.target.checked))}
                  />
                </td>
                <td>
                  <button className={`link ${peak.is_bad ? "bad" : "good"}`} onClick={() => onZoom(peak)}>
                    Peak {peak.id}
                  </button>
                </td>
                <td title={row.has_error_components ? breakdown(peak.se_x0, peak.se_x0_bootstrap, peak.laplace_se_x0, peak.se_x0_restart, (v) => `${v.toFixed(2)} m/z`) : LAPLACE_ONLY}>
                  {withSe(peak.x0_refined, peak.se_x0)}
                </td>
                <td>{withSe(row.start, peak.se_base)}</td>
                <td>{withSe(peak.sigma_L, peak.se_sigma_L)}</td>
                <td>{withSe(peak.sigma_R, peak.se_sigma_R)}</td>
                {sePct === null ? (
                  <td>{peak.integral.toFixed(0)}</td>
                ) : (
                  <td
                    className={quality(sePct, 5, 15, false)}
                    title={
                      row.has_error_components
                        ? breakdown(peak.se_integral, peak.se_integral_bootstrap, peak.laplace_se_integral * peak.integral, peak.se_integral_restart, (v) => `${((v / peak.integral) * 100).toFixed(1)}%`)
                        : LAPLACE_ONLY
                    }
                  >
                    {peak.integral.toFixed(0)} ± {sePct.toFixed(1)}%
                  </td>
                )}
                <td>{row.share.toFixed(1)}</td>
                <td className={quality(q.relative_error, 0.05, 0.15, false)}>{q.relative_error.toFixed(4)}</td>
                <td className={quality(q.snr, 10, 3)}>{q.snr.toFixed(1)}</td>
                {peak.laplace_se_integral >= 0 ? (
                  <td
                    className={quality(Math.max(0, -peak.laplace_area_corr), 0.5, 0.8, false)}
                    title={
                      "Correlation of this integral with the integrals of its m/z neighbours:\n" +
                      sides.filter(([, other]) => other >= 0).map(([side, other, r]) => `  ${side}: Peak ${other}, r = ${r >= 0 ? "+" : ""}${r.toFixed(2)}`).join("\n") +
                      "\nClose to -1: the data cannot tell how area is split between the two peaks"
                    }
                  >
                    {sides.map(([, other, r]) => (other >= 0 ? `${r >= 0 ? "+" : ""}${r.toFixed(2)}` : "-")).join(" / ")}
                  </td>
                ) : (
                  <td className="hint" title="Run the Laplace error analysis">
                    -
                  </td>
                )}
                {row.flags.length ? (
                  <td className="warn flags" title={row.flags.map(([label, why]) => `${label}: ${why}`).join("\n")}>
                    {row.flags.map(([label]) => label).join(", ")}
                  </td>
                ) : (
                  <td className="good flags">ok</td>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
      {rows.length === 0 && <p className="hint">No fitted peak yet.</p>}
    </div>
  );
}

function ColorScale() {
  return (
    <div className="color-scale" title="Peak colour = relative error (same as the plot)">
      <span>{ERROR_COLOR_MAX.toFixed(2)}</span>
      <div style={{ background: `linear-gradient(to top, ${ERROR_COLORS.join(", ")})` }} />
      <span>0.00</span>
      <small>Rel. error</small>
    </div>
  );
}

export function FittingTab() {
  const state = useStore((store) => store.state)!;
  const peaks = useStore((store) => store.peaks);
  const job = useStore((store) => store.job);
  const fitLive = useStore((store) => store.fitLive);
  const poolSize = useStore((store) => store.poolSize);
  const set = useStore((store) => store.set);
  const busy = job !== null;
  const fit = state.settings.fit;
  const summary = state.fit_summary;
  const [showResidual, setShowResidual] = useState(true); // as the desktop application
  const [showProjection, setShowProjection] = useState(false);
  const [showInitial, setShowInitial] = useState(false);
  const [showOptions, setShowOptions] = useState(false);
  const plot = useRef<SpectrumPlotHandle>(null);
  const view = useFitView();
  const shapes = usePeakShapes();
  const curves = useCurves(["x", "corrected", "model", "residual"], ["data", "fit", "peaks"]);
  const setFit = (changes: Partial<FitSettings>) => act(() => engine.setFit(changes));
  const hasFit = peaks.some((peak) => peak.fitted);
  const fitting = job?.kind === "fit";

  const lines = useMemo<Line[]>(() => {
    if (!curves) return [];
    const out: Line[] = [{ label: "Corrected Data Series", y: curves.corrected, color: PLOT.data }];
    if (hasFit && !fitting) out.push({ label: "MBG", y: curves.model, color: PLOT.model, width: 1.5 });
    if (showResidual && hasFit && !fitting) out.push({ label: "Residual", y: curves.residual, color: PLOT.residual });
    return out;
  }, [curves, showResidual, hasFit, fitting]);

  const overlays = useMemo<Overlay[]>(() => {
    const out: Overlay[] = [];
    if (fitting) {
      // The model of the running fit, on its own x
      if (fitLive && showResidual) out.push({ type: "shape", x: fitLive.live.data_x, y: fitLive.live.residual, stroke: PLOT.residual, width: 1 });
      if (fitLive) out.push({ type: "shape", x: fitLive.live.x, y: fitLive.live.model, stroke: PLOT.model, width: 1.5 });
      return out;
    }
    const byId = new Map(peaks.map((peak) => [peak.id, peak]));
    if (shapes && shapes.ids.length > 0) {
      const points = shapes.x.length / shapes.ids.length;
      shapes.ids.forEach((id, i) => {
        const peak = byId.get(id);
        if (!peak) return;
        const color = errorColor(peak.fit_quality.relative_error);
        out.push({
          type: "shape",
          x: shapes.x.subarray(i * points, (i + 1) * points),
          y: shapes.y.subarray(i * points, (i + 1) * points),
          stroke: color,
          fill: withAlpha(color, 0.4),
          width: 2,
        });
        out.push({ type: "label", x: peak.x0_refined, y: peak.A_refined, text: `Peak ${id}`, color: peak.is_bad ? PLOT.bad : PLOT.good, dx: -18, dy: -12 });
      });
    }
    if (showProjection) {
      for (const peak of peaks) {
        if (!peak.fitted || peak.regression_fct[0] === 0) continue;
        const [slope, intercept] = peak.regression_fct;
        const zero = -intercept / slope;
        const x1 = zero + peak.sigma_L * 5;
        out.push({ type: "shape", x: [zero, x1], y: [0, slope * x1 + intercept], stroke: "rgb(246, 32, 24)", width: 1.5 });
      }
    }
    if (showInitial) {
      for (const peak of peaks) {
        if (peak.do_not_fit) continue;
        out.push({ type: "vline", x: peak.x0_init, y0: 0, y1: peak.A_init, color: PLOT.peak, dash: [4, 3] });
      }
    }
    return out;
  }, [peaks, shapes, showProjection, showInitial, showResidual, fitting, fitLive]);

  const zoom = (peak: Peak) => plot.current?.zoom([peak.x0_refined - 6 * peak.sigma_L, peak.x0_refined + 6 * peak.sigma_R]);
  const status = view?.analysis_status ?? "";
  const defaults = state.analysis_defaults;

  return (
    <div>
      <Panel className="plot-panel">
        <SpectrumPlot ref={plot} x={curves?.x ?? []} lines={lines} overlays={overlays} height={460} yLabel="Intensity" />
      </Panel>

      <div className="panels">
        <Panel>
          <div className="stack">
            <div className="row">
              <Checkbox label="Show residual" checked={showResidual} onChange={setShowResidual} />
              <Checkbox label="Show baseline projections" checked={showProjection} onChange={setShowProjection} />
              <Checkbox label="Show initial peaks" checked={showInitial} onChange={setShowInitial} />
              <button onClick={() => plot.current?.zoom(null)}>Reset zoom</button>
            </div>
            <div className="row">
              <button className="primary" data-testid="start-fit" disabled={busy} onClick={() => void runFit()}>
                Start Multi Bi Gaussian Deconvolution
              </button>
              <button onClick={() => setShowOptions(!showOptions)}>Fit options...</button>
              {state.fit_stop_text && !busy && (
                <span data-testid="fit-status" className={summary?.stop_reason === "max_iter" ? "warn" : summary?.stop_reason === "user" ? "hint" : "good"}>
                  {state.fit_stop_text}
                </span>
              )}
            </div>
            {showOptions && (
              <div className="stack options">
                <strong>Peak model</strong>
                <Checkbox label="Use Symmetric Gaussian" checked={fit.use_gaussian} disabled={busy} onChange={(checked) => setFit({ use_gaussian: checked })} />
                <Checkbox label="Use Lorentzian Peak Model" checked={fit.lorentzian} disabled={busy} onChange={(checked) => setFit({ lorentzian: checked })} />
                <strong>Fitting</strong>
                <Checkbox label="Fit on filtered data" checked={fit.use_filtered} disabled={busy} onChange={(checked) => setFit({ use_filtered: checked })} />
                <Checkbox label="Reduce width variance" checked={fit.use_reduced} disabled={busy} onChange={(checked) => setFit({ use_reduced: checked })} />
                <Checkbox
                  label="Accept only improving steps"
                  checked={fit.accept_only_improving}
                  disabled={busy}
                  title="A peak's update is kept only if it lowers the residual over the peak's region (+-3 sigma, including the overlap with its neighbours); otherwise 1/2, 1/4, 1/8 of the step are tried, then the old values are kept. Every accepted step is then an improvement, but steps of the width regularisation that cost fit quality are rejected too, and each iteration is slower. Also used by the error analysis refits."
                  onChange={(checked) => setFit({ accept_only_improving: checked })}
                />
              </div>
            )}
            <StopCriteria fit={fit} summary={summary} view={view} busy={busy} />
            <div className="row">
              <button
                className="primary"
                data-testid="start-analysis"
                disabled={busy || !hasFit}
                title={`Parametric bootstrap (${defaults.bootstrap} resamples) and random restarts (${defaults.restarts} refits from randomised starts, several minutes). Every refit stops with the same convergence test as the fit. Gives the final ± on integrals and positions: the largest of bootstrap, Laplace and restarts.`}
                onClick={() => void runErrorAnalysis()}
              >
                Final error analysis (bootstrap)
              </button>
              <label className="field" title={`Each worker runs one refit at a time and needs about 200 MB of memory. Automatic: ${defaultPoolSize()}.`}>
                Workers:
                <select value={poolSize ?? 0} disabled={busy} onChange={(event) => set({ poolSize: Number(event.target.value) || null })}>
                  <option value={0}>auto ({defaultPoolSize()})</option>
                  {Array.from({ length: Math.max(MAX_POOL_WORKERS, navigator.hardwareConcurrency || 1) }, (_, i) => i + 1).map((n) => (
                    <option key={n} value={n}>
                      {n}
                    </option>
                  ))}
                </select>
              </label>
              <span data-testid="analysis-status" className={status === "done" ? "good" : status === "laplace" ? "warn" : ""}>
                {status === "done" ? "Done: table ± are the final errors." : status === "laplace" ? "Not run for this fit: ± are Laplace only (lower bound). Required before publishing the data." : ""}
              </span>
            </div>
          </div>
        </Panel>
      </div>

      <Panel className="fit-results">
        <FitSummaryLine summary={summary} view={view} />
        <div className="table-with-scale">
          <PeakTable peaks={peaks} view={view} busy={busy} onZoom={zoom} />
          <ColorScale />
        </div>
        <p className="hint">
          Peak colour = relative error (same as the plot). Green/orange/red = good/check/poor. Click a peak to zoom on it, double-click the plot to reset. ± = Laplace error right
          after a fit (white noise, lower bound), final error after the bootstrap analysis. Area corr. L / R = integral correlation with the left / right neighbour (near -1: area
          split undetermined). Hover cells and Flags for details.
        </p>
      </Panel>
    </div>
  );
}
