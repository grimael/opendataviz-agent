import type { Language } from "../api/types";

export const DASH = "—";

/** Locale-aware number formatting mirroring visualization/format.py. */
export function formatNumber(
  value: number | null | undefined,
  language: Language = "fr",
  decimals = 2,
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return DASH;
  const grouping = language === "fr" ? "\u202f" : ",";
  const decimal = language === "fr" ? "," : ".";
  if (Number.isInteger(value)) {
    const sign = value < 0 ? "-" : "";
    return sign + String(Math.abs(value)).replace(/\B(?=(\d{3})+(?!\d))/g, grouping);
  }
  const rounded = Number(value.toFixed(Math.max(0, decimals)));
  const [integer, fraction] = Math.abs(rounded).toFixed(Math.max(0, decimals)).split(".");
  const trimmed = (fraction ?? "").replace(/0+$/, "");
  const grouped = integer.replace(/\B(?=(\d{3})+(?!\d))/g, grouping);
  const sign = rounded < 0 ? "-" : "";
  return trimmed ? `${sign}${grouped}${decimal}${trimmed}` : `${sign}${grouped}`;
}

export function formatValue(
  value: number | null | undefined,
  unit: string | undefined | null,
  language: Language = "fr",
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return DASH;
  const text = formatNumber(value, language);
  const clean = (unit ?? "").trim();
  if (!clean) return text;
  if (clean === "%") return `${text} %`;
  return `${text} ${clean}`;
}

/** Compact axis/tick formatting: 1,2 Md / 3,4 M / 5,6 k (FR) or 1.2B / 3.4M (EN). */
export function formatCompact(
  value: number | null | undefined,
  language: Language = "fr",
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return DASH;
  const abs = Math.abs(value);
  const units: Array<[number, string, string]> = [
    [1e12, "000", "T"],
    [1e9, " Md", "B"],
    [1e6, " M", "M"],
    [1e3, " k", "k"],
  ];
  for (const [threshold, frSuffix, enSuffix] of units) {
    if (abs >= threshold) {
      const scaled = value / threshold;
      const digits = Math.abs(scaled) >= 100 ? 0 : Math.abs(scaled) >= 10 ? 1 : 2;
      const text = formatNumber(Number(scaled.toFixed(digits)), language);
      return `${text}${language === "fr" ? frSuffix : enSuffix}`;
    }
  }
  return formatNumber(Number(value.toFixed(abs < 1 ? 2 : abs < 10 ? 1 : 0)), language);
}

export function formatPercentDelta(
  value: number | null | undefined,
  language: Language = "fr",
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return DASH;
  const sign = value > 0 ? "+" : "";
  return `${sign}${formatNumber(value, language, 1)} %`;
}

export function formatYear(year: number | null | undefined): string {
  return year === null || year === undefined ? DASH : String(year);
}

export function formatTimestamp(timestamp: number, language: Language): string {
  try {
    return new Intl.DateTimeFormat(language === "fr" ? "fr-FR" : "en-GB", {
      day: "2-digit",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
    }).format(new Date(timestamp));
  } catch {
    return new Date(timestamp).toISOString().slice(0, 16).replace("T", " ");
  }
}
