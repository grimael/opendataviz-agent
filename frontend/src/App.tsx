import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { fetchHealth, normalizeChatError, streamChat, type ChatError } from "./api/client";
import type { ChartSpec, ChatRequest, StreamEvent, ToolCallLog } from "./api/types";
import { ChatPanel } from "./components/ChatPanel";
import { InsightsPanel, type InsightsTab } from "./components/InsightsPanel";
import { SettingsDialog } from "./components/SettingsDialog";
import { Sidebar, type HealthState } from "./components/Sidebar";
import { translate, type TranslationKey } from "./i18n/translations";
import {
  buildHistory,
  chartFingerprint,
  clearLocalData,
  createConversation,
  deriveTitle,
  loadConversations,
  loadPinnedCharts,
  MAX_STORED_CONVERSATIONS,
  saveConversations,
  savePinnedCharts,
  type Conversation,
  type PinnedChart,
  type StoredMessage,
} from "./lib/conversations";
import {
  applyDocumentSettings,
  loadSettings,
  newId,
  saveSettings,
  type Settings,
} from "./lib/storage";

function LogoMark({ small = false }: { small?: boolean }) {
  return (
    <svg
      viewBox="0 0 32 32"
      width={small ? 22 : 28}
      height={small ? 22 : 28}
      aria-hidden="true"
      focusable="false"
    >
      <rect width="32" height="32" rx="8" fill="currentColor" />
      <path
        d="M7 22V16M13 22V11M19 22V14M25 22V8"
        stroke="var(--brand-mark-fg)"
        strokeWidth="3"
        strokeLinecap="round"
      />
    </svg>
  );
}

