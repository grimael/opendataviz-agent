import { useEffect, useRef, useState } from "react";

import type { ChatError } from "../api/client";
import type { Language } from "../api/types";
import { suggestions, translate, type TranslationKey } from "../i18n/translations";
import type { Conversation, StoredMessage } from "../lib/conversations";
import { describeError } from "../lib/errors";
import { prefersReducedMotion } from "../lib/storage";
import { RichText } from "./RichText";

type Translate = (key: TranslationKey, params?: Record<string, string | number>) => string;

interface ErrorNoticeProps {
  error: ChatError;
  language: Language;
  onRetry: () => void;
  retryDisabled: boolean;
}

function ErrorNotice({ error, language, onRetry, retryDisabled }: ErrorNoticeProps) {
  const t: Translate = (key, params) => translate(language, key, params);
  const copy = describeError(error, t);
  const initial = copy.rateLimited ? (copy.retryAfter ?? 0) : 0;
  const [remaining, setRemaining] = useState(initial);

  useEffect(() => {
    if (!copy.rateLimited) {
      setRemaining(0);
      return;
    }
    const start = copy.retryAfter ?? 0;
    setRemaining(start);
    if (start <= 0) return;
    const timer = window.setInterval(() => {
      setRemaining((previous) => (previous <= 1 ? 0 : previous - 1));
    }, 1000);
    return () => window.clearInterval(timer);
    // Re-arm only when a new error identity arrives.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [error.code, error.status, error.requestId, copy.rateLimited, copy.retryAfter]);

  const body = copy.rateLimited
    ? remaining > 0
      ? t("chat.rateLimitedBody", { seconds: remaining })
      : t("chat.rateLimitReady")
    : copy.body;
  const reference =
    copy.rateLimited && copy.requestId ? ` ${t("err.requestId", { id: copy.requestId })}` : "";

  return (
    <div
      className={`notice ${copy.rateLimited ? "notice--warn" : "notice--error"}`}
      role="alert"
      data-error-code={error.code}
    >
      <p className="notice-title">{copy.title}</p>
      <p className="notice-body">
        {body}
        {reference}
      </p>
      <button
        type="button"
        className="btn btn-secondary btn-sm"
        onClick={onRetry}
        disabled={retryDisabled || remaining > 0}
      >
        {t("chat.retry")}
      </button>
    </div>
  );
}

interface MessageItemProps {
  message: StoredMessage;
  language: Language;
  streaming: boolean;
  onRetry: () => void;
  onOpenCharts: () => void;
}

function MessageItem({ message, language, streaming, onRetry, onOpenCharts }: MessageItemProps) {
  const t: Translate = (key, params) => translate(language, key, params);

  if (message.role === "user") {
    return (
      <article className="msg msg--user">
        <div className="msg-role">{t("chat.you")}</div>
        <div className="bubble bubble--user">{message.content}</div>
      </article>
    );
  }

  const pending = Boolean(message.pending);
  const tools = message.toolCalls ?? [];
  const charts = message.charts ?? [];
  const citations = message.citations ?? [];
  const warnings = message.warnings ?? [];

  return (
    <article className="msg msg--assistant">
      <div className="msg-role">{t("chat.assistant")}</div>
      <div className="bubble bubble--assistant" aria-busy={pending || undefined}>
        {pending && !message.content && (
          <p className="thinking" role="status">
            <span className="spinner" aria-hidden="true" />
            {t("chat.thinking")}
          </p>
        )}
        {message.content && <RichText text={message.content} />}
        {pending && message.content && <span className="stream-caret" aria-hidden="true" />}

        {tools.length > 0 &&
          (pending ? (
            <ul className="tool-chips" aria-label={t("chat.toolsUsed")}>
              {tools.map((tool, index) => (
                <li key={`${tool.name}-${index}`} className="chip chip--tool">
                  {t("chat.toolRunning", { name: tool.name })}
                </li>
              ))}
            </ul>
          ) : (
            <details className="tool-details">
              <summary>
                {t("chat.toolsUsed")} ({tools.length})
              </summary>
              <ul className="tool-chips">
                {tools.map((tool, index) => (
                  <li key={`${tool.name}-${index}`} className="chip chip--tool">
                    <code>{tool.name}</code>
                  </li>
                ))}
              </ul>
            </details>
          ))}

        {charts.length > 0 && (
          <button type="button" className="btn btn-secondary btn-sm chart-jump" onClick={onOpenCharts}>
            <span aria-hidden="true">▦</span> {t("chat.viewCharts", { count: charts.length })}
          </button>
        )}

        {citations.length > 0 && (
          <div className="citations">
            <span className="citations-label">{t("chat.sources")}</span>
            <ul className="chip-list">
              {citations.map((citation, index) => (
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
          </div>
        )}

        {warnings.length > 0 && (
          <div className="msg-warnings">
            <strong>{t("chat.warnings")}</strong>
            <ul>
              {warnings.map((warning, index) => (
                <li key={index}>{warning}</li>
              ))}
            </ul>
          </div>
        )}

        {message.aborted && !message.error && (
          <p className="msg-aborted" role="status">
            {t("chat.aborted")}
          </p>
        )}

        {message.error && (
          <ErrorNotice
            error={message.error}
            language={language}
            onRetry={onRetry}
            retryDisabled={streaming}
          />
        )}
      </div>
    </article>
  );
}

interface ChatPanelProps {
  conversation: Conversation | null;
  language: Language;
  streaming: boolean;
  onSend: (text: string) => void;
  onStop: () => void;
  onRetry: () => void;
  onOpenCharts: () => void;
}

export function ChatPanel({
  conversation,
  language,
  streaming,
  onSend,
  onStop,
  onRetry,
  onOpenCharts,
}: ChatPanelProps) {
  const t: Translate = (key, params) => translate(language, key, params);
  const [text, setText] = useState("");
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const messages = conversation?.messages ?? [];
  const lastMessage = messages[messages.length - 1];

  useEffect(() => {
    endRef.current?.scrollIntoView?.({
      behavior: prefersReducedMotion() ? "auto" : "smooth",
      block: "end",
    });
  }, [messages.length, lastMessage?.content?.length, lastMessage?.toolCalls?.length, streaming]);

  useEffect(() => {
    const element = textareaRef.current;
    if (!element) return;
    element.style.height = "auto";
    const next = Math.min(element.scrollHeight || 0, 180);
    element.style.height = next > 0 ? `${next}px` : "";
  }, [text]);

  const submit = () => {
    const value = text.trim();
    if (!value || streaming) return;
    setText("");
    onSend(value);
  };

  return (
    <div className="chat-area">
      <div className="messages" role="log" aria-label={t("chat.region")}>
        {messages.length === 0 ? (
          <div className="empty-state">
            <div className="empty-mark" aria-hidden="true">
              <svg viewBox="0 0 48 48" width="48" height="48" focusable="false">
                <rect width="48" height="48" rx="14" fill="var(--accent-soft)" />
                <path
                  d="M11 33V25M19 33V18M27 33V22M35 33V13"
                  stroke="var(--accent)"
                  strokeWidth="4"
                  strokeLinecap="round"
                />
              </svg>
            </div>
            <h2 className="empty-title">{t("chat.emptyTitle")}</h2>
            <p className="empty-body">{t("chat.emptyBody")}</p>
            <ul className="suggestions" aria-label={t("chat.emptyTitle")}>
              {suggestions(language).map((suggestion) => (
                <li key={suggestion}>
                  <button
                    type="button"
                    className="suggestion"
                    onClick={() => onSend(suggestion)}
                    disabled={streaming}
                  >
                    {suggestion}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ) : (
          messages.map((message) => (
            <MessageItem
              key={message.id}
              message={message}
              language={language}
              streaming={streaming}
              onRetry={onRetry}
              onOpenCharts={onOpenCharts}
            />
          ))
        )}
        <div ref={endRef} />
      </div>

      <form
        className="composer"
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
      >
        <div className="composer-box">
          <label className="sr-only" htmlFor="chat-input">
            {t("chat.inputLabel")}
          </label>
          <textarea
            id="chat-input"
            ref={textareaRef}
            className="composer-input"
            rows={1}
            value={text}
            maxLength={2000}
            placeholder={t("chat.placeholder")}
            onChange={(event) => setText(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault();
                submit();
              }
            }}
            aria-describedby="composer-hint"
          />
          {streaming ? (
            <button type="button" className="btn btn-danger btn-send" onClick={onStop}>
              <span aria-hidden="true">■</span> {t("chat.stop")}
            </button>
          ) : (
            <button type="submit" className="btn btn-primary btn-send" disabled={!text.trim()}>
              <span aria-hidden="true">➤</span> {t("chat.send")}
            </button>
          )}
        </div>
        <p id="composer-hint" className="composer-hint">
          {t("chat.disclaimer")}
          {text.length > 1800 ? ` · ${text.length}/2000` : ""}
        </p>
      </form>
    </div>
  );
}
