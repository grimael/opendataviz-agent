/**
 * Types of the OpenDataViz Agent API contracts (mirror of visualization/spec.py
 * and api/routes/agent.py). The frontend only consumes validated chart specs:
 * no model-provided code is ever evaluated.
 */

export type Language = "fr" | "en";
export type Theme = "light" | "dark";

export type ChartKind =
  | "line"
  | "area"
  | "bar"
  | "stacked_bar"
  | "scatter"
  | "bubble"
  | "heatmap"
  | "treemap"
  | "radar"
  | "choropleth"
  | "pie"
  | "histogram"
  | "box"
  | "kpi"
  | "table";

export type ChartStatus =
  | "observed"
  | "imputed"
  | "mixed"
  | "projected_reliable"
  | "unknown";

export interface ChartSeries {
  label: string;
  data: Array<number | null>;
  color?: string;
}

export interface ChartPoint {
  x: number;
  y: number;
  label: string;
  size?: number | null;
  color?: string;
}

export interface HeatmapCell {
  x: string;
  y: string;
  value?: number | null;
  label?: string;
}

export interface TreemapNode {
  label: string;
  value: number;
  color?: string;
}

export interface ChoroplethRegion {
  iso3: string;
  label?: string;
  value?: number | null;
}

export interface BoxItem {
  label: string;
  min: number;
  q1: number;
  median: number;
  q3: number;
  max: number;
  outliers?: number[];
}

export interface KpiItem {
  label: string;
  value: number;
  unit?: string;
  delta_pct?: number | null;
  year?: number | null;
  status?: ChartStatus | null;
}

export interface TableColumn {
  key: string;
  label: string;
  unit?: string;
  align?: "left" | "right" | "center";
}

export type TableCell = string | number | boolean | null;

export interface ChartSpec {
  schema_version?: "1";
  kind: ChartKind;
  title: string;
  subtitle?: string;
  unit?: string;
  source: string;
  status?: ChartStatus;
  locale?: Language;
  period?: string;
  labels?: string[];
  series?: ChartSeries[];
  points?: ChartPoint[];
  cells?: HeatmapCell[];
  nodes?: TreemapNode[];
  boxes?: BoxItem[];
  regions?: ChoroplethRegion[];
  kpis?: KpiItem[];
  columns?: TableColumn[];
  rows?: Array<Record<string, TableCell>>;
  x_label?: string;
  y_label?: string;
  x_unit?: string;
  y_unit?: string;
  size_label?: string;
  size_unit?: string;
  orientation?: "vertical" | "horizontal";
  y_min?: number;
  y_max?: number;
  truncate_axes?: boolean;
  indicator?: string;
  countries?: string[];
  year?: number;
  [key: string]: unknown;
}

export interface Citation {
  label: string;
  kind?: string;
  url?: string;
}

export interface ToolCallLog {
  name: string;
  args: Record<string, unknown>;
}

export interface ChatRequest {
  message: string;
  history?: Array<{ role: "user" | "assistant"; content: string }>;
  conversation_id?: string;
  /** Opaque per-browser-session token isolating server-side memory. */
  session_token?: string;
  /** Opt-in progressive SSE: safe sentences stream while the model writes. */
  progressive?: boolean;
}

export interface ChatResponse {
  reply: string;
  tool_calls: ToolCallLog[];
  citations: Citation[];
  charts: ChartSpec[];
  conversation_id?: string;
  warnings?: string[];
}

export type StreamEvent =
  | { type: "delta"; text: string }
  | { type: "replace"; text: string }
  | { type: "tool"; name: string }
  | { type: "chart"; chart: ChartSpec }
  | { type: "heartbeat" }
  | ({ type: "done" } & ChatResponse)
  | {
      type: "error";
      code?: string;
      message?: string;
      request_id?: string;
    };
