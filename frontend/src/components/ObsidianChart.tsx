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
    fr: { label: "OBSERVÉ", style: "bg-[#00875A]/10 text-[#00875A]" },
    en: { label: "OBSERVED", style: "bg-[#00875A]/10 text-[#00875A]" },
  },
  imputed: {
    fr: { label: "IMPUTÉ", style: "bg-[#B76E00]/10 text-[#B76E00]" },
    en: { label: "IMPUTED", style: "bg-[#B76E00]/10 text-[#B76E00]" },
  },
  mixed: {
    fr: { label: "MIXTE", style: "bg-[#B76E00]/10 text-[#B76E00]" },
    en: { label: "MIXED", style: "bg-[#B76E00]/10 text-[#B76E00]" },
  },
  projected_reliable: {
    fr: { label: "PROJETÉ", style: "bg-[#5B46F6]/10 text-[#5B46F6]" },
    en: { label: "PROJECTED", style: "bg-[#5B46F6]/10 text-[#5B46F6]" },
  },
};

function EChartCanvas({
  spec,
  locale,
  height = 260,
}: {
  spec: ChartSpec;
  locale: Language;
  height?: number | string;
}) {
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
      <div className="font-mono-term flex h-40 items-center justify-center rounded-xl bg-[#F4F5F7] text-[11px] uppercase tracking-wider text-[#7A818E] ring-1 ring-black/[0.04]">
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

  useEffect(() => {
    if (!expanded) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setExpanded(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [expanded]);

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
        ? "font-mono-term inline-flex h-8 items-center rounded-lg bg-[#F4F5F7] px-2.5 text-[10px] font-semibold uppercase tracking-wider text-[#4A505C] transition-all duration-150 hover:bg-[#0047FF]/10 hover:text-[#0047FF] active:scale-95 disabled:cursor-default disabled:opacity-50 sm:h-7 sm:px-2 sm:text-[9.5px]"
        : "font-mono-term inline-flex h-9 items-center rounded-full bg-[#F4F5F7] px-3.5 text-[11px] font-semibold uppercase tracking-wider text-[#4A505C] transition-all duration-150 hover:bg-[#0047FF]/10 hover:text-[#0047FF] active:scale-95 disabled:cursor-default disabled:opacity-50 sm:h-8";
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

  const renderContent = (height: number | string) => {
    if (spec.kind === "kpi" && spec.kpis?.length) {
      return (
        <div className="grid grid-cols-2 gap-2 sm:gap-2.5">
          {spec.kpis.map((item, idx) => (
            <div
              key={`${item.label}-${idx}`}
              className="min-w-0 rounded-2xl bg-[#F4F5F7] p-3 transition-colors duration-150 hover:bg-[#EEF1F6] sm:p-3.5"
            >
              <div className="font-mono-term break-words text-[9.5px] font-semibold uppercase tracking-[0.05em] text-[#7A818E] sm:text-[10px] sm:tracking-[0.06em]">
                {item.label}
              </div>
              <div className="font-mono-term mt-1.5 break-words text-[17px] font-bold text-[#0D0F12] sm:text-xl">
                {Number.isFinite(item.value)
                  ? item.value.toLocaleString(locale === "fr" ? "fr-FR" : "en-US", {
                      maximumFractionDigits: 2,
                    })
                  : "—"}
                {item.unit ? (
                  <span className="ml-1 text-[10.5px] font-medium text-[#7A818E] sm:text-[11px]">{item.unit}</span>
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
        <div className="chat-scroll max-h-72 overflow-auto rounded-xl ring-1 ring-black/[0.05]">
          <table className="w-max min-w-full border-collapse text-left text-xs">
            <thead className="font-mono-term sticky top-0 bg-[#F4F5F7] text-[10px] font-semibold uppercase tracking-[0.06em] text-[#4A505C]">
              <tr>
                {spec.columns.map((col) => (
                  <th
                    key={col.key}
                    className={`whitespace-nowrap border-b border-black/[0.05] px-3 py-2 ${
                      col.align === "right" ? "text-right" : ""
                    }`}
                  >
                    {col.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-black/[0.04]">
              {spec.rows.slice(0, 50).map((row, idx) => (
                <tr key={idx} className="transition-colors duration-150 hover:bg-[#F7F8FA]">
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
                        className={`whitespace-nowrap px-3 py-2 text-[#0D0F12] ${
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
      <article className="overflow-hidden rounded-2xl bg-white shadow-sm ring-1 ring-black/[0.06] transition-shadow duration-200 hover:shadow-md">
        <div className="px-3.5 pb-2 pt-3 sm:px-4 sm:pt-3.5">
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <h3 className="line-clamp-2 text-[13.5px] font-bold leading-snug tracking-[-0.01em] text-[#0D0F12] sm:truncate sm:text-[13px]">
                {spec.title}
              </h3>
              <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[10px] text-[#4A505C] sm:text-[10.5px]">
                {spec.subtitle ? <span>{spec.subtitle}</span> : null}
                {spec.unit ? (
                  <span className="font-mono-term font-medium text-[#0D0F12]">{spec.unit}</span>
                ) : null}
                {badge ? (
                  <span
                    className={`font-mono-term rounded-full px-2 py-0.5 text-[9px] font-semibold uppercase tracking-wider ${badge.style}`}
                  >
                    {badge.label}
                  </span>
                ) : null}
              </div>
            </div>
            <button
              type="button"
              onClick={() => setExpanded(true)}
              title={locale === "fr" ? "Plein écran" : "Fullscreen"}
              aria-label={locale === "fr" ? "Ouvrir en plein écran" : "Open fullscreen"}
              className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-[#F4F5F7] text-[#4A505C] transition-all duration-150 hover:bg-[#0047FF]/10 hover:text-[#0047FF] active:scale-95 sm:h-7 sm:w-7"
            >
              <IconExpand />
            </button>
          </div>
          <div className="mt-2.5 flex flex-wrap items-center gap-1">
            {renderExportControls("compact")}
          </div>
        </div>

        <div className="px-2.5 pb-2 sm:px-3">{renderContent("clamp(210px, 58vw, 250px)")}</div>

        <div className="font-mono-term flex items-center justify-between gap-2 px-3.5 pb-3 text-[9px] uppercase tracking-[0.04em] text-[#7A818E] sm:px-4 sm:text-[9.5px]">
          <span className="truncate">{spec.source}</span>
          {spec.period ? <span className="shrink-0">{spec.period}</span> : null}
        </div>

        {exportError ? (
          <div className="mx-3 mb-3 rounded-xl bg-[#C81E1E]/[0.08] px-3.5 py-2 text-[11px] font-medium text-[#C81E1E]">
            {exportError}
          </div>
        ) : null}
      </article>

      {expanded ? (
        <div
          className="fixed inset-0 z-50 flex items-end justify-center bg-[#0D0F12]/45 backdrop-blur-sm sm:items-center sm:p-6"
          onClick={() => setExpanded(false)}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-label={spec.title}
            className="chat-scroll max-h-[calc(100dvh-0.75rem)] w-full max-w-5xl overflow-y-auto rounded-t-3xl bg-white shadow-2xl ring-1 ring-black/10 sm:max-h-[calc(100dvh-3rem)] sm:rounded-3xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex flex-wrap items-start justify-between gap-2.5 px-4 pb-2.5 pt-4 sm:items-center sm:gap-3 sm:px-6 sm:pb-3">
              <div className="min-w-0 flex-1">
                <h2 className="break-words text-[15.5px] font-bold leading-snug tracking-tight text-[#0D0F12] sm:text-[16px]">
                  {spec.title}
                </h2>
                <p className="font-mono-term mt-1 break-words text-[10px] uppercase tracking-wider text-[#7A818E] sm:text-[10.5px]">
                  {spec.source}
                  {spec.period ? ` · ${spec.period}` : ""}
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                {renderExportControls("full")}
                <button
                  type="button"
                  onClick={() => setExpanded(false)}
                  title={locale === "fr" ? "Fermer" : "Close"}
                  aria-label={locale === "fr" ? "Fermer le plein écran" : "Close fullscreen"}
                  className="inline-flex h-9 w-9 items-center justify-center rounded-full bg-[#0D0F12] text-white transition-all duration-150 hover:bg-[#0047FF] active:scale-95 sm:h-8 sm:w-8"
                >
                  <IconClose />
                </button>
              </div>
            </div>
            <div className="px-3 pb-[max(1rem,env(safe-area-inset-bottom))] sm:px-6 sm:pb-6">
              {renderContent("max(210px, min(460px, 50dvh))")}
            </div>
            {exportError ? (
              <div className="mx-5 mb-4 rounded-xl bg-[#C81E1E]/[0.08] px-3.5 py-2 text-[11px] font-medium text-[#C81E1E] sm:mx-6">
                {exportError}
              </div>
            ) : null}
          </div>
        </div>
      ) : null}
    </>
  );
}
