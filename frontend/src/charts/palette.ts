import type { Theme } from "../api/types";

/** Accessible chart palettes mirroring visualization/palette.py. */
export interface ChartPalette {
  background: string;
  surface: string;
  text: string;
  muted: string;
  grid: string;
  axis: string;
  series: string[];
}

const PALETTES: Record<Theme, ChartPalette> = {
  light: {
    background: "#ffffff",
    surface: "#f8fafc",
    text: "#0f172a",
    muted: "#475569",
    grid: "#cbd5e1",
    axis: "#64748b",
    series: [
      "#1d4ed8",
      "#b45309",
      "#047857",
      "#7c3aed",
      "#be123c",
      "#0e7490",
      "#4d7c0f",
      "#9f1239",
    ],
  },
  dark: {
    background: "#0b1220",
    surface: "#111c31",
    text: "#f8fafc",
    muted: "#cbd5e1",
    grid: "#334155",
    axis: "#94a3b8",
    series: [
      "#93c5fd",
      "#fbbf24",
      "#34d399",
      "#c4b5fd",
      "#fb7185",
      "#67e8f9",
      "#a3e635",
      "#fda4af",
    ],
  },
};

export const FONT_STACK =
  'Inter, "Segoe UI", Roboto, "Helvetica Neue", Arial, "Noto Sans", sans-serif';

export function getPalette(theme: Theme): ChartPalette {
  const palette = PALETTES[theme] ?? PALETTES.light;
  return { ...palette, series: [...palette.series] };
}

export function seriesColor(index: number, theme: Theme): string {
  const { series } = getPalette(theme);
  return series[index % series.length];
}

export function sequentialRange(theme: Theme): string[] {
  return theme === "dark"
    ? ["#0c4a6e", "#075985", "#0369a1", "#0284c7", "#38bdf8", "#bae6fd"]
    : ["#e0f2fe", "#7dd3fc", "#38bdf8", "#0284c7", "#075985", "#0c4a6e"];
}
