import { Component, useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

import type { ChartKind, ChartSpec, Language, Theme } from "../api/types";
import { AFRICA_ISO3 } from "../charts/africa";
import { hasIncompleteData, isTruncatedAxis } from "../charts/options";
import { exportChartCsv, exportChartPng, exportChartSvg } from "../charts/runtime";
import { translate, type TranslationKey } from "../i18n/translations";
import { useDialogA11y } from "../lib/useDialogA11y";
import { DataTable } from "./DataTable";
import { EChart } from "./EChart";
import { KpiCards } from "./KpiCards";
import { StatusBadge } from "./StatusBadge";

const KIND_KEYS: Record<ChartKind, TranslationKey> = {
  line: "kind.line",
  area: "kind.area",
  bar: "kind.bar",
  stacked_bar: "kind.stacked_bar",
  scatter: "kind.scatter",
  bubble: "kind.bubble",
  heatmap: "kind.heatmap",
  treemap: "kind.treemap",
  radar: "kind.radar",
  choropleth: "kind.choropleth",
  pie: "kind.pie",
  histogram: "kind.histogram",
  box: "kind.box",
  kpi: "kind.kpi",
  table: "kind.table",
};

interface ChartCardProps {
  chart: ChartSpec;
  theme: Theme;
  language: Language;
  pinned?: boolean;
  onTogglePin?: (chart: ChartSpec) => void;
  onRemove?: () => void;
}

class ChartErrorBoundary extends Component<
  { fallback: string; children: ReactNode },
  { failed: boolean }
> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    if (this.state.failed) {
      return (
        <p className="state-error" role="alert">
          {this.props.fallback}
        </p>
      );
    }
    return this.props.children;
  }
}

function unmappedRegions(chart: ChartSpec): string[] {
  if (chart.kind !== "choropleth") return [];
  return (chart.regions ?? [])
    .filter((region) => !AFRICA_ISO3.has(region.iso3))
    .map((region) => region.label ?? region.iso3);
}

function ChartBody({ chart, theme, language }: { chart: ChartSpec; theme: Theme; language: Language }) {
  if (chart.kind === "kpi") return <KpiCards spec={chart} language={language} />;
  if (chart.kind === "table") return <DataTable spec={chart} language={language} />;
  const unmapped = unmappedRegions(chart);
  return (
    <>
      <EChart spec={chart} theme={theme} language={language} />
      {unmapped.length > 0 && (
        <p className="chart-unmapped">
          {translate(language, "viz.unmapped")} : {unmapped.join(", ")}
        </p>
      )}
    </>
  );
}

