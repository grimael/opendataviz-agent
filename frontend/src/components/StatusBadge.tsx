import type { ChartStatus, Language } from "../api/types";
import { translate, type TranslationKey } from "../i18n/translations";

const STATUS_KEYS: Record<ChartStatus, TranslationKey> = {
  observed: "status.observed",
  imputed: "status.imputed",
  mixed: "status.mixed",
  projected_reliable: "status.projected_reliable",
  unknown: "status.unknown",
};

export function statusKey(status: ChartStatus): TranslationKey {
  return STATUS_KEYS[status] ?? "status.unknown";
}

interface StatusBadgeProps {
  status: ChartStatus | null | undefined;
  language: Language;
  small?: boolean;
}

export function StatusBadge({ status, language, small }: StatusBadgeProps) {
  if (!status) return null;
  const label = translate(language, STATUS_KEYS[status] ?? "status.unknown");
  return (
    <span
      className={`status-badge status-badge--${status}${small ? " status-badge--sm" : ""}`}
    >
      <span className="status-dot" aria-hidden="true" />
      {label}
    </span>
  );
}
