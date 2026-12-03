// The plot of the application: uPlot (canvas) for the curves, which share one x
// array, plus overlays drawn in data coordinates (lines, bands, shapes, labels)
// and vertical lines that can be dragged.
//
// Zoom: drag to select an x range, wheel to zoom around the cursor, shift + wheel
// to pan, double click to see everything.
import { useEffect, useImperativeHandle, useRef, type Ref } from "react";
import uPlot from "uplot";
import "uplot/dist/uPlot.min.css";

export interface Line {
  label: string;
  /** One value per x; an empty array hides the line */
  y: ArrayLike<number>;
  color: string;
  width?: number;
  /** Fill colour down to zero */
  fill?: string;
  dash?: number[];
}

export type Overlay =
  /** Vertical line at x; y0 and y1 in data units (default: whole height) */
  | { type: "vline"; x: number; y0?: number; y1?: number; color: string; width?: number; dash?: number[] }
  | { type: "hline"; y: number; color: string; width?: number; dash?: number[] }
  /** Rectangle from x0 to x1 in data units; y0 and y1 default to the whole height */
  | { type: "band"; x0: number; x1: number; y0?: number; y1?: number; color: string }
  /** Polyline in data units, optionally filled down to zero */
  | { type: "shape"; x: ArrayLike<number>; y: ArrayLike<number>; stroke?: string; fill?: string; width?: number; dash?: number[] }
  /** Text anchored at a data point, shifted by (dx, dy) pixels */
  | { type: "label"; x: number; y: number; text: string; color: string; dx?: number; dy?: number };

export interface DragLine {
  id: string | number;
  x: number;
  color: string;
  label?: string;
  /** While dragging */
  onDrag?: (x: number) => void;
  /** When released */
  onDrop?: (x: number) => void;
}

export interface SpectrumPlotHandle {
  /** Show the x range [min, max]; null shows everything */
  zoom: (range: [number, number] | null) => void;
  /** The x range shown, null without data */
  range: () => [number, number] | null;
}

interface Props {
  x: ArrayLike<number>;
  lines: Line[];
  overlays?: Overlay[];
  dragLines?: DragLine[];
  height?: number;
  xLabel?: string;
  yLabel?: string;
  ref?: Ref<SpectrumPlotHandle>;
  /** Called with the x of a click on the plot (not after a drag) */
  onClick?: (x: number) => void;
}

const EMPTY: number[] = [];

function drawOverlays(u: uPlot, overlays: Overlay[]) {
  const ctx = u.ctx;
  const { left, top, width, height } = u.bbox;
  const px = (x: number) => u.valToPos(x, "x", true);
  const py = (y: number) => u.valToPos(y, "y", true);
  const ratio = uPlot.pxRatio;
  ctx.save();
  ctx.beginPath();
  ctx.rect(left, top, width, height);
  ctx.clip();
  for (const item of overlays) {
    ctx.setLineDash(("dash" in item && item.dash ? item.dash : EMPTY).map((d) => d * ratio));
    if (item.type === "vline") {
      const x = px(item.x);
      if (x < left - 2 || x > left + width + 2) continue;
      ctx.strokeStyle = item.color;
      ctx.lineWidth = (item.width ?? 1) * ratio;
      ctx.beginPath();
      ctx.moveTo(x, item.y0 === undefined ? top + height : py(item.y0));
      ctx.lineTo(x, item.y1 === undefined ? top : py(item.y1));
      ctx.stroke();
    } else if (item.type === "hline") {
      ctx.strokeStyle = item.color;
      ctx.lineWidth = (item.width ?? 1) * ratio;
      ctx.beginPath();
      ctx.moveTo(left, py(item.y));
      ctx.lineTo(left + width, py(item.y));
      ctx.stroke();
    } else if (item.type === "band") {
      const x0 = px(item.x0);
      const x1 = px(item.x1);
      const y0 = item.y0 === undefined ? top + height : py(item.y0);
      const y1 = item.y1 === undefined ? top : py(item.y1);
      ctx.fillStyle = item.color;
      // At least one pixel wide, so that a band stays visible when zoomed out
      ctx.fillRect(Math.min(x0, x1), Math.min(y0, y1), Math.max(Math.abs(x1 - x0), ratio), Math.abs(y1 - y0));
    } else if (item.type === "shape") {
      const n = Math.min(item.x.length, item.y.length);
      if (n < 2) continue;
      ctx.beginPath();
      ctx.moveTo(px(item.x[0]), py(item.y[0]));
      for (let i = 1; i < n; i++) ctx.lineTo(px(item.x[i]), py(item.y[i]));
      if (item.stroke) {
        ctx.strokeStyle = item.stroke;
        ctx.lineWidth = (item.width ?? 1.5) * ratio;
        ctx.stroke();
      }
      if (item.fill) {
        const zero = py(0);
        ctx.lineTo(px(item.x[n - 1]), zero);
        ctx.lineTo(px(item.x[0]), zero);
        ctx.closePath();
        ctx.fillStyle = item.fill;
        ctx.fill();
      }
    } else {
      const x = px(item.x) + (item.dx ?? 0) * ratio;
      const y = py(item.y) + (item.dy ?? 0) * ratio;
      ctx.font = `${12 * ratio}px system-ui, sans-serif`;
      ctx.textBaseline = "middle";
      ctx.textAlign = "left"; // uPlot leaves the alignment of its last axis label
      const w = ctx.measureText(item.text).width;
      ctx.fillStyle = "rgba(255, 255, 255, 0.8)";
      ctx.fillRect(x - 2 * ratio, y - 8 * ratio, w + 4 * ratio, 16 * ratio);
      ctx.fillStyle = item.color;
      ctx.fillText(item.text, x, y);
    }
  }
  ctx.restore();
}

