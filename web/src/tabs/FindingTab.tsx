// Peak Finding: clipping, smoothing, baseline, peak detection, user peaks.
// Carries over the controls of modules/finding_dpg.py.
import { useEffect, useMemo, useRef, useState } from "react";
import { Checkbox, NumberInput, Panel } from "../components/controls";
import type { FindingSettings } from "../engine/protocol";
import { SpectrumPlot, type DragLine, type Line, type Overlay, type SpectrumPlotHandle } from "../plot/SpectrumPlot";
import { act, engine, log, merged, useCurves, useStore } from "../state/store";
import { PLOT } from "../theme";

const PEAK_WIDTH_COLOR = "rgba(255, 180, 0, 0.25)";
const FOUND_COLOR = "rgb(230, 24, 24)";
const UNUSED_COLOR = "rgb(64, 64, 90)";
const USER_COLOR = "rgb(200, 0, 200)";

/** Largest y within half an m/z of x0 (x sorted), for the height of a peak marker. */
function localMax(x: ArrayLike<number>, y: ArrayLike<number>, x0: number): number {
  let low = 0;
  let high = x.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (x[middle] <= x0 - 0.5) low = middle + 1;
    else high = middle;
  }
  let best = 0;
  let found = false;
  for (let i = low; i < x.length && x[i] < x0 + 0.5; i++) {
    if (!found || y[i] > best) best = y[i];
    found = true;
  }
  return found ? best : 0;
}

const setFinding = merged<FindingSettings>((changes) => act(() => engine.setFinding(changes)));

interface SliderProps {
  value: number;
  min: number;
  max: number;
  step?: number | "any";
  onChange: (value: number) => void;
  display?: (value: number) => string;
  disabled?: boolean;
  testid?: string;
}

/** A slider that shows its value at once and reports it while it moves. */
function Slider({ value, min, max, step = 1, onChange, display = String, disabled, testid }: SliderProps) {
  const [local, setLocal] = useState(value);
  const moving = useRef(false);
  useEffect(() => {
    if (!moving.current) setLocal(value);
  }, [value]);
  return (
    <span className="slider-row">
      <input
        type="range"
        data-testid={testid}
        min={min}
        max={max}
        step={step}
        value={local}
        disabled={disabled}
        onPointerDown={() => (moving.current = true)}
        onPointerUp={() => (moving.current = false)}
        onChange={(event) => {
          const next = Number(event.target.value);
          setLocal(next);
          onChange(next);
        }}
      />
      <output>{display(local)}</output>
    </span>
  );
}

