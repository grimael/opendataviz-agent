import { describe, expect, it } from "vitest";

import {
  buildHistory,
  chartFingerprint,
  createConversation,
  deriveTitle,
  loadConversations,
  loadPinnedCharts,
  MAX_HISTORY_MESSAGES,
  MAX_STORED_CONVERSATIONS,
  MAX_STORED_MESSAGES,
  saveConversations,
  savePinnedCharts,
  type Conversation,
} from "../src/lib/conversations";
import { errorCopyKey } from "../src/lib/errors";
import { loadSettings, saveSettings, applyDocumentSettings } from "../src/lib/storage";
import type { ChartSpec } from "../src/api/types";

function makeConversation(index: number, messageCount = 2): Conversation {
  const created = createConversation(`Conversation ${index}`);
  return {
    ...created,
    id: `conv-${index}`,
    updatedAt: 1000 + index,
    messages: Array.from({ length: messageCount }, (_, messageIndex) => ({
      id: `m-${index}-${messageIndex}`,
      role: messageIndex % 2 === 0 ? "user" : "assistant",
      content: `Message ${messageIndex}`,
    })),
  };
}

describe("conversation storage", () => {
  it("bounds stored conversations and messages per conversation", () => {
    const many = Array.from({ length: MAX_STORED_CONVERSATIONS + 12 }, (_, index) =>
      makeConversation(index, MAX_STORED_MESSAGES + 15),
    );
    saveConversations(many);
    const loaded = loadConversations();
    expect(loaded).toHaveLength(MAX_STORED_CONVERSATIONS);
    expect(loaded[0].updatedAt).toBeGreaterThan(loaded[1].updatedAt);
    expect(loaded[0].messages).toHaveLength(MAX_STORED_MESSAGES);
  });

  it("drops malformed stored entries without throwing", () => {
    window.localStorage.setItem("odv.agent.conversations.v1", "{not json");
    expect(loadConversations()).toEqual([]);
    window.localStorage.setItem(
      "odv.agent.conversations.v1",
      JSON.stringify([
        null,
        42,
        { id: "ok", title: "T", messages: [{ id: "m", role: "user", content: "hi" }, { bad: true }] },
        { id: 7, messages: [] },
      ]),
    );
    const loaded = loadConversations();
    expect(loaded).toHaveLength(1);
    expect(loaded[0].messages).toHaveLength(1);
  });

  it("builds bounded history of non-pending messages", () => {
    const messages = Array.from({ length: 25 }, (_, index) => ({
      id: `m${index}`,
      role: (index % 2 === 0 ? "user" : "assistant") as "user" | "assistant",
      content: `content ${index}`,
    }));
    const history = buildHistory(messages);
    expect(history).toHaveLength(MAX_HISTORY_MESSAGES);
    expect(history[0].content).toBe("content 9");
    expect(history[history.length - 1].content).toBe("content 24");

    const withPending = [
      ...messages.slice(0, 3),
      { id: "pending", role: "assistant" as const, content: "", pending: true },
    ];
    expect(buildHistory(withPending).map((item) => item.content)).toEqual([
      "content 0",
      "content 1",
      "content 2",
    ]);

    const before = buildHistory(messages, "m2");
    expect(before.map((item) => item.content)).toEqual(["content 0", "content 1"]);
  });

  it("derives a short single-line title", () => {
    expect(deriveTitle("  Quel est\n le PIB ?  ", "Fallback")).toBe("Quel est le PIB ?");
    expect(deriveTitle("   ", "Fallback")).toBe("Fallback");
    const long = deriveTitle("a".repeat(100), "Fallback");
    expect(long.length).toBeLessThanOrEqual(64);
    expect(long.endsWith("…")).toBe(true);
  });

  it("stores pinned charts de-duplicated by caller fingerprint", () => {
    const chart: ChartSpec = {
      kind: "bar",
      title: "PIB",
      source: "World Bank",
      labels: ["2022"],
      series: [{ label: "Ghana", data: [1] }],
    };
    const key = chartFingerprint(chart);
    savePinnedCharts([
      { id: "p1", chart, pinnedAt: 10 },
      { id: "p2", chart: { ...chart, title: "Autre" }, pinnedAt: 20 },
    ]);
    const pins = loadPinnedCharts();
    expect(pins).toHaveLength(2);
    expect(pins[0].pinnedAt).toBe(20);
    expect(chartFingerprint(pins[1].chart)).toBe(key);
  });
});

describe("settings", () => {
  it("persists language/theme and applies them to the document", () => {
    saveSettings({ language: "en", theme: "dark" });
    const loaded = loadSettings();
    expect(loaded).toEqual({ language: "en", theme: "dark" });
    applyDocumentSettings(loaded);
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(document.documentElement.lang).toBe("en");
  });

  it("falls back to defaults on invalid stored values", () => {
    window.localStorage.setItem(
      "odv.agent.settings.v1",
      JSON.stringify({ language: "de", theme: "neon" }),
    );
    const loaded = loadSettings();
    expect(["fr", "en"]).toContain(loaded.language);
    expect(["light", "dark"]).toContain(loaded.theme);
  });
});

describe("error copy mapping", () => {
  it("maps stable server codes to translatable keys", () => {
    expect(errorCopyKey({ code: "llm_not_configured", status: 503, message: "" })).toBe(
      "err.notConfigured",
    );
    expect(errorCopyKey({ code: "llm_timeout", status: 504, message: "" })).toBe("err.timeout");
    expect(errorCopyKey({ code: "llm_unreachable", status: 502, message: "" })).toBe("err.network");
    expect(errorCopyKey({ code: "llm_provider_error", status: 502, message: "" })).toBe(
      "err.server",
    );
    expect(errorCopyKey({ code: "invalid_agent_request", status: 400, message: "" })).toBe(
      "err.invalid",
    );
    expect(errorCopyKey({ code: "rate_limited", status: 429, message: "" })).toBe(
      "chat.rateLimitedTitle",
    );
    expect(errorCopyKey({ code: "aborted", status: 0, message: "" })).toBe("chat.aborted");
    expect(errorCopyKey({ code: "network", status: 0, message: "" })).toBe("err.network");
    expect(errorCopyKey({ code: "mystery", status: 0, message: "" })).toBe("err.unknown");
  });
});
