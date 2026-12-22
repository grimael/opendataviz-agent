import type { ChartSpec, Language, Theme } from "../api/types";
import { formatCompact, formatNumber, formatValue } from "../lib/format";
import { AFRICA_MAP_NAME } from "./africa";
import { FONT_STACK, getPalette, sequentialRange } from "./palette";

export type ChartOption = Record<string, unknown>;

export interface OptionContext {
  theme: Theme;
  language: Language;
  /** Include title/subtitle inside the option (for PNG/SVG exports). */
  forExport?: boolean;
  /** CSS pixel width/height of the canvas (exports). */
  width?: number;
  height?: number;
  animation?: boolean;
}

type AnyRecord = Record<string, any>;

function tooltipBase(palette: ReturnType<typeof getPalette>): AnyRecord {
  return {
    confine: true,
    backgroundColor: palette.surface,
    borderColor: palette.grid,
    borderWidth: 1,
    textStyle: { color: palette.text, fontSize: 12, fontFamily: FONT_STACK },
  };
}

function valueAxisBase(palette: ReturnType<typeof getPalette>, locale: Language): AnyRecord {
  return {
    type: "value",
    axisLine: { show: false, lineStyle: { color: palette.axis } },
    axisTick: { show: false },
    axisLabel: { color: palette.muted, formatter: (value: number) => formatCompact(value, locale) },
    splitLine: { lineStyle: { color: palette.grid, opacity: 0.55 } },
  };
}

function categoryAxis(
  palette: ReturnType<typeof getPalette>,
  labels: string[],
  inverse = false,
): AnyRecord {
  return {
    type: "category",
    data: labels,
    inverse,
    axisLine: { lineStyle: { color: palette.axis } },
    axisTick: { show: false },
    axisLabel: { color: palette.muted, hideOverlap: true },
  };
}