export function FindingTab() {
  const state = useStore((store) => store.state)!;
  const peaks = useStore((store) => store.peaks);
  const busy = useStore((store) => store.job !== null);
  const settings = state.settings.finding;
  const [showSmoothed, setShowSmoothed] = useState(false);
  const [showDerivative, setShowDerivative] = useState(false);
  const [showThreshold, setShowThreshold] = useState(false);
  const [showResidual, setShowResidual] = useState(false);
  const plot = useRef<SpectrumPlotHandle>(null);

  const base = useCurves(["x", "y", "baseline"], ["data"]);
  const smoothed = useCurves(["smoothed"], ["data"], showSmoothed);
  const derivative = useCurves(["derivative2nd"], ["data"], showDerivative);
  const residual = useCurves(["residual"], ["data", "fit", "peaks"], showResidual && state.fit_summary !== null);

  const range = state.range ?? [0, 1];
  const minClip = Math.floor(range[0]);
  const maxClip = Math.ceil(range[1]);
  const left = settings.clip_left ?? minClip;
  const right = settings.clip_right ?? maxClip;
  const threshold = settings.detection_threshold * (settings.detection_threshold_x100 ? 100 : 1);

  const lines = useMemo<Line[]>(() => {
    if (!base) return [];
    const out: Line[] = [{ label: "Original Data Series", y: base.y, color: PLOT.data }];
    if (settings.baseline_correction) out.push({ label: "Snip Baseline", y: base.baseline, color: PLOT.baseline });
    if (showSmoothed) out.push({ label: "Smoothed Data", y: smoothed?.smoothed ?? [], color: PLOT.smoothed });
    if (showDerivative) out.push({ label: "2nd Order Derivative", y: derivative?.derivative2nd ?? [], color: PLOT.derivative });
    if (showResidual && residual) {
      // As the desktop application: the residual drawn on top of the baseline
      const shifted = new Float64Array(residual.residual.length);
      for (let i = 0; i < shifted.length; i++) shifted[i] = residual.residual[i] + (base.baseline[i] ?? 0);
      out.push({ label: "Fitting Residual", y: shifted.length === base.x.length ? shifted : [], color: PLOT.residual });
    }
    return out;
  }, [base, smoothed, derivative, residual, showSmoothed, showDerivative, showResidual, settings.baseline_correction]);

  const found = peaks.filter((peak) => !peak.user_added);
  const userPeaks = peaks.filter((peak) => peak.user_added);

  const overlays = useMemo<Overlay[]>(() => {
    if (!base) return [];
    const out: Overlay[] = [];
    for (const peak of peaks) {
      const top = localMax(base.x, base.y, peak.x0_init);
      out.push({ type: "band", x0: peak.x0_init - peak.width / 2, x1: peak.x0_init + peak.width / 2, y0: 0, y1: top, color: PEAK_WIDTH_COLOR });
      if (peak.user_added) continue;
      const color = peak.do_not_fit ? UNUSED_COLOR : FOUND_COLOR;
      out.push({ type: "vline", x: peak.x0_init, y0: 0, y1: top, color, width: 1.5 });
      out.push({ type: "label", x: peak.x0_init, y: top, text: String(peak.id), color, dx: 4, dy: -8 });
    }
    if (showThreshold) {
      if (settings.baseline_correction) {
        const lifted = new Float64Array(base.baseline.length);
        for (let i = 0; i < lifted.length; i++) lifted[i] = base.baseline[i] + threshold;
        out.push({ type: "shape", x: base.x, y: lifted, stroke: "rgb(255, 116, 108)", width: 2 });
      } else out.push({ type: "hline", y: threshold, color: "rgb(255, 116, 108)", width: 2 });
    }
    return out;
  }, [base, peaks, showThreshold, threshold, settings.baseline_correction]);

  const dragLines = useMemo<DragLine[]>(
    () =>
      userPeaks.map((peak) => ({
        id: peak.id,
        x: peak.x0_init,
        color: USER_COLOR,
        label: String(peak.id),
        onDrop: (x: number) => void act(() => engine.movePeak(peak.id, x)),
      })),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [peaks],
  );

  const autoWindow = async () => {
    const optimal = await act(() => engine.optimalSmoothingWindow());
    if (optimal === undefined) return;
    log(`Optimal smoothing window: ${optimal.toPrecision(4)}`);
    setFinding({ smoothing_window: Math.min(Math.max(optimal, 10), 1e10) });
  };

  const estimateWidth = async () => {
    const estimate = await act(() => engine.estimateDetectionWidth());
    if (estimate === undefined) return;
    if (estimate === null) return log("No spikes or sampling rate: the detection width cannot be estimated.");
    log(`Estimated optimal peak detection width: ${estimate.width} (based on ${estimate.spikes} spikes)`);
    // As the desktop application: the width is also the minimal distance
    void setFinding({ detection_width: Math.min(estimate.width, 50), detection_distance: Math.min(Math.max(estimate.width, 1), 50) });
  };

  const findPeaks = async () => {
    if (!(await act(() => engine.detectPeaks()))) return;
    // The peaks kept, as listed in the table
    const kept = useStore.getState().peaks.filter((peak) => !peak.user_added);
    log(`Detected ${kept.length} peaks at x = [${kept.map((peak) => Number(peak.x0_init.toFixed(3))).join(", ")}]`);
  };

  const addPeak = () => {
    // New peaks appear at the centre of what the plot shows
    const shown = plot.current?.range() ?? [left, right];
    const centre = (shown[0] + shown[1]) / 2;
    void act(() => engine.addUserPeak(centre));
  };

  return (
    <div>
      <div className="clip-bar">
        <strong>Data Clipping:</strong>
        <span className="slider-row">
          L:
          <Slider testid="clip-left" value={left} min={minClip} max={maxClip} disabled={busy} onChange={(value) => value < right && setFinding({ clip_left: value })} />
          <button className="small" disabled={busy} onClick={() => setFinding({ clip_left: Math.min(left + 5, right - 1) })}>
            +
          </button>
          <button className="small" disabled={busy} onClick={() => setFinding({ clip_left: Math.max(left - 5, minClip) })}>
            -
          </button>
        </span>
        <span className="slider-row">
          R:
          <Slider testid="clip-right" value={right} min={minClip} max={maxClip} disabled={busy} onChange={(value) => value > left && setFinding({ clip_right: value })} />
          <button className="small" disabled={busy} onClick={() => setFinding({ clip_right: Math.min(right + 5, maxClip) })}>
            +
          </button>
          <button className="small" disabled={busy} onClick={() => setFinding({ clip_right: Math.max(right - 5, left + 1) })}>
            -
          </button>
        </span>
      </div>

      <Panel className="plot-panel">
        <SpectrumPlot ref={plot} x={base?.x ?? []} lines={lines} overlays={overlays} dragLines={dragLines} height={460} yLabel="Intensity" />
      </Panel>

      <div className="panels">
        <Panel>
          <div className="stack">
            <Checkbox label="Show Smoothed Data" checked={showSmoothed} onChange={setShowSmoothed} />
            <Checkbox label="Show 2nd Order Derivative" checked={showDerivative} onChange={setShowDerivative} />
            <strong>Data Filtering:</strong>
            <div className="row">
              <span>Lambda smoother (10^x):</span>
              <button disabled={busy} onClick={autoWindow}>
                Auto Window
              </button>
            </div>
            <Slider
              value={Math.log10(settings.smoothing_window)}
              min={1}
              max={10}
              step="any"
              testid="smoothing"
              disabled={busy}
              display={(value) => value.toFixed(2)}
              onChange={(value) => setFinding({ smoothing_window: 10 ** value })}
            />
            <strong>Baseline estimation:</strong>
            <Checkbox
              label="Correct baseline"
              checked={settings.baseline_correction}
              disabled={busy}
              onChange={(checked) => setFinding({ baseline_correction: checked })}
            />
            <span>Baseline window:</span>
            <Slider testid="baseline-window" value={settings.baseline_window} min={10} max={2000} disabled={busy} onChange={(value) => setFinding({ baseline_window: value })} />
            <button disabled={state.fit_summary === null} onClick={() => setShowResidual(!showResidual)}>
              {showResidual ? "Hide Fitting Residual" : "Show Fitting Residual"}
            </button>
          </div>
        </Panel>

        <Panel title="Peak detection:">
          <div className="stack">
            <span>Peak detection threshold:</span>
            <Slider testid="threshold" value={settings.detection_threshold} min={0} max={1000} disabled={busy} onChange={(value) => setFinding({ detection_threshold: value })} />
            <div className="row">
              <Checkbox
                label="x100"
                checked={settings.detection_threshold_x100}
                disabled={busy}
                onChange={(checked) => setFinding({ detection_threshold_x100: checked })}
              />
              <button onClick={() => setShowThreshold(!showThreshold)}>{showThreshold ? "Hide" : "Show"}</button>
            </div>
            <button disabled={busy} onClick={estimateWidth}>
              Estimate Optimal Width
            </button>
            <span>Peak detection width:</span>
            <Slider testid="detection-width" value={settings.detection_width} min={0} max={50} disabled={busy} onChange={(value) => setFinding({ detection_width: value })} />
            <span>Min Peak Distance:</span>
            <Slider testid="detection-distance" value={settings.detection_distance} min={1} max={50} disabled={busy} onChange={(value) => setFinding({ detection_distance: value })} />
            <Checkbox
              label="Use 2nd order derivative"
              checked={settings.use_2nd_derivative}
              disabled={busy}
              onChange={(checked) => setFinding({ use_2nd_derivative: checked })}
            />
            <div className="row">
              <button className="primary" disabled={busy} onClick={findPeaks}>
                Find Peaks
              </button>
              <button disabled={busy} onClick={() => void act(() => engine.clearDetectedPeaks())}>
                Clear Peaks
              </button>
            </div>
          </div>
        </Panel>

        <Panel title="Peaks:" className="scroll">
          <table data-testid="found-peaks">
            <thead>
              <tr>
                <th>#</th>
                <th>x0</th>
                <th>Width</th>
                <th>Use</th>
              </tr>
            </thead>
            <tbody>
              {found.map((peak) => (
                <tr key={peak.id}>
                  <td>
                    <button className="small" title="Zoom to this peak" onClick={() => plot.current?.zoom([peak.x0_init - 10 * Math.max(peak.width, 1), peak.x0_init + 10 * Math.max(peak.width, 1)])}>
                      {peak.id}
                    </button>
                  </td>
                  <td>{peak.x0_init.toFixed(1)}</td>
                  <td>
                    <NumberInput value={peak.width} integer min={1} width={64} disabled={busy} onCommit={(width) => void act(() => engine.setPeakWidth(peak.id, width))} />
                  </td>
                  <td>
                    <input type="checkbox" checked={!peak.do_not_fit} disabled={busy} onChange={() => void act(() => engine.togglePeakUse(peak.id))} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {found.length === 0 && <p className="hint">No peak found yet.</p>}
        </Panel>

        <Panel title="User Peaks:" className="scroll">
          <button disabled={busy} onClick={addPeak}>
            Add Peak
          </button>
          <table data-testid="user-peaks">
            <thead>
              <tr>
                <th>Peak</th>
                <th>x0</th>
                <th>Width</th>
                <th>Del</th>
              </tr>
            </thead>
            <tbody>
              {userPeaks.map((peak) => (
                <tr key={peak.id}>
                  <td>{peak.id}</td>
                  <td>
                    <NumberInput value={Number(peak.x0_init.toFixed(1))} step={0.5} width={84} disabled={busy} onCommit={(x0) => void act(() => engine.movePeak(peak.id, x0))} />
                  </td>
                  <td>
                    <NumberInput value={peak.width} integer min={1} width={64} disabled={busy} onCommit={(width) => void act(() => engine.setPeakWidth(peak.id, width))} />
                  </td>
                  <td>
                    <button className="small" disabled={busy} onClick={() => void act(() => engine.deletePeak(peak.id))}>
                      Del
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="hint">Drag the line of a user peak on the plot to move it.</p>
        </Panel>
      </div>
    </div>
  );
}
