/**
 * Browser-session scoped persistence for the conversational UI.
 *
 * `sessionStorage` is bound to one tab/window and survives reloads, but is
 * cleared when the tab/browser closes. A random per-session token is sent to
 * the API so both client-side history and server-side conversation memory are
 * isolated from any previous browser session. Nothing is written to
 * `localStorage` anymore (the legacy key is cleaned up on startup).
 */

const SESSION_TOKEN_KEY = "odv-agent-session-token-v1";
const CONVERSATIONS_KEY = "odv-agent-session-conversations-v1";
const LEGACY_LOCAL_KEY = "odv-agent-terminal-v2";
const TOKEN_RE = /^[A-Za-z0-9_-]{8,64}$/;

let cachedToken: string | null = null;

function randomHex(bytes: number): string {
  const buffer = new Uint8Array(bytes);
  if (typeof crypto !== "undefined" && typeof crypto.getRandomValues === "function") {
    crypto.getRandomValues(buffer);
  } else {
    for (let i = 0; i < buffer.length; i += 1) {
      buffer[i] = Math.floor(Math.random() * 256);
    }
  }
  return Array.from(buffer, (value) => value.toString(16).padStart(2, "0")).join("");
}

/** Unpredictable conversation/message id (crypto-backed when available). */
export function makeId(prefix = ""): string {
  let core: string;
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    try {
      core = crypto.randomUUID().replace(/-/g, "");
    } catch {
      core = randomHex(16);
    }
  } else {
    core = randomHex(16);
  }
  return `${prefix}${core}`;
}

function makeSessionToken(): string {
  return `sess_${makeId()}`;
}

/** Stable per-tab token; regenerated automatically for a new browser session. */
export function getSessionToken(): string {
  if (cachedToken) return cachedToken;
  if (typeof window === "undefined") return "";
  try {
    const stored = window.sessionStorage.getItem(SESSION_TOKEN_KEY);
    if (stored && TOKEN_RE.test(stored)) {
      cachedToken = stored;
      return stored;
    }
  } catch {
    // Storage unavailable: fall back to an in-memory token for this page.
  }
  const token = makeSessionToken();
  try {
    window.sessionStorage.setItem(SESSION_TOKEN_KEY, token);
  } catch {
    // Ignore quota/privacy-mode failures; the in-memory token still isolates.
  }
  cachedToken = token;
  return token;
}

export function loadSessionConversations<T>(): T[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = window.sessionStorage.getItem(CONVERSATIONS_KEY);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    return Array.isArray(parsed) ? (parsed as T[]) : [];
  } catch {
    return [];
  }
}

export function saveSessionConversations(items: unknown[]): void {
  if (typeof window === "undefined") return;
  try {
    window.sessionStorage.setItem(CONVERSATIONS_KEY, JSON.stringify(items.slice(0, 30)));
  } catch {
    // Ignore storage quota issues cleanly.
  }
}

/** Remove history accidentally persisted by older builds in localStorage. */
export function clearLegacyConversationStorage(): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.removeItem(LEGACY_LOCAL_KEY);
  } catch {
    // Ignore storage errors.
  }
}

/** Test helper: drop the cached token so the next call re-reads storage. */
export function resetSessionTokenCache(): void {
  cachedToken = null;
}
