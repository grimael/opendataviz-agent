import { useEffect, useRef, useState } from "react";

import { apiBaseUrl } from "../api/client";
import type { Language } from "../api/types";
import { translate } from "../i18n/translations";
import type { Settings } from "../lib/storage";
import { useDialogA11y } from "../lib/useDialogA11y";

interface SettingsDialogProps {
  open: boolean;
  settings: Settings;
  onChange: (settings: Settings) => void;
  onClose: () => void;
  onClearLocal: () => void;
  language: Language;
}

export function SettingsDialog({
  open,
  settings,
  onChange,
  onClose,
  onClearLocal,
  language,
}: SettingsDialogProps) {
  const t = (key: Parameters<typeof translate>[1], params?: Record<string, string | number>) =>
    translate(language, key, params);
  const dialogRef = useRef<HTMLDivElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const [cleared, setCleared] = useState(false);
  useDialogA11y(open, onClose, dialogRef, closeRef);

  useEffect(() => {
    if (!open) setCleared(false);
  }, [open]);

  if (!open) return null;
  const endpoint = apiBaseUrl() || t("settings.endpointSameOrigin");

  return (
    <div
      className="modal-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        className="dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="settings-title"
        ref={dialogRef}
        tabIndex={-1}
      >
        <header className="dialog-head">
          <h2 id="settings-title">{t("settings.title")}</h2>
          <button
            type="button"
            className="btn btn-ghost btn-icon"
            aria-label={t("settings.close")}
            onClick={onClose}
            ref={closeRef}
          >
            <span aria-hidden="true">×</span>
          </button>
        </header>

        <div className="dialog-body">
          <fieldset className="field-group">
            <legend>{t("settings.language")}</legend>
            <div className="segmented">
              {(["fr", "en"] as const).map((code) => (
                <label key={code} className={`segment${settings.language === code ? " is-active" : ""}`}>
                  <input
                    type="radio"
                    name="language"
                    value={code}
                    checked={settings.language === code}
                    onChange={() => onChange({ ...settings, language: code })}
                  />
                  <span>{t(code === "fr" ? "settings.french" : "settings.english")}</span>
                </label>
              ))}
            </div>
            <p className="field-hint">{t("settings.languageHint")}</p>
          </fieldset>

          <fieldset className="field-group">
            <legend>{t("settings.theme")}</legend>
            <div className="segmented">
              {(["light", "dark"] as const).map((value) => (
                <label key={value} className={`segment${settings.theme === value ? " is-active" : ""}`}>
                  <input
                    type="radio"
                    name="theme"
                    value={value}
                    checked={settings.theme === value}
                    onChange={() => onChange({ ...settings, theme: value })}
                  />
                  <span>{t(value === "light" ? "settings.light" : "settings.dark")}</span>
                </label>
              ))}
            </div>
          </fieldset>

          <div className="field-group">
            <span className="field-label">{t("settings.endpoint")}</span>
            <code className="endpoint">{endpoint}</code>
          </div>

          <p className="field-hint">{t("settings.privacy")}</p>

          <div className="dialog-danger">
            <button
              type="button"
              className="btn btn-danger"
              onClick={() => {
                if (window.confirm(t("settings.clearConfirm"))) {
                  onClearLocal();
                  setCleared(true);
                }
              }}
            >
              {t("settings.clear")}
            </button>
            {cleared && (
              <p className="field-hint" role="status">
                {t("settings.cleared")}
              </p>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
