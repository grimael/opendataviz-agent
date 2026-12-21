import type { ChatRequest, ChatResponse, StreamEvent } from "./types";

/** Base URL of the API; never contains a key. */
export function apiBaseUrl(): string {
  const raw =
    typeof process !== "undefined"
      ? process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000"
      : "http://127.0.0.1:8000";
  return raw.trim().replace(/\/+$/, "");
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId?: string;
  readonly retryAfter?: number;

  constructor(
    message: string,
    options: {
      status?: number;
      code?: string;
      requestId?: string;
      retryAfter?: number;
    } = {},
  ) {
    super(message);
    this.name = "ApiError";
    this.status = options.status ?? 0;
    this.code = options.code ?? "unknown";
    this.requestId = options.requestId;
    this.retryAfter = options.retryAfter;
  }
}

export interface ChatError {
  code: string;
  status: number;
  message: string;
  requestId?: string;
  retryAfter?: number;
}

/** Normalise any thrown value into a user-safe, translatable error shape. */
export function normalizeChatError(error: unknown): ChatError {
  if (error instanceof DOMException && error.name === "AbortError") {
    return { code: "aborted", status: 0, message: error.message };
  }
  if (error instanceof ApiError) {
    return {
      code: error.code,
      status: error.status,
      message: error.message,
      requestId: error.requestId,
      retryAfter: error.retryAfter,
    };
  }
  if (error instanceof TypeError) {
    return { code: "network", status: 0, message: error.message };
  }
  if (error instanceof Error) {
    return { code: "unknown", status: 0, message: error.message };
  }
  return { code: "unknown", status: 0, message: String(error) };
}

function parseRetryAfter(value: string | null): number | undefined {
  if (!value) return undefined;
  const seconds = Number(value);
  if (Number.isFinite(seconds) && seconds >= 0) return Math.ceil(seconds);
  const date = Date.parse(value);
  if (Number.isFinite(date)) {
    return Math.max(0, Math.ceil((date - Date.now()) / 1000));
  }
  return undefined;
}

async function toApiError(response: Response): Promise<ApiError> {
  const retryAfter = parseRetryAfter(response.headers.get("Retry-After"));
  const requestId = response.headers.get("X-Request-ID") ?? undefined;
  let code = response.status === 429 ? "rate_limited" : "http_error";
  let message = response.statusText || `HTTP ${response.status}`;
  let detailRequestId: string | undefined;
  try {
    const payload: unknown = await response.json();
    if (payload && typeof payload === "object" && "detail" in payload) {
      const detail = (payload as { detail?: unknown }).detail;
      if (typeof detail === "string") {
        message = detail;
      } else if (Array.isArray(detail)) {
        code = "invalid_request";
        message = "Invalid request";
      } else if (detail && typeof detail === "object") {
        const record = detail as Record<string, unknown>;
        if (typeof record.code === "string") code = record.code;
        if (typeof record.message === "string") message = record.message;
        if (typeof record.request_id === "string") detailRequestId = record.request_id;
      }
    }
  } catch {
    // Non-JSON error body: keep the HTTP status text.
  }
  return new ApiError(message, {
    status: response.status,
    code,
    requestId: detailRequestId ?? requestId,
    retryAfter,
  });
}

/**
 * Incremental Server-Sent Events parser (POST + fetch streaming).
 * Handles partial chunks, CRLF, multi-line data, comments and heartbeats.
 */
export function createSseParser(
  onEvent: (payload: StreamEvent) => void,
): { push: (chunk: string) => void; flush: () => void } {
  let buffer = "";
  const boundary = /\r?\n\r?\n/;

  const emitBlock = (block: string) => {
    const dataLines: string[] = [];
    for (const line of block.split(/\r?\n/)) {
      if (!line || line.startsWith(":")) continue;
      const colon = line.indexOf(":");
      const field = colon === -1 ? line : line.slice(0, colon);
      let value = colon === -1 ? "" : line.slice(colon + 1);
      if (value.startsWith(" ")) value = value.slice(1);
      if (field === "data") dataLines.push(value);
    }
    if (dataLines.length === 0) return;
    try {
      const parsed: unknown = JSON.parse(dataLines.join("\n"));
      if (parsed && typeof parsed === "object" && "type" in parsed) {
        onEvent(parsed as StreamEvent);
      }
    } catch {
      // Malformed frame: ignore it rather than breaking the stream.
    }
  };

  return {
    push(chunk: string) {
      buffer += chunk;
      let match = boundary.exec(buffer);
      while (match) {
        const end = match.index;
        emitBlock(buffer.slice(0, end));
        buffer = buffer.slice(end + match[0].length);
        match = boundary.exec(buffer);
      }
    },
    flush() {
      if (buffer.trim()) emitBlock(buffer);
      buffer = "";
    },
  };
}

const jsonHeaders = { "Content-Type": "application/json" };

/**
 * The session token travels in the JSON body (memory scope) and as a query
 * parameter for the per-session quota. We deliberately avoid a custom
 * X-Session-Token request header: browsers preflight it, which breaks chat
 * while an older API revision is still deployed without that CORS allowance.
 */
function chatUrl(path: string, sessionToken?: string): string {
  const base = `${apiBaseUrl()}${path}`;
  if (!sessionToken) return base;
  return `${base}?session_token=${encodeURIComponent(sessionToken)}`;
}

export async function postChat(
  request: ChatRequest,
  signal?: AbortSignal,
): Promise<ChatResponse> {
  const response = await fetch(chatUrl("/agent/chat", request.session_token), {
    method: "POST",
    headers: { ...jsonHeaders, Accept: "application/json" },
    body: JSON.stringify(request),
    signal,
  });
  if (!response.ok) throw await toApiError(response);
  return (await response.json()) as ChatResponse;
}

export async function streamChat(
  request: ChatRequest,
  onEvent: (event: StreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch(chatUrl("/agent/chat/stream", request.session_token), {
    method: "POST",
    headers: { ...jsonHeaders, Accept: "text/event-stream" },
    body: JSON.stringify(request),
    signal,
  });
  if (!response.ok) throw await toApiError(response);
  if (!response.body) {
    throw new ApiError("Streaming is not supported by this browser", {
      code: "no_stream",
      status: 0,
    });
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  const parser = createSseParser(onEvent);
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      parser.push(decoder.decode(value, { stream: true }));
    }
    parser.push(decoder.decode());
    parser.flush();
  } finally {
    reader.releaseLock();
  }
}

export interface HealthInfo {
  status: string;
  database?: string;
  llm_configured?: boolean;
  total_facts?: number;
  last_quality_score?: number | null;
}

export async function fetchHealth(signal?: AbortSignal): Promise<HealthInfo> {
  const response = await fetch(`${apiBaseUrl()}/health`, {
    headers: { Accept: "application/json" },
    signal,
  });
  if (!response.ok) throw await toApiError(response);
  return (await response.json()) as HealthInfo;
}
