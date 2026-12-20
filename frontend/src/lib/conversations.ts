import type { ChatError } from "../api/client";
import type { ChartSpec, Citation, ToolCallLog } from "../api/types";
import { newId, readJson, writeJson } from "./storage";

export interface StoredMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  charts?: ChartSpec[];
  citations?: Citation[];
  toolCalls?: ToolCallLog[];
  warnings?: string[];
  error?: ChatError;
  aborted?: boolean;
  pending?: boolean;
  streaming?: boolean;
}

export interface Conversation {
  id: string;
  /** Server-side memory session id (returned by the agent). */
  conversationId?: string;
  title: string;
  createdAt: number;
  updatedAt: number;
  messages: StoredMessage[];
}

export interface PinnedChart {
  id: string;
  chart: ChartSpec;
  pinnedAt: number;
}

const CONVERSATIONS_KEY = "odv.agent.conversations.v1";
const PINS_KEY = "odv.agent.pins.v1";
export const MAX_STORED_CONVERSATIONS = 30;
export const MAX_STORED_MESSAGES = 80;
export const MAX_HISTORY_MESSAGES = 16;
export const MAX_PINNED_CHARTS = 30;

export function deriveTitle(text: string, fallback: string): string {
  const clean = text.replace(/\s+/g, " ").trim();
  if (!clean) return fallback;
  return clean.length > 64 ? `${clean.slice(0, 63)}…` : clean;
}

export function loadConversations(): Conversation[] {
  const raw = readJson<unknown>(CONVERSATIONS_KEY, []);
  if (!Array.isArray(raw)) return [];
  const valid: Conversation[] = [];
  for (const item of raw) {
    if (!item || typeof item !== "object") continue;
    const candidate = item as Partial<Conversation>;
    if (typeof candidate.id !== "string" || !Array.isArray(candidate.messages)) continue;
    valid.push({
      id: candidate.id,
      conversationId:
        typeof candidate.conversationId === "string" ? candidate.conversationId : undefined,
      title: typeof candidate.title === "string" ? candidate.title : "Conversation",
      createdAt: typeof candidate.createdAt === "number" ? candidate.createdAt : Date.now(),
      updatedAt: typeof candidate.updatedAt === "number" ? candidate.updatedAt : Date.now(),
      messages: candidate.messages.filter(
        (message): message is StoredMessage =>
          Boolean(message) &&
          typeof message.id === "string" &&
          (message.role === "user" || message.role === "assistant") &&
          typeof message.content === "string",
      ),
    });
  }
  return valid.sort((a, b) => b.updatedAt - a.updatedAt).slice(0, MAX_STORED_CONVERSATIONS);
}

export function saveConversations(conversations: Conversation[]): void {
  const bounded = [...conversations]
    .sort((a, b) => b.updatedAt - a.updatedAt)
    .slice(0, MAX_STORED_CONVERSATIONS)
    .map((conversation) => ({
      ...conversation,
      messages: conversation.messages.slice(-MAX_STORED_MESSAGES),
    }));
  writeJson(CONVERSATIONS_KEY, bounded);
}

export function createConversation(title: string): Conversation {
  const now = Date.now();
  return { id: newId("conv"), title, createdAt: now, updatedAt: now, messages: [] };
}

/** History sent to the API: last N non-empty user/assistant turns (bounded). */
export function buildHistory(
  messages: StoredMessage[],
  beforeMessageId?: string,
): Array<{ role: "user" | "assistant"; content: string }> {
  const slice = beforeMessageId
    ? messages.slice(0, messages.findIndex((message) => message.id === beforeMessageId))
    : messages;
  return slice
    .filter(
      (message) =>
        (message.role === "user" || message.role === "assistant") &&
        !message.pending &&
        message.content.trim().length > 0,
    )
    .slice(-MAX_HISTORY_MESSAGES)
    .map((message) => ({ role: message.role, content: message.content }));
}

export function loadPinnedCharts(): PinnedChart[] {
  const raw = readJson<unknown>(PINS_KEY, []);
  if (!Array.isArray(raw)) return [];
  return raw
    .filter(
      (item): item is PinnedChart =>
        Boolean(item) &&
        typeof item === "object" &&
        typeof (item as PinnedChart).id === "string" &&
        typeof (item as PinnedChart).pinnedAt === "number" &&
        Boolean((item as PinnedChart).chart) &&
        typeof (item as PinnedChart).chart.kind === "string",
    )
    .sort((a, b) => b.pinnedAt - a.pinnedAt)
    .slice(0, MAX_PINNED_CHARTS);
}

export function savePinnedCharts(pins: PinnedChart[]): void {
  writeJson(PINS_KEY, pins.slice(0, MAX_PINNED_CHARTS));
}

export function chartFingerprint(chart: ChartSpec): string {
  try {
    return JSON.stringify(chart);
  } catch {
    return `${chart.kind}:${chart.title}`;
  }
}

export function clearLocalData(): void {
  try {
    window.localStorage.removeItem(CONVERSATIONS_KEY);
    window.localStorage.removeItem(PINS_KEY);
  } catch {
    // ignore
  }
}
