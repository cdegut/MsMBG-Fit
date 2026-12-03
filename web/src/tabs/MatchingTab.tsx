// Matching: fitted peaks against charge-state series of given molecular weights.
// Carries over modules/matching_dpg.py; the computation is msmbg_core/matching.py.
import { useEffect, useMemo, useState } from "react";
import { Checkbox, NumberInput, Panel } from "../components/controls";
import type { MatchingSeries, MatchingSettings, MatchingView, PeakShapes } from "../engine/protocol";
import { SpectrumPlot, type Line, type Overlay } from "../plot/SpectrumPlot";
import { act, download, engine, log, useCurves, useStore } from "../state/store";
import { PLOT, seriesColor } from "../theme";

const MAX_SERIES = 10;

/** The matched peaks as text, in the layout the desktop application prints. */
function reportText(view: MatchingView): string {
  const lines = ["Matched Peaks:"];
  const groups = Object.entries(view.report);
  if (groups.length === 0) lines.push("No matched peak.");
  for (const [group, { molecular_weight, rows }] of groups) {
    lines.push(`Mass group ${group}: M: ${molecular_weight.toFixed(2)}`);
    lines.push(["Peak:", "z:", "M/Z:", "x0:", "Base:", "Integral:", "IntegralError"].join("\t"));
    for (const row of rows) {
      lines.push([row.peak, row.charge, row.mz.toFixed(2), row.x0.toFixed(2), row.base.toFixed(2), row.integral.toFixed(2), row.se_integral.toFixed(2)].join("\t"));
    }
  }
  return lines.join("\n") + "\n";
}

