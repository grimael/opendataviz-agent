import type { ChartSpec, Language } from "../api/types";
import { DASH, formatNumber } from "../lib/format";

interface DataTableProps {
  spec: ChartSpec;
  language: Language;
}

export function DataTable({ spec, language }: DataTableProps) {
  const locale = spec.locale ?? language;
  const columns = spec.columns ?? [];
  const rows = spec.rows ?? [];

  const isNumericColumn = (key: string): boolean => {
    const first = rows.find((row) => typeof row[key] === "number");
    return Boolean(first);
  };

  return (
    <div className="table-scroll" tabIndex={0} role="region" aria-label={spec.title}>
      <table className="data-table">
        <caption className="sr-only">{spec.title}</caption>
        <thead>
          <tr>
            {columns.map((column) => {
              const numeric = column.align === "right" || (column.align === undefined && isNumericColumn(column.key));
              return (
                <th
                  key={column.key}
                  scope="col"
                  className={numeric ? "align-right" : column.align === "center" ? "align-center" : undefined}
                >
                  {column.label}
                  {column.unit && <span className="table-unit"> ({column.unit})</span>}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, rowIndex) => (
            <tr key={rowIndex}>
              {columns.map((column) => {
                const value = row[column.key];
                const numeric = column.align === "right" || (column.align === undefined && isNumericColumn(column.key));
                let display: string;
                if (value === null || value === undefined) display = DASH;
                else if (typeof value === "number") display = formatNumber(value, locale);
                else if (typeof value === "boolean") display = value ? "✓" : "—";
                else display = String(value);
                return (
                  <td
                    key={column.key}
                    className={numeric ? "align-right" : column.align === "center" ? "align-center" : undefined}
                  >
                    {display}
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
