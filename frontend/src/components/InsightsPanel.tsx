import { useId } from "react";

import type { ChartSpec, Language, Theme } from "../api/types";
import { translate } from "../i18n/translations";
import type { PinnedChart, StoredMessage } from "../lib/conversations";
import { ChartCard } from "./ChartCard";
import { StatusBadge } from "./StatusBadge";

export type InsightsTab = "charts" | "analytics";

interface InsightsPanelProps {
  tab: InsightsTab;
  onTabChange: (tab: InsightsTab) => void;
  activeCharts: Array<{ key: string; chart: ChartSpec }>;
  pins: PinnedChart[];
  latestAssistant: StoredMessage | null;
  theme: Theme;
  language: Language;
  open: boolean;
  onClose: () => void;
  onTogglePin: (chart: ChartSpec) => void;
  isPinned: (chart: ChartSpec) => boolean;
}

export function InsightsPanel({
  tab,
  onTabChange,
  activeCharts,
  pins,
  latestAssistant,
  theme,
  language,
  open,
  onClose,
  onTogglePin,
  isPinned,
}: InsightsPanelProps) {
  const t = (key: Parameters<typeof translate>[1], params?: Record<string, string | number>) =>
    translate(language, key, params);
  const baseId = useId();
  const chartsTabId = `${baseId}-charts-tab`;
  const analyticsTabId = `${baseId}-analytics-tab`;
  const chartsPanelId = `${baseId}-charts-panel`;
  const analyticsPanelId = `${baseId}-analytics-panel`;

  const hasAnswer =
    latestAssistant &&
    ((latestAssistant.citations?.length ?? 0) > 0 ||
      (latestAssistant.toolCalls?.length ?? 0) > 0 ||
      (latestAssistant.warnings?.length ?? 0) > 0 ||
      (latestAssistant.charts?.length ?? 0) > 0 ||
      latestAssistant.content.trim().length > 0);

  return (
    <aside
      className={`insights${open ? " insights--open" : ""}`}
      aria-label={t("insights.panelLabel")}
    >
      <div className="insights-head">
        <div className="tabs" role="tablist" aria-label={t("insights.panelLabel")}>
          <button
            type="button"
            role="tab"
            id={chartsTabId}
            aria-selected={tab === "charts"}
            aria-controls={chartsPanelId}
            className={`tab${tab === "charts" ? " is-active" : ""}`}
            onClick={() => onTabChange("charts")}
          >
            {t("insights.chartsTab")}
            {activeCharts.length > 0 && <span className="tab-count">{activeCharts.length}</span>}
          </button>
          <button
            type="button"
            role="tab"
            id={analyticsTabId}
            aria-selected={tab === "analytics"}
            aria-controls={analyticsPanelId}
            className={`tab${tab === "analytics" ? " is-active" : ""}`}
            onClick={() => onTabChange("analytics")}
          >
            {t("insights.analyticsTab")}
          </button>
        </div>
        <button
          type="button"
          className="btn btn-ghost btn-icon insights-close"
          aria-label={t("a11y.closeDialog")}
          onClick={onClose}
        >
          <span aria-hidden="true">×</span>
        </button>
      </div>

      {tab === "charts" && (
        <div
          className="tab-panel"
          role="tabpanel"
          id={chartsPanelId}
          aria-labelledby={chartsTabId}
        >
          <section aria-label={t("viz.conversationSection")}>
            <h2 className="panel-heading">
              {t("viz.conversationSection")}
              {activeCharts.length > 0 && (
                <span className="panel-count">{t("viz.count", { count: activeCharts.length })}</span>
              )}
            </h2>
            {activeCharts.length === 0 ? (
              <p className="panel-empty">{t("viz.empty")}</p>
            ) : (
              <div className="chart-list">
                {activeCharts.map(({ key, chart }) => (
                  <ChartCard
                    key={key}
                    chart={chart}
                    theme={theme}
                    language={language}
                    pinned={isPinned(chart)}
                    onTogglePin={onTogglePin}
                  />
                ))}
              </div>
            )}
          </section>

          <section aria-label={t("viz.pinsTitle")}>
            <h2 className="panel-heading">{t("viz.pinsTitle")}</h2>
            {pins.length === 0 ? (
              <p className="panel-empty">{t("viz.pinsEmpty")}</p>
            ) : (
              <div className="chart-list">
                {pins.map((pin) => (
                  <ChartCard
                    key={pin.id}
                    chart={pin.chart}
                    theme={theme}
                    language={language}
                    pinned
                    onTogglePin={onTogglePin}
                  />
                ))}
              </div>
            )}
          </section>
        </div>
      )}

      {tab === "analytics" && (
        <div
          className="tab-panel"
          role="tabpanel"
          id={analyticsPanelId}
          aria-labelledby={analyticsTabId}
        >
          <h2 className="sr-only">{t("analytics.title")}</h2>
          {!hasAnswer ? (
            <p className="panel-empty">{t("analytics.empty")}</p>
          ) : (
            latestAssistant && (
              <div className="analytics">
                <p className="analytics-timestamp">
                  {t("analytics.lastAnswer")} ·{" "}
                  {new Date().toLocaleTimeString(language === "fr" ? "fr-FR" : "en-GB", {
                    hour: "2-digit",
                    minute: "2-digit",
                  })}
                </p>

                <section>
                  <h3 className="panel-heading">{t("analytics.citations")}</h3>
                  {(latestAssistant.citations?.length ?? 0) === 0 ? (
                    <p className="panel-empty">{t("analytics.noCitations")}</p>
                  ) : (
                    <ul className="chip-list">
                      {latestAssistant.citations?.map((citation, index) => (
                        <li key={`${citation.label}-${index}`}>
                          {citation.url ? (
                            <a
                              className="chip chip--link"
                              href={citation.url}
                              target="_blank"
                              rel="noopener noreferrer"
                            >
                              {citation.label}
                            </a>
                          ) : (
                            <span className="chip">{citation.label}</span>
                          )}
                        </li>
                      ))}
                    </ul>
                  )}
                </section>

                <section>
                  <h3 className="panel-heading">{t("analytics.toolCalls")}</h3>
                  {(latestAssistant.toolCalls?.length ?? 0) === 0 ? (
                    <p className="panel-empty">{t("analytics.noTools")}</p>
                  ) : (
                    <ul className="chip-list">
                      {latestAssistant.toolCalls?.map((call, index) => (
                        <li key={`${call.name}-${index}`}>
                          <code className="chip chip--code">{call.name}</code>
                        </li>
                      ))}
                    </ul>
                  )}
                </section>

                {(latestAssistant.warnings?.length ?? 0) > 0 && (
                  <section>
                    <h3 className="panel-heading">{t("analytics.warnings")}</h3>
                    <ul className="warning-list">
                      {latestAssistant.warnings?.map((warning, index) => (
                        <li key={index}>{warning}</li>
                      ))}
                    </ul>
                  </section>
                )}

                {(latestAssistant.charts?.length ?? 0) > 0 && (
                  <section>
                    <h3 className="panel-heading">{t("analytics.chartStatus")}</h3>
                    <ul className="status-list">
                      {latestAssistant.charts?.map((chart, index) => (
                        <li key={`${chart.title}-${index}`}>
                          <span className="status-list-title">{chart.title}</span>
                          <StatusBadge status={chart.status} language={language} small />
                        </li>
                      ))}
                    </ul>
                  </section>
                )}
              </div>
            )
          )}
        </div>
      )}
    </aside>
  );
}
