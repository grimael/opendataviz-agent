import { BarChart, HeatmapChart, LineChart, MapChart, RadarChart, ScatterChart, TreemapChart } from "echarts/charts";
import {
  AriaComponent,
  DataZoomComponent,
  GridComponent,
  LegendComponent,
  TitleComponent,
  TooltipComponent,
  VisualMapComponent,
} from "echarts/components";
import * as echarts from "echarts/core";
import { CanvasRenderer, SVGRenderer } from "echarts/renderers";

import type { ChartSpec, Language, Theme } from "../api/types";
import { AFRICA_GEO, AFRICA_MAP_NAME } from "./africa";
import { chartToCsv } from "./csv";
import { buildChartOption } from "./options";
import { getPalette } from "./palette";

echarts.use([
  LineChart,
  BarChart,
  ScatterChart,
  HeatmapChart,
  TreemapChart,
  RadarChart,
  MapChart,
  GridComponent,
  TitleComponent,
  TooltipComponent,
  LegendComponent,
  VisualMapComponent,
  DataZoomComponent,
  AriaComponent,
  CanvasRenderer,
  SVGRenderer,
]);

let mapRegistered = false;

export function ensureMap(): void {
  if (mapRegistered) return;
  echarts.registerMap(AFRICA_MAP_NAME, AFRICA_GEO as never);
  mapRegistered = true;
}

export { echarts };

export interface ExportContext {
  theme: Theme;
  language: Language;
  width?: number;
  height?: number;
}

export const DEFAULT_EXPORT_WIDTH = 1000;
export const DEFAULT_EXPORT_HEIGHT = 620;

/** Render a chart spec to a standalone SVG string (no DOM needed). */
export function renderSpecToSvg(spec: ChartSpec, ctx: ExportContext): string {
  ensureMap();
  const width = ctx.width ?? DEFAULT_EXPORT_WIDTH;
  const height = ctx.height ?? DEFAULT_EXPORT_HEIGHT;
  const option = buildChartOption(spec, {
    theme: ctx.theme,
    language: ctx.language,
    forExport: true,
    width,
    height,
    animation: false,
  });
  if (!option) throw new Error("This chart kind is not rendered with ECharts");
  const chart = echarts.init(null, undefined, {
    renderer: "svg",
    ssr: true,
    width,
    height,
  });
  try {
    chart.setOption(option as never);
    return chart.renderToSVGString();
  } finally {
    chart.dispose();
  }
}

function dataUrlToBlob(dataUrl: string, mime: string): Blob {
  const comma = dataUrl.indexOf(",");
  const base64 = comma >= 0 ? dataUrl.slice(comma + 1) : dataUrl;
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index += 1) {
    bytes[index] = binary.charCodeAt(index);
  }
  return new Blob([bytes], { type: mime });
}

/** Render a chart spec to a PNG blob through an off-screen canvas instance. */
export async function renderSpecToPng(spec: ChartSpec, ctx: ExportContext): Promise<Blob> {
  ensureMap();
  const width = ctx.width ?? DEFAULT_EXPORT_WIDTH;
  const height = ctx.height ?? DEFAULT_EXPORT_HEIGHT;
  const option = buildChartOption(spec, {
    theme: ctx.theme,
    language: ctx.language,
    forExport: true,
    width,
    height,
    animation: false,
  });
  if (!option) throw new Error("This chart kind is not rendered with ECharts");
  const container = document.createElement("div");
  container.setAttribute("aria-hidden", "true");
  container.style.cssText = `position:fixed;left:-10000px;top:0;width:${width}px;height:${height}px;pointer-events:none;`;
  document.body.appendChild(container);
  try {
    const chart = echarts.init(container, undefined, {
      renderer: "canvas",
      width,
      height,
      devicePixelRatio: 2,
    });
    try {
      chart.setOption(option as never);
      const palette = getPalette(ctx.theme);
      const dataUrl = chart.getDataURL({
        type: "png",
        pixelRatio: 2,
        backgroundColor: palette.background,
      });
      return dataUrlToBlob(dataUrl, "image/png");
    } finally {
      chart.dispose();
    }
  } finally {
    container.remove();
  }
}

export function safeFilename(title: string, fallback = "opendataviz-chart"): string {
  const ascii = title
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[^A-Za-z0-9._-]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 80);
  return ascii || fallback;
}

export function downloadBlob(filename: string, blob: Blob): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.rel = "noopener";
  anchor.style.display = "none";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function exportChartCsv(spec: ChartSpec): void {
  // UTF-8 BOM helps spreadsheet software detect accents; data cells keep the
  // RFC 4180 serialisation with formula neutralisation.
  const blob = new Blob(["\uFEFF", chartToCsv(spec)], { type: "text/csv;charset=utf-8" });
  downloadBlob(`${safeFilename(spec.title)}.csv`, blob);
}

export async function exportChartPng(
  spec: ChartSpec,
  ctx: ExportContext,
): Promise<void> {
  const blob = await renderSpecToPng(spec, ctx);
  downloadBlob(`${safeFilename(spec.title)}.png`, blob);
}

export function exportChartSvg(spec: ChartSpec, ctx: ExportContext): void {
  const svg = renderSpecToSvg(spec, ctx);
  const blob = new Blob([svg], { type: "image/svg+xml;charset=utf-8" });
  downloadBlob(`${safeFilename(spec.title)}.svg`, blob);
}