/** Wheel zooms x around the cursor; with shift (or a horizontal wheel) it pans. */
function wheelZoom(): uPlot.Plugin {
  return {
    hooks: {
      ready: (u) => {
        u.over.addEventListener(
          "wheel",
          (event) => {
            event.preventDefault();
            const min = u.scales.x.min!;
            const max = u.scales.x.max!;
            const span = max - min;
            const data = u.data[0];
            if (data.length < 2) return;
            const lo = data[0];
            const hi = data[data.length - 1];
            if (event.shiftKey || Math.abs(event.deltaX) > Math.abs(event.deltaY)) {
              const delta = event.shiftKey ? event.deltaY : event.deltaX;
              const shift = Math.max(lo - min, Math.min(hi - max, (span * delta) / 1000));
              u.setScale("x", { min: min + shift, max: max + shift });
              return;
            }
            // Not offsetX: over a line that can be dragged it is relative to that line
            const at = u.posToVal(event.clientX - u.over.getBoundingClientRect().left, "x");
            const factor = event.deltaY < 0 ? 0.8 : 1.25;
            const newMin = Math.max(lo, at - (at - min) * factor);
            const newMax = Math.min(hi, at + (max - at) * factor);
            if (newMax - newMin > 0) u.setScale("x", { min: newMin, max: newMax });
          },
          { passive: false },
        );
      },
    },
  };
}