export default function App() {
  const [settings, setSettings] = useState<Settings>(() => loadSettings());
  const [conversations, setConversations] = useState<Conversation[]>(() => loadConversations());
  const [activeId, setActiveId] = useState<string | null>(null);
  const [pins, setPins] = useState<PinnedChart[]>(() => loadPinnedCharts());
  const [streaming, setStreaming] = useState(false);
  const streamingRef = useRef(false);
  const abortRef = useRef<AbortController | null>(null);
  const [health, setHealth] = useState<HealthState | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [insightsOpen, setInsightsOpen] = useState(false);
  const [insightsTab, setInsightsTab] = useState<InsightsTab>("charts");

  const language = settings.language;
  const t = useCallback(
    (key: TranslationKey, params?: Record<string, string | number>) =>
      translate(language, key, params),
    [language],
  );

  const active = useMemo(
    () => conversations.find((conversation) => conversation.id === activeId) ?? null,
    [conversations, activeId],
  );

  const activeCharts = useMemo(() => {
    const list =
      active?.messages.flatMap((message) =>
        (message.charts ?? []).map((chart, index) => ({
          key: `${message.id}-${index}`,
          chart,
        })),
      ) ?? [];
    return list.reverse();
  }, [active]);

  const latestAssistant = useMemo(() => {
    if (!active) return null;
    for (let index = active.messages.length - 1; index >= 0; index -= 1) {
      const message = active.messages[index];
      if (message.role === "assistant" && !message.pending) return message;
    }
    return null;
  }, [active]);

  const pinnedFingerprints = useMemo(
    () => new Set(pins.map((pin) => chartFingerprint(pin.chart))),
    [pins],
  );
  const isPinned = useCallback(
    (chart: ChartSpec) => pinnedFingerprints.has(chartFingerprint(chart)),
    [pinnedFingerprints],
  );

  // Apply and persist user settings (theme + language).
  useEffect(() => {
    applyDocumentSettings(settings);
    saveSettings(settings);
  }, [settings]);

  // Persist conversations only when no turn is streaming (avoids writes per token).
  useEffect(() => {
    if (conversations.some((conversation) => conversation.messages.some((message) => message.pending))) {
      return;
    }
    saveConversations(conversations.filter((conversation) => conversation.messages.length > 0));
  }, [conversations]);

  useEffect(() => {
    savePinnedCharts(pins);
  }, [pins]);

  useEffect(() => {
    const controller = new AbortController();
    fetchHealth(controller.signal)
      .then((info) => {
        setHealth({
          online: true,
          configured: info.llm_configured,
          facts: info.total_facts,
        });
      })
      .catch(() => {
        if (!controller.signal.aborted) setHealth({ online: false });
      });
    return () => controller.abort();
  }, []);

  useEffect(
    () => () => {
      abortRef.current?.abort();
    },
    [],
  );

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setSidebarOpen(false);
        setInsightsOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const patchMessage = useCallback(
    (conversationId: string, messageId: string, patch: Partial<StoredMessage>) => {
      setConversations((previous) =>
        previous.map((conversation) =>
          conversation.id === conversationId
            ? {
                ...conversation,
                updatedAt: Date.now(),
                messages: conversation.messages.map((message) =>
                  message.id === messageId ? { ...message, ...patch } : message,
                ),
              }
            : conversation,
        ),
      );
    },
    [],
  );

  const runStream = useCallback(
    async (
      conversationId: string,
      assistantId: string,
      text: string,
      history: ChatRequest["history"],
      serverConversationId: string | undefined,
    ) => {
      const controller = new AbortController();
      abortRef.current = controller;
      streamingRef.current = true;
      setStreaming(true);

      let reply = "";
      const tools: ToolCallLog[] = [];
      const charts: ChartSpec[] = [];
      const turn: { done: boolean; error: ChatError | null } = { done: false, error: null };

      const request: ChatRequest = { message: text, history: history ?? [] };
      if (serverConversationId) request.conversation_id = serverConversationId;

      try {
        await streamChat(
          request,
          (event: StreamEvent) => {
            if (event.type === "delta") {
              reply += event.text;
              patchMessage(conversationId, assistantId, { content: reply, streaming: true });
            } else if (event.type === "tool") {
              tools.push({ name: event.name, args: {} });
              patchMessage(conversationId, assistantId, {
                toolCalls: [...tools],
                streaming: true,
              });
            } else if (event.type === "chart") {
              charts.push(event.chart);
              setInsightsTab("charts");
              patchMessage(conversationId, assistantId, {
                charts: [...charts],
                streaming: true,
              });
            } else if (event.type === "done") {
              turn.done = true;
              reply = event.reply ?? reply;
              tools.splice(0, tools.length, ...(event.tool_calls ?? []));
              charts.splice(0, charts.length, ...(event.charts ?? []));
              setConversations((previous) =>
                previous.map((conversation) =>
                  conversation.id === conversationId
                    ? {
                        ...conversation,
                        conversationId: event.conversation_id ?? conversation.conversationId,
                        updatedAt: Date.now(),
                        messages: conversation.messages.map((message) =>
                          message.id === assistantId
                            ? {
                                ...message,
                                content: reply,
                                toolCalls: [...tools],
                                citations: event.citations ?? [],
                                charts: [...charts],
                                warnings: event.warnings ?? [],
                                pending: false,
                                streaming: false,
                              }
                            : message,
                        ),
                      }
                    : conversation,
                ),
              );
            } else if (event.type === "error") {
              turn.error = {
                code: event.code ?? "unknown",
                status: 0,
                message: event.message ?? "",
                requestId: event.request_id,
              };
            }
          },
          controller.signal,
        );

        if (turn.error) {
          patchMessage(conversationId, assistantId, {
            error: turn.error,
            pending: false,
            streaming: false,
            content: reply,
          });
        } else if (!turn.done) {
          if (controller.signal.aborted) {
            patchMessage(conversationId, assistantId, {
              aborted: true,
              pending: false,
              streaming: false,
              content: reply,
            });
          } else {
            patchMessage(conversationId, assistantId, {
              error: { code: "stream_interrupted", status: 0, message: "Stream ended without done" },
              pending: false,
              streaming: false,
              content: reply,
            });
          }
        }
      } catch (error) {
        const info = normalizeChatError(error);
        if (info.code === "aborted") {
          patchMessage(conversationId, assistantId, {
            aborted: true,
            pending: false,
            streaming: false,
            content: reply,
          });
        } else {
          patchMessage(conversationId, assistantId, {
            error: info,
            pending: false,
            streaming: false,
            content: reply,
          });
        }
      } finally {
        streamingRef.current = false;
        setStreaming(false);
        abortRef.current = null;
      }
    },
    [patchMessage],
  );

  const handleSend = useCallback(
    (raw: string) => {
      const text = raw.trim();
      if (!text || streamingRef.current) return;
      const existing =
        conversations.find((conversation) => conversation.id === activeId) ?? null;
      const userMessage: StoredMessage = { id: newId("msg"), role: "user", content: text };
      const assistantId = newId("msg");
      const assistantMessage: StoredMessage = {
        id: assistantId,
        role: "assistant",
        content: "",
        pending: true,
        streaming: true,
        toolCalls: [],
        charts: [],
      };
      const history = existing ? buildHistory(existing.messages) : [];
      let conversationId: string;

      if (existing) {
        conversationId = existing.id;
        setConversations((previous) =>
          previous.map((conversation) =>
            conversation.id === conversationId
              ? {
                  ...conversation,
                  updatedAt: Date.now(),
                  messages: [...conversation.messages, userMessage, assistantMessage],
                }
              : conversation,
          ),
        );
      } else {
        const created = createConversation(deriveTitle(text, t("chat.newTitle")));
        conversationId = created.id;
        setConversations((previous) =>
          [
            { ...created, messages: [userMessage, assistantMessage] },
            ...previous,
          ].slice(0, MAX_STORED_CONVERSATIONS + 5),
        );
        setActiveId(created.id);
        setSidebarOpen(false);
      }
      void runStream(
        conversationId,
        assistantId,
        text,
        history,
        existing?.conversationId,
      );
    },
    [activeId, conversations, runStream, t],
  );

  const handleRetry = useCallback(() => {
    if (streamingRef.current) return;
    const conversation = conversations.find((item) => item.id === activeId);
    if (!conversation) return;
    const messages = conversation.messages;
    let lastUserIndex = -1;
    for (let index = messages.length - 1; index >= 0; index -= 1) {
      if (messages[index].role === "user") {
        lastUserIndex = index;
        break;
      }
    }
    if (lastUserIndex < 0) return;
    const lastUser = messages[lastUserIndex];
    const kept = messages.slice(0, lastUserIndex + 1);
    const history = buildHistory(messages, lastUser.id);
    const assistantId = newId("msg");
    const assistantMessage: StoredMessage = {
      id: assistantId,
      role: "assistant",
      content: "",
      pending: true,
      streaming: true,
      toolCalls: [],
      charts: [],
    };
    setConversations((previous) =>
      previous.map((item) =>
        item.id === conversation.id
          ? { ...item, updatedAt: Date.now(), messages: [...kept, assistantMessage] }
          : item,
      ),
    );
    void runStream(
      conversation.id,
      assistantId,
      lastUser.content,
      history,
      conversation.conversationId,
    );
  }, [activeId, conversations, runStream]);

  const handleStop = useCallback(() => {
    abortRef.current?.abort();
  }, []);

  const handleNew = useCallback(() => {
    abortRef.current?.abort();
    setActiveId(null);
    setSidebarOpen(false);
    setInsightsOpen(false);
    setInsightsTab("charts");
  }, []);

  const handleSelect = useCallback((id: string) => {
    if (streamingRef.current) abortRef.current?.abort();
    setActiveId(id);
    setSidebarOpen(false);
    setInsightsOpen(false);
  }, []);

  const handleDelete = useCallback(
    (id: string) => {
      if (streamingRef.current && activeId === id) abortRef.current?.abort();
      setConversations((previous) => previous.filter((conversation) => conversation.id !== id));
      setActiveId((current) => {
        if (current !== id) return current;
        const remaining = conversations.filter((conversation) => conversation.id !== id);
        return remaining[0]?.id ?? null;
      });
    },
    [activeId, conversations],
  );

  const togglePin = useCallback((chart: ChartSpec) => {
    const fingerprint = chartFingerprint(chart);
    setPins((previous) => {
      if (previous.some((pin) => chartFingerprint(pin.chart) === fingerprint)) {
        return previous.filter((pin) => chartFingerprint(pin.chart) !== fingerprint);
      }
      return [
        { id: newId("pin"), chart, pinnedAt: Date.now() },
        ...previous,
      ].slice(0, 30);
    });
  }, []);

  const clearAllLocal = useCallback(() => {
    abortRef.current?.abort();
    clearLocalData();
    setConversations([]);
    setPins([]);
    setActiveId(null);
  }, []);

  const openInsights = (tab: InsightsTab) => {
    setInsightsTab(tab);
    setInsightsOpen(true);
  };

  return (
    <div className="app-shell">
      <a className="skip-link" href="#chat-main">
        {t("a11y.skip")}
      </a>

      <Sidebar
        conversations={conversations}
        activeId={activeId}
        open={sidebarOpen}
        onClose={() => setSidebarOpen(false)}
        onSelect={handleSelect}
        onNew={handleNew}
        onDelete={handleDelete}
        onOpenPinned={() => {
          setInsightsTab("charts");
          setSidebarOpen(false);
        }}
        onOpenSettings={() => setSettingsOpen(true)}
        language={language}
        health={health}
      />

      <main className="chat-column" id="chat-main" tabIndex={-1}>
        <header className="topbar">
          <button
            type="button"
            className="btn btn-ghost btn-icon topbar-menu"
            aria-label={t("nav.menu")}
            onClick={() => setSidebarOpen(true)}
          >
            <span aria-hidden="true">☰</span>
          </button>
          <div className="topbar-brand">
            <LogoMark small />
          </div>
          <h1 className="topbar-title">{active ? active.title : t("chat.newTitle")}</h1>
          <div className="topbar-actions">
            <button
              type="button"
              className="btn btn-ghost btn-xs topbar-insight-btn"
              onClick={() => openInsights("charts")}
            >
              {t("insights.chartsTab")}
            </button>
            <button
              type="button"
              className="btn btn-ghost btn-xs topbar-insight-btn"
              onClick={() => openInsights("analytics")}
            >
              {t("insights.analyticsTab")}
            </button>
            <button
              type="button"
              className="btn btn-ghost btn-icon"
              aria-label={t("nav.toggleTheme")}
              title={t("nav.toggleTheme")}
              onClick={() =>
                setSettings((previous) => ({
                  ...previous,
                  theme: previous.theme === "dark" ? "light" : "dark",
                }))
              }
            >
              <span aria-hidden="true">{settings.theme === "dark" ? "☀" : "☾"}</span>
            </button>
          </div>
        </header>

        <ChatPanel
          conversation={active}
          language={language}
          streaming={streaming}
          onSend={handleSend}
          onStop={handleStop}
          onRetry={handleRetry}
          onOpenCharts={() => openInsights("charts")}
        />
      </main>

      <InsightsPanel
        tab={insightsTab}
        onTabChange={setInsightsTab}
        activeCharts={activeCharts}
        pins={pins}
        latestAssistant={latestAssistant}
        theme={settings.theme}
        language={language}
        open={insightsOpen}
        onClose={() => setInsightsOpen(false)}
        onTogglePin={togglePin}
        isPinned={isPinned}
      />

      {(sidebarOpen || insightsOpen) && (
        <div
          className="drawer-backdrop"
          aria-hidden="true"
          onClick={() => {
            setSidebarOpen(false);
            setInsightsOpen(false);
          }}
        />
      )}

      <SettingsDialog
        open={settingsOpen}
        settings={settings}
        onChange={setSettings}
        onClose={() => setSettingsOpen(false)}
        onClearLocal={clearAllLocal}
        language={language}
      />
    </div>
  );
}
