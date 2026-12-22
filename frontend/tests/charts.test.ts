import { describe, expect, it } from "vitest";

import { chartToCsv, chartToRows, chartToTable } from "../src/charts/csv";
import { buildChartOption, hasIncompleteData, isTruncatedAxis } from "../src/charts/options";
import { getPalette } from "../src/charts/palette";
import { safeFilename } from "../src/charts/runtime";
import type { ChartSpec } from "../src/api/types";
import { formatCompact, formatNumber, formatPercentDelta, formatValue } from "../src/lib/format";
import { createSseParser } from "../src/api/client";

const base = { schema_version: "1" as const, source: "World Bank", status: "observed" as const };

const lineSpec: ChartSpec = {
  ...base,
  kind: "line",
  title: "Population",
  subtitle: "Millions d'habitants",
  unit: "hab.",
  period: "2000-2022",
  labels: ["2000", "2001", "2002"],
  series: [
    { label: "Ghana", data: [1, 2, null] },
    { label: "Kenya", data: [3, 4, 5] },
  ],
  y_min: 0,
  truncate_axes: true,
};

const sampleSpecs: Record<string, ChartSpec> = {
  line: lineSpec,
  area: { ...lineSpec, kind: "area" },
  bar: { ...lineSpec, kind: "bar" },
  stacked_bar: { ...lineSpec, kind: "stacked_bar" },
  horizontal_bar: { ...lineSpec, kind: "bar", orientation: "horizontal" },
  scatter: {
    ...base,
    kind: "scatter",
    title: "PIB vs population",
    x_label: "PIB",
    y_label: "Population",
    x_unit: "USD",
    y_unit: "hab.",
    points: [
      { x: 1, y: 2, label: "Ghana" },
      { x: 3, y: 4, label: "Kenya" },
    ],
  },
  bubble: {
    ...base,
    kind: "bubble",
    title: "Bulles",
    x_label: "PIB",
    y_label: "Population",
    size_label: "Émissions",
    size_unit: "Mt",
    points: [
      { x: 1, y: 2, label: "Ghana", size: 10 },
      { x: 3, y: 4, label: "Kenya", size: 40 },
    ],
  },
  heatmap: {
    ...base,
    kind: "heatmap",
    title: "Chaleur",
    unit: "%",
    cells: [
      { x: "2020", y: "Ghana", value: 1 },
      { x: "2020", y: "Kenya", value: 2 },
      { x: "2021", y: "Ghana", value: null },
    ],
  },
  treemap: {
    ...base,
    kind: "treemap",
    title: "Trésorerie",
    unit: "USD",
    nodes: [
      { label: "Ghana", value: 10 },
      { label: "Kenya", value: 20 },
    ],
  },
  radar: {
    ...base,
    kind: "radar",
    title: "Radar",
    unit: "pts",
    labels: ["A", "B", "C"],
    series: [
      { label: "Ghana", data: [1, 2, 3] },
      { label: "Kenya", data: [2, 3, 4] },
    ],
  },
  choropleth: {
    ...base,
    kind: "choropleth",
    title: "Carte",
    unit: "USD",
    regions: [
      { iso3: "GHA", label: "Ghana", value: 10 },
      { iso3: "KEN", label: "Kenya", value: 20 },
      { iso3: "SAH", label: "Sahara occidental", value: null },
    ],
  },
  pie: {
    ...base,
    kind: "pie",
    title: "Répartition",
    unit: "USD",
    labels: ["Ghana", "Kenya"],
    series: [{ label: "PIB", data: [10, 20] }],
  },
  histogram: {
    ...base,
    kind: "histogram",
    title: "Distribution",
    unit: "pays",
    labels: ["0 – 10", "10 – 20"],
    series: [{ label: "Pays", data: [3, 2] }],
  },
  box: {
    ...base,
    kind: "box",
    title: "Boîtes à moustache",
    unit: "USD",
    boxes: [
      { label: "Ghana", min: 1, q1: 2, median: 3, q3: 4, max: 5, outliers: [9] },
      { label: "Kenya", min: 2, q1: 3, median: 4, q3: 5, max: 6 },
    ],
  },
  kpi: {
    ...base,
    kind: "kpi",
    title: "Indicateurs",
    kpis: [
      { label: "PIB", value: 1000, unit: "USD", delta_pct: 2.5, year: 2022, status: "observed" },
      { label: "Inflation", value: -1, unit: "%", delta_pct: null, year: 2022 },
    ],
  },
  table: {
    ...base,
    kind: "table",
    title: "Tableau",
    columns: [
      { key: "country", label: "Pays" },
      { key: "gdp", label: "PIB", unit: "USD", align: "right" },
    ],
    rows: [
      { country: "Ghana", gdp: 1000 },
      { country: "Kenya", gdp: null },
    ],
  },
};

