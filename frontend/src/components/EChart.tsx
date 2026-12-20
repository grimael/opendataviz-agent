import { useEffect, useRef } from "react";

import type { ChartSpec, Language, Theme } from "../api/types";
import { buildChartOption } from "../charts/options";
import { echarts, ensureMap } from "../charts/runtime";
import { translate } from "../i18n/translations";
import { prefersReducedMotion } from "../lib/storage";

type ChartInstance = ReturnType<typeof echarts.init>;

interface EChartProps {
  spec: ChartSpec;
  theme: Theme;
  language: Language;
}

function isZoomable(spec: ChartSpec): boolean {
  const kind = spec.kind;
  if (!(kind === "line" || kind === "area" || kind === "bar" || kind === "stacked_bar")) {
    return false;
  }
  if (spec.orientation === "horizontal") return false;
  return (spec.labels?.length ?? 0) > 12;
}

/** ECharts canvas bound to a validated spec. Options are built by our code only. */
export function EChart({ spec, theme, language }: EChartProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<ChartInstance | null>(null);
  const zoomable = isZoomable(spec);

  useEffect(() => {
    const element = containerRef.current;
    if (!element) return;
    ensureMap();
    const chart = echarts.init(element, undefined, { renderer: "canvas" });
    chartRef.current = chart;
    let observer: ResizeObserver | undefined;
    if (typeof ResizeObserver !== "undefined") {
      observer = new ResizeObserver(() => {
        try {
          chart.resize();
        } catch {
          // ignore resize when detached
        }
      });
      observer.observe(element);
    }
    const onWindowResize = () => {
      try {
        chart.resize();
      } catch {
        // ignore
      }
    };
    window.addEventListener("resize", onWindowResize);
    return () => {
      window.removeEventListener("resize", onWindowResize);
      observer?.disconnect();
      chart.dispose();
      chartRef.current = null;
    };
  }, []);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    try {
      const option = buildChartOption(spec, {
        theme,
        language,
        animation: !prefersReducedMotion(),
      });
      if (option) chart.setOption(option as never, { notMerge: true } as never);
      else chart.clear();
    } catch {
      chart.clear();
    }
  }, [spec, theme, language]);

  return (
    <div className="echart-wrap">
      <div
        className="echart"
        ref={containerRef}
        role="img"
        aria-label={`${spec.title} — ${translate(language, `kind.${spec.kind}` as never)}`}
      />
      {zoomable && (
        <button
          type="button"
          className="btn btn-ghost btn-xs echart-reset"
          onClick={() => {
            try {
              chartRef.current?.dispatchAction({ type: "dataZoom", start: 0, end: 100 });
            } catch {
              // ignore
            }
          }}
        >
          {translate(language, "viz.resetZoom")}
        </button>
      )}
    </div>
  );
}
