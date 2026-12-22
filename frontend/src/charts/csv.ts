import type { ChartSpec, TableCell } from "../api/types";

type Cell = string | number | null;

/** Tabular view of any validated chart spec (mirrors visualization/export.py). */
export function chartToTable(spec: ChartSpec): { headers: string[]; rows: Cell[][] } {
  const kind = spec.kind;
  if (
    kind === "line" ||
    kind === "area" ||
    kind === "bar" ||
    kind === "stacked_bar" ||
    kind === "radar" ||
    kind === "pie" ||
    kind === "histogram"
  ) {
    const labels = spec.labels ?? [];
    const series = spec.series ?? [];
    return {
      headers: ["label", ...series.map((item) => item.label)],
      rows: labels.map((label, index) => [
        label,
        ...series.map((item) => item.data[index] ?? null),
      ]),
    };
  }
  if (kind === "scatter" || kind === "bubble") {
    const points = spec.points ?? [];
    return {
      headers: kind === "bubble" ? ["label", "x", "y", "size"] : ["label", "x", "y"],
      rows: points.map((point) => [
        point.label,
        point.x,
        point.y,
        ...(kind === "bubble" ? [point.size ?? null] : []),
      ]),
    };
  }
  if (kind === "heatmap") {
    return {
      headers: ["x", "y", "value"],
      rows: (spec.cells ?? []).map((cell) => [cell.x, cell.y, cell.value ?? null]),
    };
  }
  if (kind === "treemap") {
    return {
      headers: ["label", "value"],
      rows: (spec.nodes ?? []).map((node) => [node.label, node.value]),
    };
  }
  if (kind === "box") {
    return {
      headers: ["label", "min", "q1", "median", "q3", "max", "outliers"],
      rows: (spec.boxes ?? []).map((item) => [
        item.label,
        item.min,
        item.q1,
        item.median,
        item.q3,
        item.max,
        (item.outliers ?? []).length ? (item.outliers ?? []).join(" ") : null,
      ]),
    };
  }
  if (kind === "choropleth") {
    return {
      headers: ["iso3", "label", "value"],
      rows: (spec.regions ?? []).map((region) => [
        region.iso3,
        region.label ?? region.iso3,
        region.value ?? null,
      ]),
    };
  }
  if (kind === "kpi") {
    return {
      headers: ["label", "value", "unit", "delta_pct", "year", "status"],
      rows: (spec.kpis ?? []).map((item) => [
        item.label,
        item.value,
        item.unit ?? null,
        item.delta_pct ?? null,
        item.year ?? null,
        item.status ?? null,
      ]),
    };
  }
  if (kind === "table") {
    const columns = spec.columns ?? [];
    return {
      headers: columns.map((column) => column.label),
      rows: (spec.rows ?? []).map((row) =>
        columns.map((column) => normalizeCell(row[column.key])),
      ),
    };
  }
  return { headers: [], rows: [] };
}

function normalizeCell(value: TableCell | undefined): Cell {
  if (value === undefined || value === null) return null;
  if (typeof value === "boolean") return String(value);
  return value;
}

function csvSafe(cell: Cell): string {
  if (cell === null) return "";
  if (typeof cell === "number") {
    return Number.isFinite(cell) ? String(cell) : "";
  }
  let text = cell;
  if (/^[=+\-@\t\r]/.test(text)) text = `'${text}`;
  return text;
}

function escapeCsv(text: string): string {
  if (/[",\n\r]/.test(text)) return `"${text.replaceAll('"', '""')}"`;
  return text;
}

/** RFC 4180 CSV with spreadsheet-formula neutralisation on text cells. */
export function chartToCsv(spec: ChartSpec): string {
  const { headers, rows } = chartToTable(spec);
  const lines = [headers.map((header) => escapeCsv(escapeHeader(header)))];
  for (const row of rows) {
    lines.push(row.map((cell) => escapeCsv(csvSafe(cell))));
  }
  return lines.map((line) => line.join(",")).join("\n") + "\n";
}

function escapeHeader(header: string): string {
  return /^[=+\-@\t\r]/.test(header) ? `'${header}` : header;
}

export function chartToRows(spec: ChartSpec): Array<Record<string, Cell>> {
  const { headers, rows } = chartToTable(spec);
  return rows.map((row) => Object.fromEntries(headers.map((header, index) => [header, row[index] ?? null])));
}
