import type { ChartSpec, Language } from "../api/types";
import { AFRICA_GEO, AFRICA_MAP_NAME } from "./africa";
import { buildChartOption } from "./options";

export type ChartImageFormat = "png" | "svg";

const EXPORT_WIDTH = 1200;
const EXPORT_HEIGHT = 760;

/**
 * Render a chart spec off-screen with the export-oriented option (title,
 * subtitle, fixed light background) and return a PNG or SVG data URL.
 *
 * PNG uses the canvas renderer and SVG uses the SVG renderer, which are the
 * combinations ECharts can serialise reliably in every browser.
 */
export async function renderChartImage(
  spec: ChartSpec,
  locale: Language,
  format: ChartImageFormat,
): Promise<string> {
  const option = buildChartOption(spec, {
    theme: "light",
    language: locale,
    forExport: true,
    width: EXPORT_WIDTH,
    height: EXPORT_HEIGHT,
    animation: false,
  });
  if (!option) throw new Error("Chart option unavailable");

  const echarts = await import("echarts");
  if (spec.kind === "choropleth" && !echarts.getMap(AFRICA_MAP_NAME)) {
    echarts.registerMap(
      AFRICA_MAP_NAME,
      AFRICA_GEO as unknown as Parameters<typeof echarts.registerMap>[1],
    );
  }

  const container = document.createElement("div");
  container.setAttribute("aria-hidden", "true");
  container.style.position = "fixed";
  container.style.left = "-10000px";
  container.style.top = "0";
  container.style.width = `${EXPORT_WIDTH}px`;
  container.style.height = `${EXPORT_HEIGHT}px`;
  container.style.background = "#FFFFFF";
  container.style.pointerEvents = "none";
  document.body.appendChild(container);

  const chart = echarts.init(container, undefined, {
    renderer: format === "svg" ? "svg" : "canvas",
    width: EXPORT_WIDTH,
    height: EXPORT_HEIGHT,
  });
  try {
    chart.setOption(
      {
        ...option,
        color: ["#0047FF", "#0D0F12", "#5B46F6", "#00875A", "#B76E00", "#C81E1E"],
        backgroundColor: "#FFFFFF",
        animation: false,
        textStyle: {
          fontFamily: "Arial, Helvetica, sans-serif",
          color: "#4A505C",
        },
      },
      true,
    );
    const dataUrl = chart.getDataURL({
      type: format,
      pixelRatio: 2,
      backgroundColor: "#FFFFFF",
    });
    if (!dataUrl) throw new Error("Empty chart export");
    return dataUrl;
  } finally {
    chart.dispose();
    container.remove();
  }
}

/** Filesystem-safe ASCII filename stem derived from the chart title. */
export function chartExportStem(spec: ChartSpec): string {
  const ascii = (spec.title || "chart")
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
  return ascii || "chart";
}

/** Trigger a browser download for a data URL. */
export function downloadDataUrl(dataUrl: string, filename: string): void {
  const anchor = document.createElement("a");
  anchor.href = dataUrl;
  anchor.download = filename;
  anchor.rel = "noopener";
  anchor.style.display = "none";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
}
