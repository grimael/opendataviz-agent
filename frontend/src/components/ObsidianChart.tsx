"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import type { ChartSpec, Language } from "@/api/types";
import { buildChartOption } from "@/charts/options";
import { chartToCsv } from "@/charts/csv";
import {
  chartExportStem,
  downloadDataUrl,
  renderChartImage,
  type ChartImageFormat,
} from "@/charts/export";
import { AFRICA_GEO, AFRICA_MAP_NAME } from "@/charts/africa";
import { IconClose, IconExpand } from "./Icons";

interface ObsidianChartProps {
  spec: ChartSpec;
  locale: Language;
}

const STATUS_LABELS: Record<string, Record<Language, { label: string; style: string }>> = {
  observed: {
    fr: { label: "OBSERVÉ", style: "text-[#00875A] border-[#00875A]/30 bg-[#00875A14]" },
    en: { label: "OBSERVED", style: "text-[#00875A] border-[#00875A]/30 bg-[#00875A14]" },
  },
  imputed: {
    fr: { label: "IMPUTÉ", style: "text-[#B76E00] border-[#B76E00]/30 bg-[#B76E0014]" },
    en: { label: "IMPUTED", style: "text-[#B76E00] border-[#B76E00]/30 bg-[#B76E0014]" },
  },
  mixed: {
    fr: { label: "MIXTE", style: "text-[#B76E00] border-[#B76E00]/30 bg-[#B76E0014]" },
    en: { label: "MIXED", style: "text-[#B76E00] border-[#B76E00]/30 bg-[#B76E0014]" },
  },
  projected_reliable: {
    fr: { label: "PROJETÉ", style: "text-[#5B46F6] border-[#5B46F6]/30 bg-[#5B46F614]" },
    en: { label: "PROJECTED", style: "text-[#5B46F6] border-[#5B46F6]/30 bg-[#5B46F614]" },
  },
};

function EChartCanvas({ spec, locale, height = 260 }: { spec: ChartSpec; locale: Language; height?: number }) {
  const ref = useRef<HTMLDivElement | null>(null);
  const instanceRef = useRef<import("echarts").ECharts | null>(null);

  const option = useMemo(() => {
    try {
      return buildChartOption(spec, { theme: "light", language: locale });
    } catch {
      return null;
    }
  }, [spec, locale]);

  useEffect(() => {
    let active = true;
    const el = ref.current;
    if (!el || !option) return;

    (async () => {
      const echarts = await import("echarts");
      if (!active || !ref.current) return;
      if (spec.kind === "choropleth" && !echarts.getMap(AFRICA_MAP_NAME)) {
        echarts.registerMap(
          AFRICA_MAP_NAME,
          AFRICA_GEO as unknown as Parameters<typeof echarts.registerMap>[1],
        );
      }
      const chart =
        echarts.getInstanceByDom(ref.current) ??
        echarts.init(ref.current, undefined, { renderer: "canvas" });
      instanceRef.current = chart;
      chart.setOption(
        {
          ...option,
          color: ["#0047FF", "#0D0F12", "#5B46F6", "#00875A", "#B76E00", "#C81E1E"],
          backgroundColor: "transparent",
          textStyle: {
            fontFamily: "var(--font-sans), 'Space Grotesk', ui-sans-serif, sans-serif",
            color: "#4A505C",
          },
        },
        true,
      );
      chart.resize();
    })();

    const observer = new ResizeObserver(() => {
      instanceRef.current?.resize();
    });
    observer.observe(el);

    return () => {
      active = false;
      observer.disconnect();
    };
  }, [option, spec.kind]);

  useEffect(() => {
    return () => {
      instanceRef.current?.dispose();
      instanceRef.current = null;
    };
  }, []);

  if (!option) {
    return (
      <div className="font-mono-term flex h-40 items-center justify-center border border-[#D8DCE3] bg-[#F4F5F7] text-[11px] uppercase tracking-wider text-[#7A818E]">
        {locale === "fr" ? "Données insuffisantes" : "Insufficient data"}
      </div>
    );
  }

  return <div ref={ref} style={{ height, width: "100%" }} />;
}

