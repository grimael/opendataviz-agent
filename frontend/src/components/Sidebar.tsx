import type { Language } from "../api/types";
import { translate } from "../i18n/translations";
import type { Conversation } from "../lib/conversations";
import { formatTimestamp } from "../lib/format";

export interface HealthState {
  online: boolean;
  configured?: boolean;
  facts?: number;
}

interface SidebarProps {
  conversations: Conversation[];
  activeId: string | null;
  open: boolean;
  onClose: () => void;
  onSelect: (id: string) => void;
  onNew: () => void;
  onDelete: (id: string) => void;
  onOpenPinned: () => void;
  onOpenSettings: () => void;
  language: Language;
  health: HealthState | null;
}

export function Sidebar({
  conversations,
  activeId,
  open,
  onClose,
  onSelect,
  onNew,
  onDelete,
  onOpenPinned,
  onOpenSettings,
  language,
  health,
}: SidebarProps) {
  const t = (key: Parameters<typeof translate>[1], params?: Record<string, string | number>) =>
    translate(language, key, params);

  return (
    <aside
      className={`sidebar${open ? " sidebar--open" : ""}`}
      aria-label={t("a11y.sidebar")}
    >
      <div className="brand">
        <span className="brand-mark" aria-hidden="true">
          <svg viewBox="0 0 32 32" width="28" height="28" focusable="false">
            <rect width="32" height="32" rx="8" fill="currentColor" />
            <path
              d="M7 22V16M13 22V11M19 22V14M25 22V8"
              stroke="var(--brand-mark-fg)"
              strokeWidth="3"
              strokeLinecap="round"
            />
          </svg>
        </span>
        <div className="brand-text">
          <span className="brand-name">{t("app.name")}</span>
          <span className="brand-tagline">{t("app.tagline")}</span>
        </div>
        <button
          type="button"
          className="btn btn-ghost btn-icon sidebar-close"
          aria-label={t("nav.closeMenu")}
          onClick={onClose}
        >
          <span aria-hidden="true">×</span>
        </button>
      </div>

      <button type="button" className="btn btn-primary new-conversation" onClick={onNew}>
        <span aria-hidden="true">＋</span> {t("nav.new")}
      </button>

      <nav className="conversation-nav" aria-label={t("nav.conversations")}>
        <h2 className="sidebar-heading">{t("nav.conversations")}</h2>
        {conversations.length === 0 ? (
          <p className="sidebar-empty">{t("viz.empty")}</p>
        ) : (
          <ul className="conversation-list">
            {conversations.map((conversation) => {
              const active = conversation.id === activeId;
              return (
                <li key={conversation.id} className={`conversation-item${active ? " is-active" : ""}`}>
                  <button
                    type="button"
                    className="conversation-select"
                    onClick={() => onSelect(conversation.id)}
                    aria-current={active ? "true" : undefined}
                  >
                    <span className="conversation-title">{conversation.title}</span>
                    <span className="conversation-time">
                      {formatTimestamp(conversation.updatedAt, language)}
                    </span>
                  </button>
                  <button
                    type="button"
                    className="btn btn-ghost btn-icon conversation-delete"
                    aria-label={`${t("nav.deleteConversation")} : ${conversation.title}`}
                    title={t("nav.deleteConversation")}
                    onClick={() => onDelete(conversation.id)}
                  >
                    <span aria-hidden="true">×</span>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </nav>

      <div className="sidebar-footer">
        <button type="button" className="btn btn-ghost sidebar-link" onClick={onOpenPinned}>
          <span aria-hidden="true">★</span> {t("nav.pinned")}
        </button>
        <button type="button" className="btn btn-ghost sidebar-link" onClick={onOpenSettings}>
          <span aria-hidden="true">⚙</span> {t("nav.settings")}
        </button>
        <div className="health" role="status" aria-live="polite">
          <span
            className={`health-dot${health?.online ? " health-dot--on" : " health-dot--off"}`}
            aria-hidden="true"
          />
          <span>
            {health === null
              ? t("a11y.loading")
              : health.online
                ? t("health.online")
                : t("health.offline")}
            {health?.online && health.configured === false ? ` · ${t("health.notConfigured")}` : ""}
          </span>
        </div>
      </div>
    </aside>
  );
}