export function SpectrumPlot({ x, lines, overlays, dragLines, height = 420, xLabel = "m/z", yLabel = "", ref, onClick }: Props) {
  const host = useRef<HTMLDivElement>(null);
  const plot = useRef<uPlot | null>(null);
  const overlayRef = useRef<Overlay[]>(overlays ?? []);
  const dragRef = useRef<DragLine[]>(dragLines ?? []);
  const clickRef = useRef(onClick);
  const handles = useRef(new Map<string, HTMLDivElement>());
  const dragging = useRef<string | null>(null);
  const previousRange = useRef<[number, number, number] | null>(null);
  clickRef.current = onClick;

  // What makes a new uPlot necessary: the set of lines and their style
  const signature = JSON.stringify(lines.map(({ label, color, width, fill, dash }) => [label, color, width, fill, dash])) + xLabel + yLabel;

  const placeHandles = () => {
    const u = plot.current;
    if (!u) return;
    const wanted = new Set(dragRef.current.map((line) => String(line.id)));
    for (const [id, element] of handles.current) {
      if (!wanted.has(id)) {
        element.remove();
        handles.current.delete(id);
      }
    }
    for (const line of dragRef.current) {
      const id = String(line.id);
      let element = handles.current.get(id);
      if (!element) {
        element = document.createElement("div");
        element.className = "drag-line";
        element.dataset.id = id;
        element.appendChild(document.createElement("span"));
        const grip = element;
        grip.addEventListener("pointerdown", (event) => {
          event.stopPropagation();
          event.preventDefault();
          grip.setPointerCapture(event.pointerId);
          dragging.current = id;
        });
        grip.addEventListener("pointermove", (event) => {
          if (dragging.current !== id || !plot.current) return;
          const box = plot.current.over.getBoundingClientRect();
          const value = plot.current.posToVal(event.clientX - box.left, "x");
          grip.style.left = `${event.clientX - box.left}px`;
          dragRef.current.find((other) => String(other.id) === id)?.onDrag?.(value);
        });
        const release = (event: PointerEvent) => {
          if (dragging.current !== id || !plot.current) return;
          dragging.current = null;
          const box = plot.current.over.getBoundingClientRect();
          dragRef.current.find((other) => String(other.id) === id)?.onDrop?.(plot.current.posToVal(event.clientX - box.left, "x"));
        };
        grip.addEventListener("pointerup", release);
        grip.addEventListener("pointercancel", release);
        // A click on a handle is not a click on the plot
        grip.addEventListener("click", (event) => event.stopPropagation());
        grip.addEventListener("mousedown", (event) => event.stopPropagation());
        u.over.appendChild(element);
        handles.current.set(id, element);
      }
      element.style.setProperty("--line-color", line.color);
      (element.firstChild as HTMLSpanElement).textContent = line.label ?? "";
      if (dragging.current !== id) {
        const position = u.valToPos(line.x, "x");
        element.style.left = `${position}px`;
        element.style.display = position < -1 || position > u.over.clientWidth + 1 ? "none" : "";
      }
    }
  };

  // uPlot cannot draw axes without data: the plot is created with the first data
  const hasData = x.length > 1;

  useEffect(() => {
    if (!hasData) return;
    const element = host.current!;
    const options: uPlot.Options = {
      width: Math.max(element.clientWidth, 200),
      height,
      pxAlign: false,
      legend: { live: false },
      cursor: { drag: { x: true, y: false, setScale: true }, points: { show: false } },
      scales: { x: { time: false } },
      axes: [
        { label: xLabel, labelSize: 22, size: 34 },
        { label: yLabel || undefined, labelSize: yLabel ? 22 : 0, size: 64 },
      ],
      series: [
        {},
        ...lines.map((line) => ({
          label: line.label,
          stroke: line.color,
          width: line.width ?? 1,
          fill: line.fill,
          dash: line.dash,
          points: { show: false },
          spanGaps: true,
        })),
      ],
      plugins: [wheelZoom()],
      hooks: {
        draw: [(u) => drawOverlays(u, overlayRef.current)],
        setScale: [() => placeHandles()],
        setSize: [() => placeHandles()],
      },
    };
    const u = new uPlot(options, [[0, 1], ...lines.map(() => [null, null])] as uPlot.AlignedData, element);
    previousRange.current = null;
    plot.current = u;
    let downAt = 0;
    u.over.addEventListener("mousedown", (event) => (downAt = event.clientX));
    u.over.addEventListener("click", (event) => {
      if (Math.abs(event.clientX - downAt) > 3 || !clickRef.current) return;
      clickRef.current(u.posToVal(event.offsetX, "x"));
    });
    const observer = new ResizeObserver(() => u.setSize({ width: Math.max(element.clientWidth, 200), height }));
    observer.observe(element);
    return () => {
      observer.disconnect();
      handles.current.clear();
      u.destroy();
      plot.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [signature, height, hasData]);

  // New data: keep the zoom when the x range is the same (a slider moved), reset
  // it when another range is shown (clipping, another file)
  const columns = lines.map((line) => line.y);
  useEffect(() => {
    const u = plot.current;
    if (!u || !hasData) return;
    const n = x.length;
    const range: [number, number, number] = [n, n ? x[0] : 0, n ? x[n - 1] : 0];
    const same = previousRange.current !== null && previousRange.current.every((value, i) => value === range[i]);
    previousRange.current = range;
    const data = [x, ...columns.map((y) => (y.length === n ? y : new Array<null>(n).fill(null)))];
    u.setData(data as unknown as uPlot.AlignedData, !same);
    if (same) u.redraw(false);
    placeHandles();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [x, ...columns, signature, height, hasData]);

  useEffect(() => {
    overlayRef.current = overlays ?? [];
    dragRef.current = dragLines ?? [];
    plot.current?.redraw(false);
    placeHandles();
    // Callers memoise overlays and dragLines: a redraw only when they change
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [overlays, dragLines]);

  useImperativeHandle(ref, () => ({
    range: () => {
      const scale = plot.current?.scales.x;
      return scale && scale.min != null && scale.max != null && plot.current!.data[0].length > 1 ? [scale.min, scale.max] : null;
    },
    zoom: (range) => {
      const u = plot.current;
      if (!u || u.data[0].length < 2) return;
      const data = u.data[0];
      u.setScale("x", range ? { min: range[0], max: range[1] } : { min: data[0], max: data[data.length - 1] });
    },
  }));

  return <div className="spectrum-plot" ref={host} style={{ minHeight: height }} />;
}
