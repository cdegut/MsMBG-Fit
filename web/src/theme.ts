// Colours shared by the plots. The series colours are those of the desktop
// application (modules/var.py); CSS variables in styles.css hold the rest.

export const SERIES_COLORS: readonly [number, number, number][] = [
  [31, 119, 180], // blue
  [255, 127, 14], // orange
  [44, 160, 44], // green
  [148, 103, 189], // purple
  [140, 86, 75], // brown
  [227, 119, 194], // pink
  [127, 127, 127], // gray
  [188, 189, 34], // olive
  [23, 190, 207], // cyan
  [255, 255, 51], // yellow
];

export function rgba([r, g, b]: readonly [number, number, number], alpha = 1): string {
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

export function seriesColor(index: number, alpha = 1): string {
  return rgba(SERIES_COLORS[((index % SERIES_COLORS.length) + SERIES_COLORS.length) % SERIES_COLORS.length], alpha);
}

export const PLOT = {
  data: "#3b6fb6",
  smoothed: "#d9480f",
  baseline: "#2b8a3e",
  derivative: "#862e9c",
  model: "#e03131",
  residual: "#868e96",
  peak: "#f08c00",
  userPeak: "#0b7285",
  good: "#2b8a3e",
  bad: "#c92a2a",
  unmatched: "rgba(246, 32, 24, 0.5)",
  threshold: "#868e96",
} as const;

// Fitted peaks are coloured by relative error, from 0 to ERROR_COLOR_MAX (the
// "plasma" palette of the desktop application)
export const ERROR_COLORS = ["#290593", "#3f039c", "#5201a3", "#6500a7", "#7801a8", "#8b09a4", "#9b179e", "#aa2494", "#b83289", "#c43f7e", "#d14e72", "#db5b67", "#e46a5d", "#ec7853", "#f38748", "#f9993d", "#fcaa33", "#fdbc2a", "#fbd024", "#f6e425"];
export const ERROR_COLOR_MAX = 1 / 3;

export function errorColor(relativeError: number): string {
  const normalized = Math.min(Math.max(relativeError / ERROR_COLOR_MAX, 0), 1);
  return ERROR_COLORS[Math.min(Math.floor(normalized * ERROR_COLORS.length), ERROR_COLORS.length - 1)];
}

export function withAlpha(hex: string, alpha: number): string {
  const value = parseInt(hex.slice(1), 16);
  return `rgba(${value >> 16}, ${(value >> 8) & 255}, ${value & 255}, ${alpha})`;
}

/** good / warn / bad from two limits, as the desktop quality colours. */
export function quality(value: number, good: number, warn: number, higherIsBetter = true): "good" | "warn" | "bad" {
  if (!Number.isFinite(value)) return "bad";
  const [v, g, w] = higherIsBetter ? [value, good, warn] : [-value, -good, -warn];
  return v >= g ? "good" : v >= w ? "warn" : "bad";
}