function escapeHtml(text: string | number | null | undefined): string {
  return String(text ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function exportTitle(spec: ChartSpec, palette: ReturnType<typeof getPalette>): AnyRecord | undefined {
  const sub = [spec.subtitle, spec.period].filter(Boolean).join(" · ");
  return {
    text: spec.title,
    subtext: sub || undefined,
    left: 16,
    top: 12,
    textStyle: { color: palette.text, fontSize: 17, fontWeight: 600, fontFamily: FONT_STACK },
    subtextStyle: { color: palette.muted, fontSize: 12, fontFamily: FONT_STACK },
  };
}

/**
 * Build the ECharts option for a validated chart spec. Pure function: no DOM
 * access, no eval — only the whitelisted fields of the spec are read.
 * Returns null for non-ECharts kinds (kpi, table).
 */
export function buildChartOption(spec: ChartSpec, ctx: OptionContext): ChartOption | null {
  const kind = spec.kind;
  if (kind === "kpi" || kind === "table") return null;
  const palette = getPalette(ctx.theme);
  const locale: Language = spec.locale ?? ctx.language;
  const forExport = Boolean(ctx.forExport);
  const base: AnyRecord = {
    backgroundColor: palette.background,
    color: palette.series,
    animation: ctx.animation ?? !forExport,
    textStyle: { color: palette.text, fontFamily: FONT_STACK },
    aria: { enabled: true },
  };
  if (forExport) base.title = exportTitle(spec, palette);
  const top = forExport ? 78 : 18;

  if (
    kind === "line" ||
    kind === "area" ||
    kind === "bar" ||
    kind === "stacked_bar" ||
    kind === "histogram"
  ) {
    const labels = spec.labels ?? [];
    const seriesSpecs = spec.series ?? [];
    const isHistogram = kind === "histogram";
    const horizontal =
      (kind === "bar" || kind === "stacked_bar") && spec.orientation === "horizontal";
    const isBarLike = kind === "bar" || kind === "stacked_bar" || isHistogram;
    const unit = spec.unit ?? spec.y_unit ?? undefined;
    const valueAxis: AnyRecord = {
      ...valueAxisBase(palette, locale),
      name: unit ?? "",
      nameTextStyle: { color: palette.muted, fontSize: 11 },
      min: spec.y_min ?? (isBarLike ? 0 : undefined),
      max: spec.y_max,
      scale: !isBarLike && spec.y_min === undefined && spec.y_max === undefined,
    };
    const catAxis = categoryAxis(palette, labels, horizontal);
    const series = seriesSpecs.map((item, index) => {
      const color = item.color ?? palette.series[index % palette.series.length];
      const common: AnyRecord = {
        name: item.label,
        data: item.data,
        itemStyle: { color },
        emphasis: { focus: "series" },
      };
      if (kind === "line" || kind === "area") {
        return {
          ...common,
          type: "line",
          connectNulls: false,
          showSymbol: item.data.filter((v) => v !== null && v !== undefined).length <= 24,
          symbolSize: 6,
          lineStyle: { width: 2, color },
          ...(kind === "area" ? { areaStyle: { opacity: 0.16, color } } : {}),
        };
      }
      return {
        ...common,
        type: "bar",
        stack: kind === "stacked_bar" ? "total" : undefined,
        barMaxWidth: isHistogram ? undefined : 46,
        barCategoryGap: isHistogram ? "0%" : undefined,
        itemStyle: {
          color,
          borderRadius:
            kind === "bar"
              ? horizontal
                ? [0, 4, 4, 0]
                : [4, 4, 0, 0]
              : 0,
        },
      };
    });
    const grid = {
      left: 12,
      right: horizontal ? 28 : 20,
      top,
      bottom: 12,
      containLabel: true,
    };
    const tooltip = {
      ...tooltipBase(palette),
      trigger: "axis",
      axisPointer: { type: isBarLike ? "shadow" : "line" },
      valueFormatter: (value: unknown) =>
        value === null || value === undefined || value === ""
          ? "—"
          : formatValue(Number(value), unit, locale),
    };
    const zoomable = !horizontal && labels.length > 12;
    let legend: AnyRecord | undefined;
    if (seriesSpecs.length > 1) {
      legend = {
        show: true,
        type: "scroll",
        bottom: 0,
        textStyle: { color: palette.muted, fontSize: 11 },
        pageTextStyle: { color: palette.muted },
        inactiveColor: palette.grid,
      };
      grid.bottom = 44;
    }
    if (zoomable) {
      grid.bottom = (legend ? 44 : 12) + 26;
    }
    return {
      ...base,
      tooltip,
      legend,
      grid,
      dataZoom: zoomable
        ? [
            { type: "inside", start: 0, end: 100 },
            {
              type: "slider",
              start: 0,
              end: 100,
              height: 14,
              bottom: legend ? 24 : 4,
              borderColor: palette.grid,
              fillerColor: "rgba(148, 163, 184, 0.25)",
              textStyle: { color: palette.muted, fontSize: 10 },
            },
          ]
        : undefined,
      xAxis: horizontal ? valueAxis : catAxis,
      yAxis: horizontal ? { ...catAxis, inverse: true } : valueAxis,
      series,
    };
  }

  if (kind === "scatter" || kind === "bubble") {
    const points = spec.points ?? [];
    const isBubble = kind === "bubble";
    const xUnit = spec.x_unit ?? undefined;
    const yUnit = spec.y_unit ?? undefined;
    const sizeValues = points
      .map((point) => point.size)
      .filter((value): value is number => typeof value === "number" && Number.isFinite(value) && value >= 0);
    const maxSize = sizeValues.length ? Math.max(...sizeValues) : 0;
    const bubbleDiameter = (rawSize: number): number => {
      if (!isBubble || maxSize <= 0) return 12;
      const ratio = Math.sqrt(Math.max(0, rawSize) / maxSize);
      return 10 + ratio * 42;
    };
    const xAxis: AnyRecord = {
      ...valueAxisBase(palette, locale),
      name: spec.x_label ?? "",
      nameLocation: "middle",
      nameGap: 28,
      nameTextStyle: { color: palette.muted, fontSize: 11 },
      scale: spec.y_min === undefined && spec.y_max === undefined,
    };
    const yAxis: AnyRecord = {
      ...valueAxisBase(palette, locale),
      name: spec.y_label ?? "",
      nameTextStyle: { color: palette.muted, fontSize: 11 },
      scale: spec.y_min === undefined && spec.y_max === undefined,
      min: spec.y_min,
      max: spec.y_max,
    };
    const data = points.map((point) => ({
      name: point.label,
      value: [point.x, point.y],
      rawSize: point.size ?? null,
      itemStyle: { color: point.color ?? palette.series[0] },
    }));
    return {
      ...base,
      tooltip: {
        ...tooltipBase(palette),
        trigger: "item",
        formatter: (params: AnyRecord) => {
          const value = params.value as [number, number];
          const raw = params.data?.rawSize as number | null | undefined;
          const lines = [
            `<strong>${escapeHtml(params.name)}</strong>`,
            `${escapeHtml(spec.x_label)} : ${escapeHtml(formatValue(value[0], xUnit, locale))}`,
            `${escapeHtml(spec.y_label)} : ${escapeHtml(formatValue(value[1], yUnit, locale))}`,
          ];
          if (isBubble) {
            lines.push(
              `${escapeHtml(spec.size_label ?? "")} : ${escapeHtml(formatValue(raw ?? null, spec.size_unit, locale))}`,
            );
          }
          return lines.join("<br/>");
        },
      },
      grid: { left: 16, right: 24, top, bottom: 24, containLabel: true },
      xAxis,
      yAxis,
      series: [
        {
          type: "scatter",
          name: spec.y_label ?? spec.title,
          data,
          symbolSize: isBubble
            ? (_value: unknown, params: AnyRecord) =>
                bubbleDiameter(Number(params.data?.rawSize ?? 0))
            : 13,
          emphasis: { scale: 1.4 },
          label: {
            show: points.length <= 12,
            position: "right",
            formatter: "{b}",
            color: palette.muted,
            fontSize: 11,
          },
        },
      ],
    };
  }

  if (kind === "heatmap") {
    const cells = spec.cells ?? [];
    const xValues: string[] = [];
    const yValues: string[] = [];
    for (const cell of cells) {
      if (!xValues.includes(cell.x)) xValues.push(cell.x);
      if (!yValues.includes(cell.y)) yValues.push(cell.y);
    }
    const numeric = cells
      .map((cell) => cell.value)
      .filter((value): value is number => typeof value === "number" && Number.isFinite(value));
    const min = numeric.length ? Math.min(...numeric) : 0;
    const maxRaw = numeric.length ? Math.max(...numeric) : 1;
    const max = maxRaw > min ? maxRaw : min + 1;
    const unit = spec.unit ?? undefined;
    const xIndex = new Map(xValues.map((value, index) => [value, index]));
    const yIndex = new Map(yValues.map((value, index) => [value, index]));
    return {
      ...base,
      tooltip: {
        ...tooltipBase(palette),
        trigger: "item",
        formatter: (params: AnyRecord) => {
          const value = params.value as [number, number, number | null];
          return [
            `<strong>${escapeHtml(yValues[value[1]] ?? "")}</strong> · ${escapeHtml(xValues[value[0]] ?? "")}`,
            escapeHtml(formatValue(value[2] ?? null, unit, locale)),
          ].join("<br/>");
        },
      },
      grid: { left: 12, right: 20, top, bottom: 64, containLabel: true },
      xAxis: { ...categoryAxis(palette, xValues), splitArea: { show: true, areaStyle: { color: [palette.background, palette.surface] } }, axisLabel: { color: palette.muted, interval: "auto", hideOverlap: true } },
      yAxis: { ...categoryAxis(palette, yValues, true), splitArea: { show: false } },
      visualMap: {
        min,
        max,
        calculable: true,
        orient: "horizontal",
        left: "center",
        bottom: 4,
        itemWidth: 12,
        itemHeight: 120,
        text: [formatCompact(max, locale), formatCompact(min, locale)],
        textStyle: { color: palette.muted, fontSize: 11 },
        inRange: { color: sequentialRange(ctx.theme) },
      },
      series: [
        {
          type: "heatmap",
          data: cells.map((cell) => [
            xIndex.get(cell.x) ?? 0,
            yIndex.get(cell.y) ?? 0,
            cell.value ?? null,
          ]),
          label: { show: cells.length <= 60, color: palette.text, fontSize: 10 },
          emphasis: { itemStyle: { borderColor: palette.text, borderWidth: 1 } },
        },
      ],
    };
  }

  if (kind === "treemap") {
    const nodes = spec.nodes ?? [];
    const labelColor = ctx.theme === "dark" ? "#0b1220" : "#ffffff";
    return {
      ...base,
      tooltip: {
        ...tooltipBase(palette),
        trigger: "item",
        formatter: (params: AnyRecord) =>
          `<strong>${escapeHtml(params.name)}</strong><br/>${escapeHtml(
            formatValue(Number(params.value), spec.unit, locale),
          )}`,
      },
      series: [
        {
          type: "treemap",
          roam: false,
          nodeClick: false,
          breadcrumb: { show: false },
          width: "100%",
          height: forExport ? "86%" : "100%",
          top: forExport ? 64 : 0,
          data: nodes.map((node, index) => ({
            name: node.label,
            value: node.value,
            itemStyle: {
              color: node.color ?? palette.series[index % palette.series.length],
              borderColor: palette.background,
              borderWidth: 2,
              gapWidth: 2,
            },
          })),
          label: { show: true, color: labelColor, fontSize: 12, fontWeight: 500 },
          upperLabel: { show: false },
          emphasis: { itemStyle: { borderColor: palette.text, borderWidth: 2 } },
        },
      ],
    };
  }

  if (kind === "radar") {
    const labels = spec.labels ?? [];
    const seriesSpecs = spec.series ?? [];
    const values = seriesSpecs.flatMap((item) => item.data.filter((v): v is number => typeof v === "number"));
    const maxValue = values.length ? Math.max(...values) : 1;
    const minValue = values.length ? Math.min(...values) : 0;
    const max = maxValue > 0 ? maxValue : 1;
    const min = minValue < 0 ? minValue : 0;
    const unit = spec.unit ?? undefined;
    return {
      ...base,
      tooltip: {
        ...tooltipBase(palette),
        trigger: "item",
        formatter: (params: AnyRecord) => {
          const raw = (params.data?.raw ?? []) as Array<number | null>;
          const lines = [`<strong>${escapeHtml(params.name ?? "")}</strong>`];
          labels.forEach((label, index) => {
            lines.push(
              `${escapeHtml(label)} : ${escapeHtml(formatValue(raw[index] ?? null, unit, locale))}`,
            );
          });
          return lines.join("<br/>");
        },
      },
      radar: {
        indicator: labels.map((label) => ({ name: label, min, max })),
        center: ["50%", forExport ? "56%" : "52%"],
        radius: forExport ? "62%" : "68%",
        axisName: { color: palette.muted, fontSize: 11 },
        axisLine: { lineStyle: { color: palette.grid } },
        splitLine: { lineStyle: { color: palette.grid } },
        splitArea: { areaStyle: { color: [palette.surface, palette.background] } },
      },
      series: [
        {
          type: "radar",
          emphasis: { focus: "series" },
          data: seriesSpecs.map((item, index) => {
            const color = item.color ?? palette.series[index % palette.series.length];
            return {
              name: item.label,
              value: item.data.map((v) => (v === null || v === undefined ? min : v)),
              raw: item.data,
              itemStyle: { color },
              lineStyle: { color, width: 2 },
              areaStyle: { color, opacity: 0.14 },
            };
          }),
        },
      ],
    };
  }

  if (kind === "pie") {
    const labels = spec.labels ?? [];
    const rawValues = spec.series?.[0]?.data ?? [];
    const unit = spec.unit ?? undefined;
    const values = labels.map((_, index) => {
      const value = rawValues[index];
      return typeof value === "number" && Number.isFinite(value) && value > 0 ? value : 0;
    });
    const total = values.reduce((sum, value) => sum + value, 0);
    const showLabels = labels.length <= 8;
    return {
      ...base,
      tooltip: {
        ...tooltipBase(palette),
        trigger: "item",
        formatter: (params: AnyRecord) => {
          const value = Number(params.value ?? 0);
          const share = total > 0 ? formatNumber((value / total) * 100, locale, 1) : "—";
          return [
            `<strong>${escapeHtml(params.name)}</strong>`,
            `${escapeHtml(formatValue(value, unit, locale))} · ${escapeHtml(share)} %`,
          ].join("<br/>");
        },
      },
      legend: {
        show: labels.length > 1,
        type: "scroll",
        bottom: 0,
        textStyle: { color: palette.muted, fontSize: 11 },
        pageTextStyle: { color: palette.muted },
        inactiveColor: palette.grid,
      },
      series: [
        {
          type: "pie",
          name: spec.series?.[0]?.label ?? spec.title,
          radius: "62%",
          center: ["50%", forExport ? "55%" : labels.length > 1 ? "46%" : "50%"],
          avoidLabelOverlap: true,
          itemStyle: { borderColor: palette.background, borderWidth: 1.5 },
          label: {
            show: showLabels,
            color: palette.text,
            fontSize: 11,
            formatter: "{b}\n{d}%",
          },
          labelLine: { show: showLabels, lineStyle: { color: palette.grid } },
          emphasis: { scale: true, scaleSize: 6 },
          data: labels.map((label, index) => ({
            name: label,
            value: values[index],
            itemStyle: { color: palette.series[index % palette.series.length] },
          })),
        },
      ],
    };
  }

  if (kind === "box") {
    const boxes = spec.boxes ?? [];
    const labels = boxes.map((item) => item.label);
    const unit = spec.unit ?? undefined;
    const outliers = boxes.flatMap((item, index) =>
      (item.outliers ?? []).map((value) => [index, value]),
    );
    return {
      ...base,
      tooltip: {
        ...tooltipBase(palette),
        trigger: "item",
        formatter: (params: AnyRecord) => {
          const isOutlier = params.seriesType === "scatter";
          const index = Number(
            isOutlier && Array.isArray(params.value) ? params.value[0] : params.dataIndex ?? -1,
          );
          const item = boxes[index];
          if (!item) return escapeHtml(params.name ?? "");
          if (isOutlier) {
            const raw = Array.isArray(params.value) ? params.value[1] : params.value;
            const label = locale === "fr" ? "Valeur atypique" : "Outlier";
            return `<strong>${escapeHtml(item.label)}</strong><br/>${escapeHtml(label)} : ${escapeHtml(
              formatValue(Number(raw), unit, locale),
            )}`;
          }
          const lines = [
            `<strong>${escapeHtml(item.label)}</strong>`,
            `min : ${escapeHtml(formatValue(item.min, unit, locale))}`,
            `Q1 : ${escapeHtml(formatValue(item.q1, unit, locale))}`,
            `${locale === "fr" ? "médiane" : "median"} : ${escapeHtml(formatValue(item.median, unit, locale))}`,
            `Q3 : ${escapeHtml(formatValue(item.q3, unit, locale))}`,
            `max : ${escapeHtml(formatValue(item.max, unit, locale))}`,
          ];
          return lines.join("<br/>");
        },
      },
      grid: { left: 12, right: 20, top, bottom: 28, containLabel: true },
      xAxis: { ...categoryAxis(palette, labels), axisLabel: { color: palette.muted, interval: 0, rotate: labels.length > 8 ? 30 : 0, hideOverlap: true } },
      yAxis: {
        ...valueAxisBase(palette, locale),
        name: unit ?? "",
        nameTextStyle: { color: palette.muted, fontSize: 11 },
        scale: true,
      },
      series: [
        {
          type: "boxplot",
          name: spec.title,
          data: boxes.map((item) => [item.min, item.q1, item.median, item.q3, item.max]),
          itemStyle: {
            color: palette.surface,
            borderColor: palette.series[0],
            borderWidth: 1.6,
          },
          emphasis: { itemStyle: { borderColor: palette.text, borderWidth: 2 } },
        },
        ...(outliers.length
          ? [
              {
                type: "scatter",
                name: spec.title,
                symbolSize: 7,
                data: outliers,
                itemStyle: { color: palette.series[4] ?? palette.series[0] },
              },
            ]
          : []),
      ],
    };
  }

  if (kind === "choropleth") {
    const regions = spec.regions ?? [];
    const numeric = regions
      .map((region) => region.value)
      .filter((value): value is number => typeof value === "number" && Number.isFinite(value));
    const min = numeric.length ? Math.min(...numeric) : 0;
    const maxRaw = numeric.length ? Math.max(...numeric) : 1;
    const max = maxRaw > min ? maxRaw : min + 1;
    const nameMap: Record<string, string> = {};
    for (const region of regions) {
      if (region.label) nameMap[region.iso3] = region.label;
    }
    const unit = spec.unit ?? undefined;
    return {
      ...base,
      tooltip: {
        ...tooltipBase(palette),
        trigger: "item",
        formatter: (params: AnyRecord) => {
          const display = nameMap[String(params.name)] ?? params.name;
          const value = params.value;
          const formatted = typeof value === "number" ? formatValue(value, unit, locale) : "—";
          return `<strong>${escapeHtml(display)}</strong><br/>${escapeHtml(formatted)}`;
        },
      },
      visualMap: {
        min,
        max,
        calculable: true,
        orient: "horizontal",
        left: "center",
        bottom: 4,
        itemWidth: 12,
        itemHeight: 120,
        text: [formatCompact(max, locale), formatCompact(min, locale)],
        textStyle: { color: palette.muted, fontSize: 11 },
        inRange: { color: sequentialRange(ctx.theme) },
      },
      series: [
        {
          type: "map",
          map: AFRICA_MAP_NAME,
          nameProperty: "iso3",
          nameMap,
          roam: false,
          selectedMode: false,
          top,
          bottom: 48,
          left: 8,
          right: 8,
          itemStyle: {
            areaColor: palette.surface,
            borderColor: palette.background,
            borderWidth: 0.6,
          },
          emphasis: {
            label: { show: false },
            itemStyle: { areaColor: palette.axis, borderColor: palette.text },
          },
          select: { disabled: true },
          label: { show: false },
          data: regions.map((region) => ({
            name: region.iso3,
            value: typeof region.value === "number" ? region.value : null,
          })),
        },
      ],
    };
  }

  return null;
}

/** True when the spec deliberately starts a value axis above zero. */
export function isTruncatedAxis(spec: ChartSpec): boolean {
  return Boolean(
    spec.truncate_axes &&
      typeof spec.y_min === "number" &&
      spec.y_min > 0 &&
      spec.kind !== "kpi" &&
      spec.kind !== "table" &&
      spec.kind !== "treemap" &&
      spec.kind !== "heatmap" &&
      spec.kind !== "choropleth" &&
      spec.kind !== "pie" &&
      spec.kind !== "box",
  );
}

/** True when the chart shows imputed/mixed/projected or missing data points. */
export function hasIncompleteData(spec: ChartSpec): boolean {
  if (spec.status === "imputed" || spec.status === "mixed") return true;
  if (spec.series?.some((series) => series.data.some((value) => value === null || value === undefined))) {
    return true;
  }
  if (spec.cells?.some((cell) => cell.value === null || cell.value === undefined)) return true;
  if (spec.points?.some((point) => point.size === null || point.size === undefined) && spec.kind === "bubble") {
    return true;
  }
  return false;
}

/** Format a value for legends/labels using the spec locale. */
export function formatSpecValue(
  value: number | null | undefined,
  spec: ChartSpec,
  language: Language,
  unit?: string | null,
): string {
  const locale = spec.locale ?? language;
  if (unit === undefined) return formatValue(value, spec.unit, locale);
  return formatValue(value, unit, locale);
}

export { formatNumber };