function SeriesCard({ k, series, view, busy }: { k: number; series: MatchingSeries; view: MatchingView | null; busy: boolean }) {
  const set = (changes: Partial<MatchingSeries>) => act(() => engine.setSeries(k, changes));
  const texts = view?.texts[String(k)] ?? {};
  const lines = view?.mz_lines[String(k)] ?? [];
  const rows: [number, number][][] = [];
  for (let i = 0; i < lines.length; i += 3) rows.push(lines.slice(i, i + 3));
  return (
    <Panel className="series-card" style={{ ["--series-color" as string]: seriesColor(k) }}>
      <div className="stack" data-testid={`series-${k}`}>
        <strong style={{ color: seriesColor(k) }}>Peak Set {k}</strong>
        <div className="row">
          <NumberInput label="MW" value={series.molecular_weight} integer step={100} min={1} width={110} disabled={busy} onCommit={(value) => set({ molecular_weight: value })} />
          <button disabled={busy} onClick={() => void act(() => engine.refineSeries(k))}>
            Refine
          </button>
        </div>
        <NumberInput label="Charges" value={series.charges} integer min={1} width={110} disabled={busy} onCommit={(value) => set({ charges: value })} />
        <NumberInput label="# Peaks" value={series.nb_peaks} integer min={0} max={100} width={110} disabled={busy} onCommit={(value) => set({ nb_peaks: value })} />
        <div className="row">
          <span>Compare with set:</span>
          <NumberInput value={series.compare_set} integer min={0} max={MAX_SERIES - 1} width={56} disabled={busy} onCommit={(value) => set({ compare_set: value })} />
        </div>
        <span>{texts.MW_diff ?? ""}</span>
        <Checkbox label="Use for comparison" checked={series.compare} disabled={busy} onChange={(checked) => set({ compare: checked })} />
        <span>GeoMean of integral ratios:</span>
        <span data-testid={`ratio-${k}`}>{series.compare ? (texts.Integral_ratio ?? "") : ""}</span>
        <span>Series quality:</span>
        <span>{texts.series_quality_score ?? ""}</span>
        <span>{texts.series_quality_rmsd ?? ""}</span>
        <span>{texts.series_quality_modes ?? ""}</span>
        <span>{texts.series_quality_width ?? ""}</span>
        <table className="lines-table">
          <tbody>
            {rows.map((row, i) => (
              <tr key={i}>
                {row.map(([z, mz]) => (
                  <td key={z}>
                    <strong>{z}+</strong>
                    <br />
                    {Math.trunc(mz)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}

export function MatchingTab() {
  const state = useStore((store) => store.state)!;
  const view = useStore((store) => store.matching);
  const busy = useStore((store) => store.job !== null);
  const settings = state.settings.matching;
  const [showMatched, setShowMatched] = useState(false);
  const [showModel, setShowModel] = useState(false);
  const [showLines, setShowLines] = useState(true);
  const [shapes, setShapes] = useState<PeakShapes | null>(null);
  const curves = useCurves(["x", "corrected", "model"], ["data", "fit", "peaks"]);
  const revision = useStore((store) => `${store.revisions.peaks}.${store.revisions.fit}`);
  const setMatching = (changes: Partial<Omit<MatchingSettings, "series">>) => act(() => engine.setMatching(changes));

  // The view is fetched when the tab opens, and after every change by the store
  useEffect(() => {
    if (view === null) void engine.matching().then((matching) => useStore.setState({ matching }));
  }, [view]);

  useEffect(() => {
    if (!showMatched) return;
    let current = true;
    engine.peakShapes(5, 100).then((loaded) => current && setShapes(loaded), () => {});
    return () => {
      current = false;
    };
  }, [showMatched, revision]);

  const lines = useMemo<Line[]>(() => {
    if (!curves) return [];
    const out: Line[] = [{ label: "Corrected Data Series", y: curves.corrected, color: PLOT.data }];
    if (showModel) out.push({ label: "MBG", y: curves.model, color: PLOT.model, width: 1.5 });
    return out;
  }, [curves, showModel]);

  const overlays = useMemo<Overlay[]>(() => {
    if (!view || !curves) return [];
    const out: Overlay[] = [];
    let highest = 0;
    for (let i = 0; i < curves.corrected.length; i++) if (curves.corrected[i] > highest) highest = curves.corrected[i];
    const blockHeight = highest / 20;
    const half = settings.block_width / 2;
    const labelled = new Set<string>();

    if (showMatched && shapes && shapes.ids.length > 0) {
      const points = shapes.x.length / shapes.ids.length;
      // The matches come from the matching view: the peaks of the store are not
      // reloaded when only the matching changes
      const byId = new Map(view.blocks.map((block) => [block.peak, block.matches]));
      shapes.ids.forEach((id, i) => {
        const matches = byId.get(id) ?? [];
        if (matches.length === 0) return;
        const x = shapes.x.subarray(i * points, (i + 1) * points);
        const y = shapes.y.subarray(i * points, (i + 1) * points);
        // A peak matched by several series is shaded once per series
        for (const match of matches) out.push({ type: "shape", x, y, fill: seriesColor(match.set, 0.4) });
        out.push({ type: "shape", x, y, stroke: seriesColor(matches[0].set), width: 2.5 });
      });
    }
    // "Hide lines" removes the blocks, the theoretical lines and their labels;
    // the labels of the fitted peaks and of their matches stay
    for (const block of view.blocks) {
      const last = block.matches[block.matches.length - 1];
      if (showLines) {
        out.push({
          type: "band",
          x0: block.position - half,
          x1: block.position + half,
          y0: -blockHeight / 8,
          y1: blockHeight,
          color: last ? seriesColor(last.set, 0.4) : PLOT.unmatched,
        });
      }
      out.push({ type: "label", x: block.position, y: 0, text: `Peak ${block.peak}`, color: block.is_bad ? PLOT.bad : PLOT.good, dx: 12, dy: 14 });
      for (const label of block.labels) {
        labelled.add(`${label.series}:${label.charge}`);
        out.push({ type: "label", x: label.x, y: label.y, text: `${label.series}:${label.charge}+`, color: seriesColor(label.series), dx: 12, dy: -14 - label.stack * 16 });
      }
    }
    if (showLines) {
      for (const line of view.lines) {
        out.push({ type: "vline", x: line.mz, y0: -blockHeight / 4, y1: line.height, color: seriesColor(line.series), width: 1 });
        if (!labelled.has(`${line.series}:${line.charge}`)) {
          out.push({ type: "label", x: line.mz, y: 0, text: `${line.series}:${line.charge}+`, color: seriesColor(line.series), dx: -34, dy: -14 - line.series * 14 });
        }
      }
    }
    return out;
  }, [view, curves, shapes, showMatched, showLines, settings.block_width]);

  const copyReport = async () => {
    if (!view) return;
    const text = reportText(view);
    try {
      await navigator.clipboard.writeText(text);
      log("Matched peaks copied to the clipboard");
    } catch {
      download(text, "matched_peaks.tsv", "text/tab-separated-values");
      log("Matched peaks saved as matched_peaks.tsv");
    }
  };

  return (
    <div>
      <Panel className="plot-panel">
        <SpectrumPlot x={curves?.x ?? []} lines={lines} overlays={overlays} height={460} yLabel="Intensity" />
      </Panel>

      <div className="matching-layout">
        <Panel>
          <div className="stack">
            <button onClick={() => setShowMatched(!showMatched)}>{showMatched ? "Hide matched peaks" : "Show matched peaks"}</button>
            <button onClick={() => setShowModel(!showModel)}>{showModel ? "Hide MBG" : "Draw MBG"}</button>
            <button onClick={() => setShowLines(!showLines)}>{showLines ? "Hide lines" : "Show lines"}</button>
            <NumberInput testid="nb-series" label="Peaks series" value={settings.nb_series} integer min={1} max={MAX_SERIES} width={60} disabled={busy} onCommit={(value) => setMatching({ nb_series: value })} />
            <span>Tolerance:</span>
            <NumberInput testid="block-width" label="m/z" value={settings.block_width} integer min={1} max={200} width={80} disabled={busy} onCommit={(value) => setMatching({ block_width: value })} />
            <span>Refine within:</span>
            <NumberInput testid="refinement-width" label="Da" value={settings.refinement_width} integer min={1} max={1000} width={80} disabled={busy} onCommit={(value) => setMatching({ refinement_width: value })} />
            <Checkbox label="Hide bad peaks" checked={settings.hide_bad_peaks} disabled={busy} onChange={(checked) => setMatching({ hide_bad_peaks: checked })} />
            <button onClick={copyReport} title="Copy the matched peaks as a table (tab separated)">
              Copy results
            </button>
            <button onClick={() => view && download(reportText(view), "matched_peaks.tsv", "text/tab-separated-values")}>Download results</button>
          </div>
        </Panel>
        <div className="series-grid">
          {settings.series.slice(0, settings.nb_series).map((series, k) => (
            <SeriesCard key={k} k={k} series={series} view={view} busy={busy} />
          ))}
        </div>
      </div>
    </div>
  );
}
