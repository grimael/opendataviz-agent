import type { ChartSpec, Language } from "../api/types";
import { formatNumber, formatPercentDelta, formatValue } from "../lib/format";
import { StatusBadge } from "./StatusBadge";

interface KpiCardsProps {
  spec: ChartSpec;
  language: Language;
}

export function KpiCards({ spec, language }: KpiCardsProps) {
  const locale = spec.locale ?? language;
  const items = spec.kpis ?? [];
  return (
    <div className="kpi-grid">
      {items.map((item, index) => {
        const hasDelta = typeof item.delta_pct === "number" && Number.isFinite(item.delta_pct);
        const direction = hasDelta ? (item.delta_pct! > 0 ? "up" : item.delta_pct! < 0 ? "down" : "flat") : "flat";
        return (
          <article className="kpi-card" key={`${item.label}-${index}`}>
            <h4 className="kpi-label">{item.label}</h4>
            <p className="kpi-value">{formatValue(item.value, item.unit, locale)}</p>
            <div className="kpi-meta">
              {item.year !== null && item.year !== undefined && (
                <span className="kpi-year">{item.year}</span>
              )}
              {hasDelta && (
                <span className={`kpi-delta kpi-delta--${direction}`}>
                  <span aria-hidden="true">
                    {direction === "up" ? "▲" : direction === "down" ? "▼" : "■"}
                  </span>{" "}
                  {formatPercentDelta(item.delta_pct, locale)}
                </span>
              )}
            </div>
            {item.status && <StatusBadge status={item.status} language={language} small />}
          </article>
        );
      })}
    </div>
  );
}

export { formatNumber };