export function ChartCard({
  chart,
  theme,
  language,
  pinned = false,
  onTogglePin,
  onRemove,
}: ChartCardProps) {
  const [expanded, setExpanded] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const noticeTimer = useRef<number | null>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  const closeButtonRef = useRef<HTMLButtonElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  useDialogA11y(expanded, () => setExpanded(false), dialogRef, closeButtonRef, triggerRef);

  useEffect(
    () => () => {
      if (noticeTimer.current !== null) window.clearTimeout(noticeTimer.current);
    },
    [],
  );

  const announce = (message: string) => {
    setNotice(message);
    if (noticeTimer.current !== null) window.clearTimeout(noticeTimer.current);
    noticeTimer.current = window.setTimeout(() => setNotice(null), 3500);
  };

  const kindLabel =
    chart.kind in KIND_KEYS ? translate(language, KIND_KEYS[chart.kind]) : chart.kind;
  const isEcharts = chart.kind !== "kpi" && chart.kind !== "table";
  const partial = hasIncompleteData(chart);
  const truncated = isTruncatedAxis(chart);

  const handlePng = async () => {
    try {
      await exportChartPng(chart, { theme, language });
      announce(translate(language, "viz.exported", { format: "PNG" }));
    } catch {
      announce(translate(language, "viz.exportFailed"));
    }
  };
  const handleSvg = () => {
    try {
      exportChartSvg(chart, { theme, language });
      announce(translate(language, "viz.exported", { format: "SVG" }));
    } catch {
      announce(translate(language, "viz.exportFailed"));
    }
  };
  const handleCsv = () => {
    try {
      exportChartCsv(chart);
      announce(translate(language, "viz.exported", { format: "CSV" }));
    } catch {
      announce(translate(language, "viz.exportFailed"));
    }
  };

  const actions = (inModal: boolean) => (
    <div className="chart-actions" role="group" aria-label={translate(language, "viz.metadata")}>
      {onTogglePin && (
        <button
          type="button"
          className="btn btn-ghost btn-icon"
          aria-pressed={pinned}
          aria-label={translate(language, pinned ? "viz.unpin" : "viz.pin")}
          title={translate(language, pinned ? "viz.unpin" : "viz.pin")}
          onClick={() => onTogglePin(chart)}
        >
          <span aria-hidden="true">{pinned ? "★" : "☆"}</span>
        </button>
      )}
      {isEcharts && (
        <>
          <button
            type="button"
            className="btn btn-ghost btn-xs"
            title={translate(language, "viz.exportPngTitle")}
            onClick={() => void handlePng()}
          >
            {translate(language, "viz.exportPng")}
          </button>
          <button
            type="button"
            className="btn btn-ghost btn-xs"
            title={translate(language, "viz.exportSvgTitle")}
            onClick={handleSvg}
          >
            {translate(language, "viz.exportSvg")}
          </button>
        </>
      )}
      <button
        type="button"
        className="btn btn-ghost btn-xs"
        title={translate(language, "viz.exportCsvTitle")}
        onClick={handleCsv}
      >
        {translate(language, "viz.exportCsv")}
      </button>
      {inModal ? (
        <button
          type="button"
          className="btn btn-ghost btn-xs"
          onClick={() => setExpanded(false)}
          ref={closeButtonRef}
        >
          {translate(language, "a11y.closeDialog")}
        </button>
      ) : (
        <button
          type="button"
          className="btn btn-ghost btn-icon"
          aria-label={translate(language, "viz.fullscreen")}
          title={translate(language, "viz.fullscreen")}
          onClick={() => setExpanded(true)}
          ref={triggerRef}
        >
          <span aria-hidden="true">⤢</span>
        </button>
      )}
    </div>
  );

  const header = (
    <header className="chart-header">
      <div className="chart-heading">
        <div className="chart-kicker">
          <span className="kind-chip">{kindLabel}</span>
          <StatusBadge status={chart.status} language={language} small />
        </div>
        <h3 className="chart-title">{chart.title}</h3>
        {chart.subtitle && <p className="chart-subtitle">{chart.subtitle}</p>}
      </div>
      <div className="chart-tools">
        {actions(expanded)}
        {onRemove && (
          <button
            type="button"
            className="btn btn-ghost btn-icon"
            aria-label={translate(language, "viz.unpin")}
            title={translate(language, "viz.unpin")}
            onClick={onRemove}
          >
            <span aria-hidden="true">×</span>
          </button>
        )}
      </div>
    </header>
  );

  const flags = (partial || truncated) && (
    <div className="chart-flags">
      {truncated && (
        <span className="flag flag--warn">{translate(language, "viz.truncated")}</span>
      )}
      {partial && <span className="flag flag--warn">{translate(language, "viz.partial")}</span>}
    </div>
  );

  const meta = (
    <footer className="chart-meta">
      <span>
        <span className="meta-label">{translate(language, "viz.source")}</span> {chart.source}
      </span>
      {chart.period && (
        <span>
          <span className="meta-label">{translate(language, "viz.period")}</span> {chart.period}
        </span>
      )}
      {chart.unit && (
        <span>
          <span className="meta-label">{translate(language, "viz.unit")}</span> {chart.unit}
        </span>
      )}
    </footer>
  );

  const body = (
    <ChartErrorBoundary
      key={`${chart.kind}:${chart.title}`}
      fallback={translate(language, "viz.invalidSpec")}
    >
      <ChartBody chart={chart} theme={theme} language={language} />
    </ChartErrorBoundary>
  );

  return (
    <article
      className={`chart-card${expanded ? " chart-card--expanded" : ""}`}
      data-kind={chart.kind}
      aria-label={chart.title}
    >
      {!expanded && header}
      {!expanded && flags}
      {!expanded && <div className="chart-body">{body}</div>}
      {!expanded && meta}
      {notice && (
        <p className="chart-notice" role="status">
          {notice}
        </p>
      )}

      {expanded &&
        createPortal(
          <div
            className="modal-backdrop chart-fullscreen"
            onMouseDown={(event) => {
              if (event.target === event.currentTarget) setExpanded(false);
            }}
          >
            <div
              className="chart-modal"
              role="dialog"
              aria-modal="true"
              aria-label={chart.title}
              ref={dialogRef}
              tabIndex={-1}
            >
              {header}
              {flags}
              <div className="chart-modal-body">{body}</div>
              {meta}
              {notice && (
                <p className="chart-notice" role="status">
                  {notice}
                </p>
              )}
            </div>
          </div>,
          document.body,
        )}
    </article>
  );
}