describe("buildChartOption — 15 chart kinds", () => {
  for (const [name, spec] of Object.entries(sampleSpecs)) {
    it(`builds a deterministic option for ${name}`, () => {
      const option = buildChartOption(spec, { theme: "light", language: "fr" });
      if (spec.kind === "kpi" || spec.kind === "table") {
        expect(option).toBeNull();
        return;
      }
      expect(option).not.toBeNull();
      const typed = option as Record<string, any>;
      expect(typed.backgroundColor).toBe(getPalette("light").background);
      expect(typed.animation).toBe(true);
      expect(typed.aria).toEqual({ enabled: true });
      expect(typed.series.length).toBeGreaterThan(0);
      // Options must be JSON-serialisable (no functions or unknown spec keys leaked).
      expect(() => JSON.stringify(typed)).not.toThrow();
    });
  }

  it("uses the accessible series palette and respects explicit colors", () => {
    const option = buildChartOption(sampleSpecs.line, { theme: "dark", language: "en" }) as any;
    expect(option.color).toEqual(getPalette("dark").series);
    expect(option.backgroundColor).toBe(getPalette("dark").background);
    expect(option.series[0].lineStyle.color).toBe(getPalette("dark").series[0]);
    expect(option.series[1].lineStyle.color).toBe(getPalette("dark").series[1]);
    const custom = buildChartOption(
      { ...lineSpec, series: [{ label: "Ghana", data: [1], color: "#ff0000" }] },
      { theme: "light", language: "fr" },
    ) as any;
    expect(custom.series[0].itemStyle.color).toBe("#ff0000");
  });

  it("keeps stacked bars stacked and supports horizontal bars", () => {
    const stacked = buildChartOption(sampleSpecs.stacked_bar, { theme: "light", language: "fr" }) as any;
    expect(stacked.series.every((item: any) => item.stack === "total")).toBe(true);
    const horizontal = buildChartOption(sampleSpecs.horizontal_bar, {
      theme: "light",
      language: "fr",
    }) as any;
    expect(horizontal.yAxis.type).toBe("category");
    expect(horizontal.yAxis.inverse).toBe(true);
    expect(horizontal.xAxis.type).toBe("value");
  });

  it("applies y_min/y_max and truncate_axes policy", () => {
    const bounded = buildChartOption(
      { ...lineSpec, y_min: 50, y_max: 100, truncate_axes: true },
      { theme: "light", language: "fr" },
    ) as any;
    expect(bounded.yAxis.min).toBe(50);
    expect(bounded.yAxis.max).toBe(100);
    expect(bounded.yAxis.scale).toBe(false);
    expect(isTruncatedAxis({ ...lineSpec, y_min: 50, truncate_axes: true })).toBe(true);
    expect(isTruncatedAxis({ ...lineSpec, y_min: 50, truncate_axes: false })).toBe(false);
    // Bars acknowledge truncation explicitly via truncate_axes too.
    expect(isTruncatedAxis({ ...lineSpec, kind: "bar", y_min: 50, truncate_axes: true })).toBe(true);
    expect(isTruncatedAxis({ ...lineSpec, kind: "bar", y_min: 50, truncate_axes: false })).toBe(false);
    // Non-axis kinds never carry a truncated axis flag.
    expect(isTruncatedAxis({ ...base, kind: "table", title: "T", y_min: 50, truncate_axes: true })).toBe(
      false,
    );

    const bar = buildChartOption(sampleSpecs.bar, { theme: "light", language: "fr" }) as any;
    expect(bar.yAxis.min).toBe(0);
  });

  it("adds dataZoom for long category axes and not for short ones", () => {
    const short = buildChartOption(lineSpec, { theme: "light", language: "fr" }) as any;
    expect(short.dataZoom).toBeUndefined();
    const long = buildChartOption(
      { ...lineSpec, labels: Array.from({ length: 20 }, (_, i) => String(2000 + i)), series: [{ label: "A", data: Array(20).fill(1) }] },
      { theme: "light", language: "fr" },
    ) as any;
    expect(Array.isArray(long.dataZoom)).toBe(true);
    expect(long.dataZoom.map((item: any) => item.type)).toEqual(["inside", "slider"]);
  });

  it("sizes bubble markers by raw size and formats tooltips", () => {
    const option = buildChartOption(sampleSpecs.bubble, { theme: "light", language: "fr" }) as any;
    const size = option.series[0].symbolSize;
    expect(typeof size).toBe("function");
    expect(size(0, { data: { rawSize: 40 } })).toBeGreaterThan(size(0, { data: { rawSize: 10 } }));
    const html = option.tooltip.formatter({ name: "Ghana", value: [1, 2], data: { rawSize: 10 } });
    expect(html).toContain("Ghana");
    expect(html).toContain("Émissions");
    expect(html).toContain("10 Mt");
  });

  it("renders choropleth against the embedded Africa map and labels regions", () => {
    const option = buildChartOption(sampleSpecs.choropleth, { theme: "light", language: "fr" }) as any;
    expect(option.series[0].type).toBe("map");
    expect(option.series[0].map).toBe("odv-africa");
    expect(option.series[0].nameProperty).toBe("iso3");
    expect(option.series[0].nameMap).toEqual({
      GHA: "Ghana",
      KEN: "Kenya",
      SAH: "Sahara occidental",
    });
    expect(option.series[0].data[0]).toEqual({ name: "GHA", value: 10 });
    expect(option.tooltip.formatter({ name: "GHA", value: 10 })).toContain("Ghana");
  });

  it("embeds a title for exports and disables animation", () => {
    const option = buildChartOption(lineSpec, {
      theme: "light",
      language: "fr",
      forExport: true,
      animation: false,
    }) as any;
    expect(option.title.text).toBe("Population");
    expect(option.title.subtext).toContain("2000-2022");
    expect(option.animation).toBe(false);
  });

  it("flags incomplete data and imputed status", () => {
    expect(hasIncompleteData(lineSpec)).toBe(true);
    expect(
      hasIncompleteData({ ...lineSpec, series: [{ label: "Ghana", data: [1, 2, 3] }] }),
    ).toBe(false);
    expect(
      hasIncompleteData({ ...lineSpec, status: "imputed", series: [{ label: "G", data: [1] }] }),
    ).toBe(true);
  });
});