export function ObsidianChart({ spec, locale }: ObsidianChartProps) {
  const [expanded, setExpanded] = useState(false);
  const [exporting, setExporting] = useState<ChartImageFormat | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);

  const badge = spec.status ? STATUS_LABELS[spec.status]?.[locale] : undefined;
  // KPI tiles and tables are DOM components, not ECharts canvases.
  const supportsImageExport = spec.kind !== "kpi" && spec.kind !== "table";

  const downloadCsv = () => {
    const csv = chartToCsv(spec);
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${chartExportStem(spec)}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const downloadImage = async (format: ChartImageFormat) => {
    if (exporting) return;
    setExporting(format);
    setExportError(null);
    try {
      const dataUrl = await renderChartImage(spec, locale, format);
      downloadDataUrl(dataUrl, `${chartExportStem(spec)}.${format}`);
    } catch {
      setExportError(
        locale === "fr" ? "Export image impossible pour ce graphique." : "Image export failed for this chart.",
      );
    } finally {
      setExporting(null);
    }
  };

  const renderExportControls = (variant: "compact" | "full") => {
    const base =
      variant === "compact"
        ? "font-mono-term btn-outline h-7 px-1.5 text-[9.5px] font-semibold uppercase tracking-wider disabled:opacity-50"
        : "btn-outline-strong font-mono-term flex items-center gap-1.5 px-3 py-1.5 text-[11px] font-semibold uppercase disabled:opacity-50";
    return (
      <>
        <button
          type="button"
          onClick={downloadCsv}
          title={locale === "fr" ? "Télécharger les données (CSV)" : "Download data (CSV)"}
          className={base}
        >
          CSV
        </button>
        {supportsImageExport
          ? (["png", "svg"] as const).map((format) => (
              <button
                key={format}
                type="button"
                onClick={() => void downloadImage(format)}
                disabled={exporting !== null}
                title={
                  locale === "fr"
                    ? `Télécharger le graphique en ${format.toUpperCase()}`
                    : `Download chart as ${format.toUpperCase()}`
                }
                className={base}
              >
                {exporting === format ? "…" : format.toUpperCase()}
              </button>
            ))
          : null}
      </>
    );
  };

  const renderContent = (height: number) => {
    if (spec.kind === "kpi" && spec.kpis?.length) {
      return (
        <div className="grid grid-cols-2 border-t border-l border-[#D8DCE3]">
          {spec.kpis.map((item, idx) => (
            <div
              key={`${item.label}-${idx}`}
              className="border-r border-b border-[#D8DCE3] bg-[#F4F5F7] p-3.5"
            >
              <div className="font-mono-term text-[10px] font-semibold uppercase tracking-[0.06em] text-[#7A818E]">
                {item.label}
              </div>
              <div className="font-mono-term mt-1.5 text-xl font-bold text-[#0D0F12]">
                {Number.isFinite(item.value)
                  ? item.value.toLocaleString(locale === "fr" ? "fr-FR" : "en-US", {
                      maximumFractionDigits: 2,
                    })
                  : "—"}
                {item.unit ? (
                  <span className="ml-1 text-[11px] font-medium text-[#7A818E]">{item.unit}</span>
                ) : null}
              </div>
              {item.delta_pct != null ? (
                <div
                  className={`font-mono-term mt-1 text-[11px] font-semibold ${
                    item.delta_pct >= 0 ? "text-[#00875A]" : "text-[#C81E1E]"
                  }`}
                >
                  {item.delta_pct >= 0 ? "+" : ""}
                  {item.delta_pct.toFixed(1)}%
                </div>
              ) : null}
            </div>
          ))}
        </div>
      );
    }

    if (spec.kind === "table" && spec.columns?.length && spec.rows?.length) {
      return (
        <div className="max-h-72 overflow-auto border border-[#D8DCE3]">
          <table className="w-full border-collapse text-left text-xs">
            <thead className="font-mono-term sticky top-0 bg-[#F4F5F7] text-[10px] font-semibold uppercase tracking-[0.06em] text-[#4A505C]">
              <tr>
                {spec.columns.map((col) => (
                  <th
                    key={col.key}
                    className={`border-b border-[#D8DCE3] px-3 py-2 ${
                      col.align === "right" ? "text-right" : ""
                    }`}
                  >
                    {col.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-[#D8DCE3]">
              {spec.rows.slice(0, 50).map((row, idx) => (
                <tr key={idx} className="transition-colors hover:bg-[#F4F5F7]">
                  {spec.columns!.map((col) => {
                    const val = row[col.key];
                    const formatted =
                      typeof val === "number"
                        ? val.toLocaleString(locale === "fr" ? "fr-FR" : "en-US", {
                            maximumFractionDigits: 2,
                          })
                        : val == null
                          ? "—"
                          : String(val);
                    return (
                      <td
                        key={col.key}
                        className={`px-3 py-2 text-[#0D0F12] ${
                          typeof val === "number" || col.align === "right"
                            ? "font-mono-term text-right font-medium"
                            : ""
                        }`}
                      >
                        {formatted}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
    }

    return <EChartCanvas spec={spec} locale={locale} height={height} />;
  };

  return (
    <>
      <article className="border border-[#D8DCE3] bg-white">
        <div className="flex items-start justify-between gap-3 border-b border-[#D8DCE3] bg-[#F4F5F7] px-3.5 py-2.5">
          <div className="min-w-0">
            <h3 className="truncate text-[13px] font-bold tracking-[-0.01em] text-[#0D0F12]">
              {spec.title}
            </h3>
            <div className="mt-1 flex flex-wrap items-center gap-2 text-[10.5px] text-[#4A505C]">
              {spec.subtitle ? <span>{spec.subtitle}</span> : null}
              {spec.unit ? (
                <span className="font-mono-term font-medium text-[#0D0F12]">{spec.unit}</span>
              ) : null}
              {badge ? (
                <span
                  className={`font-mono-term border px-1.5 py-0.5 text-[9.5px] font-semibold tracking-wider ${badge.style}`}
                >
                  {badge.label}
                </span>
              ) : null}
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-1">
            {renderExportControls("compact")}
            <button
              type="button"
              onClick={() => setExpanded(true)}
              title={locale === "fr" ? "Plein écran" : "Fullscreen"}
              className="btn-outline flex h-7 w-7 items-center justify-center"
            >
              <IconExpand />
            </button>
          </div>
        </div>

        <div className="p-3.5">{renderContent(240)}</div>

        <div className="font-mono-term flex items-center justify-between border-t border-[#D8DCE3] px-3.5 py-2 text-[10px] uppercase tracking-[0.04em] text-[#7A818E]">
          <span className="truncate">{spec.source}</span>
          {spec.period ? <span className="shrink-0">{spec.period}</span> : null}
        </div>

        {exportError ? (
          <div className="border-t border-[#C81E1E]/30 bg-[#C81E1E14] px-3.5 py-2 text-[11px] font-medium text-[#C81E1E]">
            {exportError}
          </div>
        ) : null}
      </article>

      {expanded ? (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-[#0D0F12]/50 p-6"
          onClick={() => setExpanded(false)}
        >
          <div
            className="w-full max-w-5xl border border-[#0D0F12] bg-white"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-[#D8DCE3] bg-[#F4F5F7] px-5 py-3.5">
              <div>
                <h2 className="text-[16px] font-bold tracking-tight text-[#0D0F12]">
                  {spec.title}
                </h2>
                <p className="font-mono-term mt-0.5 text-[10.5px] uppercase tracking-wider text-[#7A818E]">
                  {spec.source}
                  {spec.period ? ` · ${spec.period}` : ""}
                </p>
              </div>
              <div className="flex items-center gap-2">
                {renderExportControls("full")}
                <button
                  type="button"
                  onClick={() => setExpanded(false)}
                  className="btn-outline-strong flex h-8 w-8 items-center justify-center"
                >
                  <IconClose />
                </button>
              </div>
            </div>
            <div className="p-5">{renderContent(460)}</div>
          </div>
        </div>
      ) : null}
    </>
  );
}
