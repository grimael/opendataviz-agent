import type { ChatError } from "../api/client";

export interface ErrorCopy {
  title: string;
  body: string;
  rateLimited: boolean;
  retryAfter?: number;
  requestId?: string;
}

type Translate = (key: any, params?: Record<string, string | number>) => string;

/**
 * Map a normalized API error to localized, user-safe copy. Never displays raw
 * provider payloads: only stable codes and the request reference.
 */
export function describeError(error: ChatError, t: Translate): ErrorCopy {
  const status = error.status || 0;
  const code = error.code || "unknown";
  const reference = error.requestId ? t("err.requestId", { id: error.requestId }) : undefined;

  if (code === "aborted") {
    return { title: t("chat.aborted"), body: t("err.aborted"), rateLimited: false };
  }
  if (status === 429 || code === "rate_limited" || code === "llm_rate_limited") {
    let seconds = 60;
    if (typeof error.retryAfter === "number" && Number.isFinite(error.retryAfter)) {
      seconds = Math.max(1, Math.ceil(error.retryAfter));
    } else if (typeof error.message === "string") {
      const match = /(\d+)/.exec(error.message);
      if (match) seconds = Math.max(1, Number(match[1]));
    }
    return {
      title: t("chat.rateLimitedTitle"),
      body: t("chat.rateLimitedBody", { seconds }),
      rateLimited: true,
      retryAfter: seconds,
      requestId: error.requestId,
    };
  }
  let bodyKey = "err.unknown";
  if (code === "llm_not_configured") bodyKey = "err.notConfigured";
  else if (code === "llm_timeout") bodyKey = "err.timeout";
  else if (code === "stream_interrupted") bodyKey = "err.interrupted";
  else if (code === "llm_unreachable" || code === "network") bodyKey = "err.network";
  else if (code === "llm_provider_error" || status >= 500) bodyKey = "err.server";
  else if (
    status === 400 ||
    status === 422 ||
    code === "invalid_request" ||
    code === "invalid_agent_request"
  ) {
    bodyKey = "err.invalid";
  }
  const body = t(bodyKey);
  return {
    title: t("chat.error"),
    body: reference ? `${body} ${reference}` : body,
    rateLimited: false,
    retryAfter: undefined,
    requestId: error.requestId,
  };
}

/** Stable error class used by tests and telemetry-free UI logic. */
export function errorCopyKey(error: ChatError): string {
  const status = error.status || 0;
  const code = error.code || "unknown";
  if (code === "aborted") return "chat.aborted";
  if (status === 429 || code === "rate_limited" || code === "llm_rate_limited") {
    return "chat.rateLimitedTitle";
  }
  if (code === "llm_not_configured") return "err.notConfigured";
  if (code === "llm_timeout") return "err.timeout";
  if (code === "stream_interrupted") return "err.interrupted";
  if (code === "llm_unreachable" || code === "network") return "err.network";
  if (code === "llm_provider_error" || status >= 500) return "err.server";
  if (
    status === 400 ||
    status === 422 ||
    code === "invalid_request" ||
    code === "invalid_agent_request"
  ) {
    return "err.invalid";
  }
  return "err.unknown";
}