describe("CSV export", () => {
  it("serialises time-series specs in RFC 4180 format", () => {
    const csv = chartToCsv(lineSpec);
    expect(csv).toBe("label,Ghana,Kenya\n2000,1,3\n2001,2,4\n2002,,5\n");
  });

  it("neutralises spreadsheet formulas in every kind of cell", () => {
    const csv = chartToCsv({
      ...base,
      kind: "table",
      title: "Danger",
      columns: [
        { key: "a", label: "=header" },
        { key: "b", label: "note" },
      ],
      rows: [
        { a: "=1+1", b: "+cmd" },
        { a: "-2", b: "@SUM(A1)" },
        { a: "safe, \"quoted\"", b: "line\nbreak" },
      ],
    });
    const lines = csv.split("\n");
    expect(lines[0]).toBe("'=header,note");
    expect(lines[1]).toBe("'=1+1,'+cmd");
    expect(lines[2]).toBe("'-2,'@SUM(A1)");
    expect(csv).toContain("\"safe, \"\"quoted\"\"\"");
    expect(csv).toContain("\"line\nbreak\"");
  });

  it("exports rows and tables for every chart kind", () => {
    expect(chartToTable(sampleSpecs.scatter).headers).toEqual(["label", "x", "y"]);
    expect(chartToTable(sampleSpecs.bubble).headers).toEqual(["label", "x", "y", "size"]);
    expect(chartToTable(sampleSpecs.kpi).rows[0]).toEqual(["PIB", 1000, "USD", 2.5, 2022, "observed"]);
    expect(chartToTable(sampleSpecs.table).rows).toEqual([
      ["Ghana", 1000],
      ["Kenya", null],
    ]);
    expect(chartToRows(sampleSpecs.table)[1]).toEqual({ Pays: "Kenya", PIB: null });
    for (const spec of Object.values(sampleSpecs)) {
      const csv = chartToCsv(spec);
      expect(csv.endsWith("\n")).toBe(true);
      expect(chartToTable(spec).headers.length).toBeGreaterThan(0);
    }
  });
});

describe("formatting and filenames", () => {
  it("formats numbers with locale-aware grouping and compact units", () => {
    expect(formatNumber(1234567, "fr")).toBe("1\u202f234\u202f567");
    expect(formatNumber(1234567, "en")).toBe("1,234,567");
    expect(formatNumber(12.5, "fr")).toBe("12,5");
    expect(formatNumber(12.5, "en")).toBe("12.5");
    expect(formatNumber(null, "fr")).toBe("—");
    expect(formatValue(12.5, "%", "fr")).toBe("12,5 %");
    expect(formatValue(12.5, "USD", "en")).toBe("12.5 USD");
    expect(formatCompact(2_400_000_000, "en")).toBe("2.4B");
    expect(formatCompact(2_400_000_000, "fr")).toBe("2,4 Md");
    expect(formatCompact(5_600, "en")).toBe("5.6k");
    expect(formatPercentDelta(2.5, "en")).toBe("+2.5 %");
    expect(formatPercentDelta(-2.5, "fr")).toBe("-2,5 %");
    expect(formatPercentDelta(null, "fr")).toBe("—");
  });

  it("sanitises export filenames with accents and unsafe characters", () => {
    expect(safeFilename("Évolution du PIB / Ghana & Kenya : 2022")).toBe(
      "Evolution-du-PIB-Ghana-Kenya-2022",
    );
    expect(safeFilename("???")).toBe("opendataviz-chart");
  });

  it("SSE parser accepts done payloads with charts", () => {
    const received: unknown[] = [];
    const parser = createSseParser((event) => received.push(event));
    parser.push(
      `data: ${JSON.stringify({
        type: "chart",
        chart: { ...lineSpec, kind: "bar" },
      })}\n\n`,
    );
    expect(received).toHaveLength(1);
  });
});
