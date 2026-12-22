"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import type { ChartSpec, Citation, Language, ToolCallLog } from "@/api/types";
import { fetchHealth, type HealthInfo, normalizeChatError, streamChat } from "@/api/client";
import {
  BrandMark,
  IconArrowUpRight,
  IconClose,
  IconExport,
  IconLayers,
  IconMenu,
  IconNodes,
  IconPanel,
  IconPlus,
  IconSend,
  IconShield,
  IconSparkGraph,
  IconStop,
  IconTerminal,
  IconTrash,
} from "./Icons";
import { CopyButton } from "./CopyButton";
import { ObsidianChart } from "./ObsidianChart";
import { MarkdownText } from "./MarkdownText";
import {
  clearLegacyConversationStorage,
  getSessionToken,
  loadSessionConversations,
  makeId,
  saveSessionConversations,
} from "@/lib/session";

interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  tools?: ToolCallLog[];
  charts?: ChartSpec[];
  citations?: Citation[];
  streaming?: boolean;
  error?: string;
}

interface Conversation {
  id: string;
  title: string;
  updatedAt: number;
  messages: Message[];
}

const SUGGESTIONS: Record<
  Language,
  Array<{ code: string; tag: string; title: string; prompt: string }>
> = {
  fr: [
    {
      code: "01",
      tag: "COMPARAISON MACRO",
      title: "Sénégal vs Côte d'Ivoire",
      prompt:
        "Compare l'évolution du PIB et de la croissance entre le Sénégal et la Côte d'Ivoire depuis 2015 avec un graphique.",
    },
    {
      code: "02",
      tag: "CLASSEMENT 2023",
      title: "Top 10 PIB africains",
      prompt:
        "Quel est le top 10 des économies africaines par PIB en 2023 ? Présente un tableau et un graphique en barres.",
    },
    {
      code: "03",
      tag: "PROJECTIONS",
      title: "Trajectoire du Rwanda",
      prompt:
        "Montre les projections fiables d'espérance de vie et de PIB pour le Rwanda avec leurs intervalles.",
    },
    {
      code: "04",
      tag: "CORRÉLATION",
      title: "Électricité & Internet",
      prompt:
        "Analyse la corrélation entre l'accès à l'électricité et l'usage d'Internet en Afrique en 2022.",
    },
  ],
  en: [
    {
      code: "01",
      tag: "MACRO COMPARISON",
      title: "Senegal vs Ivory Coast",
      prompt:
        "Compare GDP and growth trajectory between Senegal and Ivory Coast since 2015 with a chart.",
    },
    {
      code: "02",
      tag: "2023 RANKING",
      title: "Top 10 African Economies",
      prompt:
        "Show the top 10 African economies by GDP in 2023 with a ranked bar chart.",
    },
    {
      code: "03",
      tag: "PROJECTIONS",
      title: "Rwanda Outlook",
      prompt:
        "Show reliable life expectancy and GDP projections for Rwanda with confidence intervals.",
    },
    {
      code: "04",
      tag: "CORRELATION",
      title: "Power & Connectivity",
      prompt:
        "Analyze the correlation between electricity access and internet usage across Africa in 2022.",
    },
  ],
};

function makeConversation(): Conversation {
  return {
    id: makeId("conv_"),
    title: "Nouvelle analyse",
    updatedAt: Date.now(),
    messages: [],
  };
}

function analysisFileName(title: string): string {
  const stem = (title || "analyse")
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
  return `${stem || "analyse"}.txt`;
}

function downloadTextFile(text: string, filename: string) {
  const blob = new Blob([text], { type: "text/plain;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}

export function AgentWorkspace() {
  const [locale, setLocale] = useState<Language>("fr");
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeId, setActiveId] = useState<string>("");
  const [input, setInput] = useState("");
  const [isStreaming, setIsStreaming] = useState(false);
  const [activeTools, setActiveTools] = useState<string[]>([]);
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [healthState, setHealthState] = useState<"loading" | "ok" | "offline">("loading");
  const [studioOpen, setStudioOpen] = useState(true);
  const [studioTab, setStudioTab] = useState<"charts" | "sources">("charts");
  const [sidebarOpen, setSidebarOpen] = useState(false);

  const abortRef = useRef<AbortController | null>(null);
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLTextAreaElement | null>(null);
  const sessionTokenRef = useRef<string>("");

  useEffect(() => {
    clearLegacyConversationStorage();
    sessionTokenRef.current = getSessionToken();
    const saved = loadSessionConversations<Conversation>();
    if (saved.length > 0) {
      setConversations(saved);
      setActiveId(saved[0].id);
    } else {
      const initial = makeConversation();
      setConversations([initial]);
      setActiveId(initial.id);
    }
  }, []);

  useEffect(() => {
    if (conversations.length > 0) {
      saveSessionConversations(conversations);
    }
  }, [conversations]);

  useEffect(() => {
    let mounted = true;
    const probe = async () => {
      try {
        const res = await fetchHealth();
        if (!mounted) return;
        setHealth(res);
        setHealthState("ok");
      } catch {
        if (!mounted) return;
        setHealthState("offline");
      }
    };
    probe();
    const timer = setInterval(probe, 30000);
    return () => {
      mounted = false;
      clearInterval(timer);
    };
  }, []);

  const activeConv = useMemo(
    () => conversations.find((c) => c.id === activeId) ?? conversations[0],
    [conversations, activeId],
  );

  const allCharts = useMemo(() => {
    const list: ChartSpec[] = [];
    for (const m of activeConv?.messages ?? []) {
      if (m.charts?.length) list.push(...m.charts);
    }
    return list;
  }, [activeConv]);

  const allCitations = useMemo(() => {
    const seen = new Set<string>();
    const list: Citation[] = [];
    for (const m of activeConv?.messages ?? []) {
      for (const c of m.citations ?? []) {
        const key = `${c.label}|${c.url ?? ""}`;
        if (!seen.has(key)) {
          seen.add(key);
          list.push(c);
        }
      }
    }
    return list;
  }, [activeConv]);

  const analysisText = useMemo(() => {
    if (!activeConv) return "";
    const speaker = locale === "fr" ? "Vous" : "You";
    return activeConv.messages
      .filter((m) => m.content.trim())
      .map((m) => {
        let block = `${m.role === "user" ? speaker : "OpenDataViz Agent"}\n${m.content.trim()}`;
        if (m.citations?.length) {
          const lines = m.citations.map(
            (c) => `- ${c.label}${c.url ? ` (${c.url})` : ""}`,
          );
          block += `\n\n${locale === "fr" ? "Sources" : "Sources"} :\n${lines.join("\n")}`;
        }
        return block;
      })
      .join("\n\n");
  }, [activeConv, locale]);

  const resizeInput = () => {
    const el = inputRef.current;
    if (!el) return;
    // Tailwind max-h-32 on mobile, max-h-36 from the sm breakpoint.
    const maxHeight =
      typeof window !== "undefined" && window.matchMedia("(min-width: 640px)").matches
        ? 144
        : 128;
    el.style.height = "auto";
    el.style.height = `${Math.max(44, Math.min(el.scrollHeight, maxHeight))}px`;
    el.style.overflowY = el.scrollHeight > maxHeight ? "auto" : "hidden";
  };

  useEffect(() => {
    resizeInput();
  }, [input]);

  useEffect(() => {
    if (!sidebarOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setSidebarOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [sidebarOpen]);

  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    // Keep the welcome screen at the top; only follow the conversation once
    // there is at least one message (or while tools are running).
    const hasConversation = (activeConv?.messages.length ?? 0) > 0 || activeTools.length > 0;
    el.scrollTop = hasConversation ? el.scrollHeight : 0;
  }, [activeConv?.messages, activeTools, activeId]);

  const createConversation = () => {
    if (isStreaming) abortRef.current?.abort();
    const next = makeConversation();
    next.title = locale === "fr" ? "Nouvelle analyse" : "New analysis";
    setConversations((prev) => [next, ...prev]);
    setActiveId(next.id);
    setInput("");
    setSidebarOpen(false);
    inputRef.current?.focus();
  };

  const deleteConversation = (id: string, e: React.MouseEvent) => {
    e.stopPropagation();
    setConversations((prev) => {
      const remaining = prev.filter((c) => c.id !== id);
      if (remaining.length === 0) {
        const fresh = makeConversation();
        fresh.title = locale === "fr" ? "Nouvelle analyse" : "New analysis";
        setActiveId(fresh.id);
        return [fresh];
      }
      if (id === activeId) setActiveId(remaining[0].id);
      return remaining;
    });
  };

  const updateAssistant = (
    convId: string,
    assistantId: string,
    updater: (msg: Message) => Message,
  ) => {
    setConversations((prev) =>
      prev.map((c) =>
        c.id === convId
          ? {
              ...c,
              updatedAt: Date.now(),
              messages: c.messages.map((m) => (m.id === assistantId ? updater(m) : m)),
            }
          : c,
      ),
    );
  };

  const sendMessage = async (textOverride?: string) => {
    const query = (textOverride ?? input).trim();
    if (!query || isStreaming || !activeConv) return;

    const convId = activeConv.id;
    const history = activeConv.messages
      .filter((m) => m.content && !m.error)
      .slice(-12)
      .map((m) => ({ role: m.role, content: m.content }));

    const userMsg: Message = { id: makeId(), role: "user", content: query };
    const assistantId = makeId();
    const assistantMsg: Message = {
      id: assistantId,
      role: "assistant",
      content: "",
      tools: [],
      charts: [],
      citations: [],
      streaming: true,
    };

    setConversations((prev) =>
      prev.map((c) =>
        c.id === convId
          ? {
              ...c,
              title: c.messages.length === 0 ? query.slice(0, 42) : c.title,
              updatedAt: Date.now(),
              messages: [...c.messages, userMsg, assistantMsg],
            }
          : c,
      ),
    );
    setInput("");
    setIsStreaming(true);
    setActiveTools([]);

    const controller = new AbortController();
    abortRef.current = controller;
    const sessionToken = sessionTokenRef.current || getSessionToken();
    sessionTokenRef.current = sessionToken;

    try {
      await streamChat(
        {
          message: query,
          history,
          conversation_id: convId,
          session_token: sessionToken,
          progressive: true,
        },
        (event) => {
          if (event.type === "delta" && event.text) {
            updateAssistant(convId, assistantId, (m) => ({
              ...m,
              content: m.content + event.text,
            }));
          } else if (event.type === "replace") {
            updateAssistant(convId, assistantId, (m) => ({
              ...m,
              content: event.text ?? "",
            }));
          } else if (event.type === "tool" && event.name) {
            setActiveTools((prev) => (prev.includes(event.name!) ? prev : [...prev, event.name!]));
            updateAssistant(convId, assistantId, (m) => ({
              ...m,
              tools: [...(m.tools ?? []), { name: event.name!, args: {} }],
            }));
          } else if (event.type === "chart" && event.chart) {
            setStudioOpen(true);
            setStudioTab("charts");
            updateAssistant(convId, assistantId, (m) => ({
              ...m,
              charts: [...(m.charts ?? []), event.chart!],
            }));
          } else if (event.type === "done") {
            updateAssistant(convId, assistantId, (m) => ({
              ...m,
              content: event.reply || m.content,
              tools: event.tool_calls ?? m.tools,
              charts: event.charts?.length ? event.charts : m.charts,
              citations: event.citations ?? m.citations,
              streaming: false,
            }));
          } else if (event.type === "error") {
            updateAssistant(convId, assistantId, (m) => ({
              ...m,
              streaming: false,
              error:
                event.message ||
                (locale === "fr" ? "Erreur lors de l'analyse." : "Analysis error."),
            }));
          }
        },
        controller.signal,
      );
    } catch (err) {
      const normalized = normalizeChatError(err);
      if (normalized.code === "aborted") {
        updateAssistant(convId, assistantId, (m) => ({ ...m, streaming: false }));
      } else {
        updateAssistant(convId, assistantId, (m) => ({
          ...m,
          streaming: false,
          error:
            normalized.code === "rate_limited"
              ? locale === "fr"
                ? "Limite de requêtes atteinte. Patientez quelques secondes."
                : "Rate limit reached. Please wait a few seconds."
              : normalized.message ||
                (locale === "fr" ? "Impossible de joindre l'API." : "Unable to reach API."),
        }));
      }
    } finally {
      setIsStreaming(false);
      setActiveTools([]);
      abortRef.current = null;
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  };

  const downloadAnalysis = () => {
    if (!analysisText) return;
    downloadTextFile(analysisText, analysisFileName(activeConv?.title ?? ""));
  };

  const sidebarContent = (onNavigate?: () => void) => (
    <>
      <div className="flex h-16 shrink-0 items-center justify-between gap-3 px-4">
        <div className="group flex min-w-0 items-center gap-3">
          <span className="rounded-xl shadow-sm">
            <BrandMark size={34} className="rounded-xl" />
          </span>
          <div className="min-w-0 leading-none">
            <div className="text-[16px] font-bold tracking-tight text-[#0D0F12]">
              Open<span className="text-[#0047FF]">Data</span>Viz
            </div>
            <div className="font-mono-term mt-1 text-[10px] font-medium uppercase tracking-[0.08em] text-[#7A818E]">
              AFRICA INTELLIGENCE
            </div>
          </div>
        </div>
        {onNavigate ? (
          <button
            type="button"
            onClick={onNavigate}
            title={locale === "fr" ? "Fermer le menu" : "Close menu"}
            aria-label={locale === "fr" ? "Fermer le menu" : "Close menu"}
            className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-xl text-[#4A505C] transition-colors hover:bg-black/[0.05] hover:text-[#0D0F12] active:scale-95"
          >
            <IconClose />
          </button>
        ) : null}
      </div>

      <div className="px-3 pb-2 pt-1">
        <button
          type="button"
          onClick={() => {
            createConversation();
            onNavigate?.();
          }}
          className="flex w-full items-center justify-center gap-2 rounded-xl bg-[#0047FF] px-3.5 py-2.5 text-[13px] font-bold text-white shadow-sm shadow-[#0047FF]/25 transition-all duration-150 hover:bg-[#0039CC] hover:shadow-md hover:shadow-[#0047FF]/25 active:scale-[0.98]"
        >
          <IconPlus />
          {locale === "fr" ? "Nouvelle analyse" : "New analysis"}
        </button>
      </div>

      <div className="font-mono-term px-4 pb-1.5 pt-3 text-[10px] font-semibold uppercase tracking-[0.08em] text-[#7A818E]">
        {locale === "fr" ? "Historique des sessions" : "Session history"}
      </div>

      <nav
        aria-label={locale === "fr" ? "Conversations" : "Conversations"}
        className="chat-scroll flex-1 space-y-0.5 overflow-y-auto px-2 pb-2"
      >
        {conversations.map((c) => {
          const active = c.id === activeConv?.id;
          return (
            <div
              key={c.id}
              onClick={() => {
                setActiveId(c.id);
                onNavigate?.();
              }}
              className={`group flex cursor-pointer items-center justify-between gap-2 rounded-xl px-3 py-2.5 text-[13px] transition-all duration-150 sm:text-[12.5px] ${
                active
                  ? "bg-white font-semibold text-[#0D0F12] shadow-sm ring-1 ring-black/[0.05]"
                  : "text-[#4A505C] hover:bg-black/[0.04] hover:text-[#0D0F12]"
              }`}
            >
              <span className="truncate">
                <span
                  className={`mr-2 inline-block h-1.5 w-1.5 rounded-full align-middle ${
                    active ? "bg-[#0047FF]" : "bg-transparent"
                  }`}
                />
                {c.title}
              </span>
              <button
                type="button"
                onClick={(e) => deleteConversation(c.id, e)}
                className="rounded-md p-1 text-[#7A818E] opacity-100 transition-all hover:bg-[#C81E1E]/10 hover:text-[#C81E1E] focus-visible:opacity-100 md:opacity-0 md:group-hover:opacity-100"
                title={locale === "fr" ? "Supprimer" : "Delete"}
                aria-label={locale === "fr" ? "Supprimer la conversation" : "Delete conversation"}
              >
                <IconTrash />
              </button>
            </div>
          );
        })}
      </nav>

      {/* SYSTEM STATUS CARD */}
      <div className="m-3 shrink-0 rounded-2xl bg-white p-3.5 shadow-sm ring-1 ring-black/[0.05]">
        <div className="flex items-center justify-between">
          <span className="font-mono-term flex items-center gap-1.5 text-[10.5px] font-bold uppercase tracking-[0.06em] text-[#0D0F12]">
            <IconNodes className="text-[#0047FF]" />
            LangGraph
          </span>
          <span className="font-mono-term inline-flex items-center gap-1.5 rounded-full bg-[#00875A]/10 px-2 py-0.5 text-[9.5px] font-semibold uppercase tracking-wider text-[#00875A]">
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                healthState === "ok"
                  ? "bg-[#00875A]"
                  : healthState === "offline"
                    ? "bg-[#C81E1E]"
                    : "bg-[#B76E00] animate-blink"
              }`}
            />
            STATEGRAPH
          </span>
        </div>
        <div className="mt-3 grid grid-cols-2 gap-2">
          <div className="rounded-xl bg-[#F4F5F7] px-2.5 py-2">
            <div className="font-mono-term text-[15px] font-bold text-[#0D0F12]">54</div>
            <div className="font-mono-term text-[9.5px] uppercase tracking-wider text-[#7A818E]">
              {locale === "fr" ? "PAYS" : "COUNTRIES"}
            </div>
          </div>
          <div className="rounded-xl bg-[#F4F5F7] px-2.5 py-2">
            <div className="font-mono-term text-[15px] font-bold text-[#0D0F12]">124</div>
            <div className="font-mono-term text-[9.5px] uppercase tracking-wider text-[#7A818E]">
              {locale === "fr" ? "INDICATEURS" : "INDICATORS"}
            </div>
          </div>
        </div>
      </div>
    </>
  );

  const isEmpty = !activeConv || activeConv.messages.length === 0;

  return (
    <div className="relative flex h-screen w-full max-w-full overflow-hidden bg-[#F7F8FA] text-[#0D0F12] supports-[height:100dvh]:h-dvh">
      {/* LEFT SIDEBAR (desktop) */}
      <aside
        aria-label={locale === "fr" ? "Conversations et navigation" : "Conversations and navigation"}
        className="hidden w-[260px] shrink-0 flex-col border-r border-black/[0.06] bg-[#F7F8FA] md:flex"
      >
        {sidebarContent()}
      </aside>

      {/* MOBILE HISTORY DRAWER */}
      {sidebarOpen ? (
        <div className="fixed inset-0 z-50 md:hidden">
          <div
            className="absolute inset-0 bg-[#0D0F12]/40 backdrop-blur-[2px]"
            onClick={() => setSidebarOpen(false)}
            aria-hidden="true"
          />
          <aside
            id="mobile-sidebar"
            role="complementary"
            aria-label={
              locale === "fr" ? "Conversations et navigation" : "Conversations and navigation"
            }
            className="absolute inset-y-0 left-0 flex w-[86vw] max-w-[310px] flex-col border-r border-black/[0.06] bg-[#F7F8FA] shadow-2xl"
          >
            {sidebarContent(() => setSidebarOpen(false))}
          </aside>
        </div>
      ) : null}

      {/* CENTER CONVERSATION STAGE */}
      <main className="flex min-h-0 min-w-0 flex-1 flex-col bg-[#F7F8FA]">
        {/* TOPBAR */}
        <header className="flex h-14 shrink-0 items-center justify-between gap-2 border-b border-black/[0.05] bg-white/85 px-3 backdrop-blur-md sm:h-16 sm:gap-3 sm:px-5">
          <div className="flex min-w-0 flex-1 items-center gap-2 sm:gap-3">
            <button
              type="button"
              onClick={() => setSidebarOpen(true)}
              aria-label={locale === "fr" ? "Ouvrir le menu" : "Open menu"}
              aria-controls="mobile-sidebar"
              aria-expanded={sidebarOpen}
              className="-ml-1 inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-xl text-[#0D0F12] transition-colors hover:bg-black/[0.05] active:scale-95 md:hidden"
            >
              <IconMenu size={18} />
            </button>
            <div className="min-w-0">
              <div className="font-mono-term truncate text-[9px] font-semibold uppercase tracking-[0.07em] text-[#0047FF] sm:text-[10px] sm:tracking-[0.08em]">
                {locale === "fr"
                  ? "AGENT IA · OBSERVATOIRE ÉCONOMIQUE"
                  : "AI AGENT · ECONOMIC OBSERVATORY"}
              </div>
              <div className="truncate text-[13.5px] font-bold tracking-[-0.015em] text-[#0D0F12] sm:text-[14px]">
                {activeConv?.title ?? (locale === "fr" ? "Nouvelle analyse" : "New analysis")}
              </div>
            </div>
            <span className="font-mono-term hidden shrink-0 items-center gap-2 rounded-full bg-[#F4F5F7] px-3 py-1 text-[10.5px] font-medium uppercase tracking-wider text-[#4A505C] lg:inline-flex">
              <span
                className={`h-2 w-2 rounded-full ${
                  healthState === "ok"
                    ? "bg-[#00875A]"
                    : healthState === "offline"
                      ? "bg-[#C81E1E]"
                      : "bg-[#B76E00] animate-blink"
                }`}
              />
              {healthState === "ok"
                ? `DUCKDB · ${health?.total_facts ? (health.total_facts / 1000).toFixed(0) + "K OBS" : "READY"}`
                : healthState === "offline"
                  ? "API OFFLINE"
                  : "CONNECTING"}
            </span>
          </div>

          <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
            {/* Segmented FR / EN toggle */}
            <div className="flex rounded-full bg-[#F4F5F7] p-0.5">
              {(["fr", "en"] as const).map((lang) => (
                <button
                  key={lang}
                  type="button"
                  onClick={() => setLocale(lang)}
                  className={`font-mono-term inline-flex min-h-[32px] min-w-[34px] items-center justify-center rounded-full px-2 py-1 text-[10.5px] font-bold uppercase tracking-wider transition-all duration-150 sm:min-h-0 sm:min-w-0 sm:px-2.5 ${
                    locale === lang
                      ? "bg-white text-[#0D0F12] shadow-sm"
                      : "text-[#7A818E] hover:text-[#0D0F12]"
                  }`}
                >
                  {lang}
                </button>
              ))}
            </div>

            <button
              type="button"
              onClick={() => setStudioOpen((v) => !v)}
              className={`font-mono-term hidden items-center gap-1.5 rounded-full border px-3 py-1.5 text-[11px] font-bold uppercase tracking-wider transition-all duration-150 active:scale-95 xl:flex ${
                studioOpen
                  ? "border-[#0D0F12] bg-[#0D0F12] text-white shadow-sm"
                  : "border-black/10 bg-white text-[#4A505C] shadow-sm hover:bg-[#F4F5F7] hover:text-[#0D0F12]"
              }`}
            >
              <IconPanel />
              <span className="hidden sm:inline">Studio</span>
              {allCharts.length > 0 ? (
                <span className="ml-0.5 rounded-full bg-[#0047FF] px-1.5 py-0.5 text-[9.5px] leading-none text-white">
                  {allCharts.length}
                </span>
              ) : null}
            </button>
          </div>
        </header>

        {/* SCROLLABLE BODY */}
        <div ref={scrollRef} className="chat-scroll flex-1 overflow-y-auto px-3.5 py-5 sm:px-6 sm:py-6">
          <div className="mx-auto max-w-3xl">
            {isEmpty ? (
              <div className="flex min-h-[calc(100dvh-12rem)] flex-col justify-center py-4 sm:py-6">
                <div className="font-mono-term mb-4 inline-flex w-fit items-center gap-2 rounded-full bg-[#0047FF]/10 px-3 py-1 text-[9.5px] font-bold uppercase tracking-[0.07em] text-[#0047FF] sm:text-[10.5px] sm:tracking-[0.08em]">
                  <IconNodes />
                  {locale === "fr"
                    ? "LANGGRAPH · GEMINI · DUCKDB READ-ONLY"
                    : "LANGGRAPH · GEMINI · DUCKDB READ-ONLY"}
                </div>

                <h1 className="max-w-2xl text-[30px] font-bold leading-[1.06] tracking-[-0.03em] text-[#0D0F12] sm:text-[42px] sm:leading-[1.05] lg:text-[48px]">
                  {locale === "fr" ? (
                    <>
                      L&apos;intelligence économique africaine,{" "}
                      <span className="text-[#0047FF]">en clair.</span>
                    </>
                  ) : (
                    <>
                      African economic intelligence,{" "}
                      <span className="text-[#0047FF]">clarified.</span>
                    </>
                  )}
                </h1>

                <p className="mt-3.5 max-w-xl text-[14px] leading-[1.6] text-[#4A505C] sm:mt-4 sm:text-[14.5px]">
                  {locale === "fr"
                    ? "Interrogez 54 économies et 124 indicateurs vérifiés. L'agent combine SQL sécurisé, moteur analytique déterministe et graphiques interactifs."
                    : "Query 54 economies and 124 verified indicators. The agent combines guarded SQL, deterministic analytics, and interactive charts."}
                </p>

                {/* Soft suggestion cards */}
                <div className="mt-6 grid w-full grid-cols-1 gap-2.5 sm:mt-8 sm:grid-cols-2 sm:gap-3">
                  {SUGGESTIONS[locale].map((s) => (
                    <button
                      key={s.title}
                      type="button"
                      onClick={() => sendMessage(s.prompt)}
                      className="group flex flex-col justify-between rounded-2xl bg-white p-3.5 text-left shadow-[0_1px_2px_rgba(13,15,18,0.04)] ring-1 ring-black/[0.06] transition-all duration-200 hover:-translate-y-0.5 hover:shadow-lg hover:shadow-black/[0.05] hover:ring-[#0047FF]/25 active:translate-y-0 sm:p-4"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono-term rounded-full bg-[#F4F5F7] px-2 py-0.5 text-[9.5px] font-bold uppercase tracking-[0.08em] text-[#0047FF] sm:text-[10px]">
                          {s.code} / {s.tag}
                        </span>
                        <span className="flex h-6 w-6 items-center justify-center rounded-full bg-[#F4F5F7] text-[#7A818E] transition-all duration-200 group-hover:bg-[#0047FF] group-hover:text-white">
                          <IconArrowUpRight size={12} />
                        </span>
                      </div>
                      <div className="mt-2.5 text-[14px] font-bold tracking-[-0.015em] text-[#0D0F12] sm:mt-3 sm:text-[15px]">
                        {s.title}
                      </div>
                      <div className="mt-1 line-clamp-2 text-[12px] leading-[1.5] text-[#4A505C] sm:text-[12.5px]">
                        {s.prompt}
                      </div>
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <div className="space-y-6 pb-4 sm:space-y-7">
                <div className="flex flex-wrap items-center justify-between gap-2 px-0.5">
                  <span className="font-mono-term text-[10px] font-semibold uppercase tracking-[0.06em] text-[#7A818E]">
                    {locale === "fr"
                      ? `${activeConv.messages.length} message(s) · session isolée`
                      : `${activeConv.messages.length} message(s) · isolated session`}
                  </span>
                  <div className="flex items-center gap-0.5">
                    <CopyButton
                      text={analysisText}
                      title={locale === "fr" ? "Copier l'analyse complète" : "Copy full analysis"}
                      copiedTitle={locale === "fr" ? "Analyse copiée" : "Analysis copied"}
                      className="opacity-70 hover:opacity-100"
                    />
                    <button
                      type="button"
                      onClick={downloadAnalysis}
                      disabled={!analysisText}
                      title={
                        locale === "fr"
                          ? "Télécharger l'analyse en texte"
                          : "Download analysis as text"
                      }
                      aria-label={
                        locale === "fr"
                          ? "Télécharger l'analyse en texte"
                          : "Download analysis as text"
                      }
                      className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-[#5F6673] transition-all duration-150 hover:bg-black/[0.06] hover:text-[#0D0F12] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0047FF]/50 active:scale-90 disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      <IconExport size={14} />
                    </button>
                  </div>
                </div>

                {activeConv.messages.map((msg) => (
                  <div
                    key={msg.id}
                    className={msg.role === "user" ? "flex flex-col items-end" : "flex justify-start"}
                  >
                    {msg.role === "user" ? (
                      <div className="group flex max-w-[88%] flex-col items-end gap-1 sm:max-w-[82%]">
                        <div className="whitespace-pre-wrap break-words rounded-[20px] rounded-br-md bg-[#0047FF] px-4 py-2.5 text-[15px] font-medium leading-[1.5] text-white shadow-sm shadow-[#0047FF]/20 sm:rounded-3xl sm:rounded-br-lg sm:text-[14px] sm:leading-[1.55]">
                          {msg.content}
                        </div>
                        <CopyButton
                          text={msg.content}
                          title={locale === "fr" ? "Copier le message" : "Copy message"}
                          copiedTitle={locale === "fr" ? "Message copié" : "Message copied"}
                          className="opacity-70 sm:opacity-50 sm:group-hover:opacity-100"
                        />
                      </div>
                    ) : (
                      <div className="group flex w-full gap-3">
                        <div className="mt-0.5 hidden shrink-0 sm:block">
                          <span className="block rounded-xl shadow-sm">
                            <BrandMark size={28} className="rounded-xl" />
                          </span>
                        </div>
                        <div className="min-w-0 flex-1 space-y-2">
                          <div className="flex flex-wrap items-center gap-2 text-[12px] text-[#4A505C]">
                            <span className="block shrink-0 rounded-lg shadow-sm sm:hidden">
                              <BrandMark size={22} className="rounded-lg" />
                            </span>
                            <span className="font-bold tracking-tight text-[#0D0F12]">
                              Open<span className="text-[#0047FF]">Data</span>Viz Agent
                            </span>
                            <span className="font-mono-term inline-flex items-center gap-1 rounded-full bg-[#00875A]/10 px-2 py-0.5 text-[9.5px] font-semibold uppercase tracking-wider text-[#00875A]">
                              <IconShield size={11} />
                              {locale === "fr" ? "VÉRIFIÉ" : "GROUNDED"}
                            </span>
                          </div>

                          {msg.tools && msg.tools.length > 0 ? (
                            <div className="flex flex-wrap gap-1.5">
                              {msg.tools.map((t, i) => (
                                <span
                                  key={`${t.name}-${i}`}
                                  className="font-mono-term inline-flex items-center gap-1.5 rounded-full bg-black/[0.04] px-2.5 py-0.5 text-[10px] font-medium text-[#4A505C]"
                                >
                                  <IconTerminal size={11} className="text-[#0047FF]" />
                                  {t.name}
                                </span>
                              ))}
                            </div>
                          ) : null}

                          <div className="min-w-0">
                            {msg.content ? (
                              <MarkdownText content={msg.content} />
                            ) : msg.streaming ? (
                              <div className="font-mono-term flex items-center gap-2.5 py-1 text-[11.5px] uppercase tracking-wider text-[#4A505C]">
                                <span className="h-2 w-2 rounded-full bg-[#0047FF] animate-blink" />
                                {activeTools.length > 0
                                  ? `${locale === "fr" ? "EXÉCUTION" : "RUNNING"} ${activeTools[activeTools.length - 1]}`
                                  : locale === "fr"
                                    ? "LANGGRAPH EN COURS..."
                                    : "LANGGRAPH REASONING..."}
                              </div>
                            ) : null}

                            {msg.error ? (
                              <div className="mt-2 rounded-xl bg-[#C81E1E]/[0.08] px-3.5 py-2.5 text-[12.5px] font-medium text-[#C81E1E]">
                                {msg.error}
                              </div>
                            ) : null}
                          </div>

                          {msg.citations && msg.citations.length > 0 ? (
                            <div className="flex flex-wrap items-center gap-1.5 pt-1">
                              <span className="font-mono-term mr-1 text-[10px] font-bold uppercase tracking-[0.08em] text-[#7A818E]">
                                SOURCES
                              </span>
                              {msg.citations.map((c, idx) =>
                                c.url ? (
                                  <a
                                    key={idx}
                                    href={c.url}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    title={c.url}
                                    className="font-mono-term inline-flex items-center gap-1 rounded-full bg-white px-2.5 py-1 text-[10.5px] text-[#4A505C] ring-1 ring-black/[0.06] transition-all duration-150 hover:text-[#0047FF] hover:ring-[#0047FF]/30"
                                  >
                                    {c.label}
                                    <IconArrowUpRight size={10} />
                                  </a>
                                ) : (
                                  <span
                                    key={idx}
                                    className="font-mono-term rounded-full bg-white px-2.5 py-1 text-[10.5px] text-[#4A505C] ring-1 ring-black/[0.06]"
                                  >
                                    {c.label}
                                  </span>
                                ),
                              )}
                            </div>
                          ) : null}

                          {msg.content && !msg.streaming ? (
                            <div className="-ml-1.5 flex items-center gap-0.5 pt-0.5">
                              <CopyButton
                                text={msg.content}
                                title={locale === "fr" ? "Copier la réponse" : "Copy answer"}
                                copiedTitle={locale === "fr" ? "Réponse copiée" : "Answer copied"}
                                className="opacity-70 focus-visible:opacity-100 md:opacity-0 md:group-hover:opacity-100"
                              />
                              <button
                                type="button"
                                onClick={() =>
                                  downloadTextFile(
                                    msg.content,
                                    analysisFileName(activeConv.title).replace(
                                      /\.txt$/,
                                      "-reponse.txt",
                                    ),
                                  )
                                }
                                title={
                                  locale === "fr"
                                    ? "Télécharger la réponse en texte"
                                    : "Download answer as text"
                                }
                                aria-label={
                                  locale === "fr"
                                    ? "Télécharger la réponse en texte"
                                    : "Download answer as text"
                                }
                                className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-[#5F6673] opacity-70 transition-all duration-150 hover:bg-black/[0.06] hover:text-[#0D0F12] focus-visible:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0047FF]/50 active:scale-90 md:opacity-0 md:group-hover:opacity-100"
                              >
                                <IconExport size={14} />
                              </button>
                            </div>
                          ) : null}

                          {msg.charts && msg.charts.length > 0 ? (
                            <div className="grid grid-cols-1 gap-3 pt-2 xl:hidden">
                              {msg.charts.map((chart, ci) => (
                                <ObsidianChart key={ci} spec={chart} locale={locale} />
                              ))}
                            </div>
                          ) : null}
                        </div>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* COMMAND COMPOSER (docked above the mobile safe area) */}
        <div className="shrink-0 bg-gradient-to-t from-[#F7F8FA] via-[#F7F8FA] to-transparent px-3 pb-[max(0.85rem,env(safe-area-inset-bottom))] pt-2 sm:px-6 sm:pb-4">
          <div className="mx-auto max-w-3xl">
            <div className="flex items-end gap-1.5 rounded-[22px] bg-white p-1.5 pl-3.5 shadow-[0_8px_30px_rgba(13,15,18,0.08)] ring-1 ring-black/[0.08] transition-all duration-200 focus-within:ring-2 focus-within:ring-[#0047FF]/35 focus-within:shadow-[0_10px_36px_rgba(0,71,255,0.10)] sm:gap-2 sm:rounded-[26px] sm:pl-4">
              <textarea
                ref={inputRef}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={handleKeyDown}
                rows={1}
                aria-label={locale === "fr" ? "Votre question" : "Your question"}
                placeholder={
                  locale === "fr"
                    ? "Posez une question sur les données…"
                    : "Ask a question about the data…"
                }
                className="max-h-32 min-h-[44px] flex-1 resize-none overflow-y-hidden bg-transparent py-2.5 text-[16px] leading-[1.45] text-[#0D0F12] placeholder:text-[#7A818E] focus:outline-none sm:max-h-36 sm:text-[14px] sm:leading-[1.5]"
              />
              {isStreaming ? (
                <button
                  type="button"
                  onClick={() => abortRef.current?.abort()}
                  title={locale === "fr" ? "Arrêter" : "Stop"}
                  aria-label={locale === "fr" ? "Arrêter la génération" : "Stop generation"}
                  className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-[#C81E1E] text-white shadow-sm transition-all duration-150 hover:bg-[#a61818] active:scale-95 sm:h-10 sm:w-10"
                >
                  <IconStop />
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => sendMessage()}
                  disabled={!input.trim()}
                  title={locale === "fr" ? "Envoyer" : "Send"}
                  aria-label={locale === "fr" ? "Envoyer le message" : "Send message"}
                  className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-[#0047FF] text-white shadow-sm shadow-[#0047FF]/30 transition-all duration-150 hover:bg-[#0039CC] hover:shadow-md hover:shadow-[#0047FF]/30 active:scale-95 disabled:cursor-not-allowed disabled:bg-[#C9CED6] disabled:shadow-none sm:h-10 sm:w-10"
                >
                  <IconSend />
                </button>
              )}
            </div>
            <div className="font-mono-term mt-1.5 flex items-center justify-between gap-3 px-2 text-[9px] uppercase tracking-[0.04em] text-[#7A818E] sm:mt-2 sm:text-[10px]">
              <span className="truncate">
                {locale === "fr"
                  ? "OBSERVÉ · IMPUTÉ · PROJETÉ — SQL LECTURE SEULE"
                  : "OBSERVED · IMPUTED · PROJECTED — READ-ONLY SQL"}
              </span>
              <span className="hidden shrink-0 sm:inline">
                {locale === "fr" ? "ENTRÉE POUR ENVOYER" : "ENTER TO SEND"}
              </span>
            </div>
          </div>
        </div>
      </main>

      {/* RIGHT ANALYTICS STUDIO */}
      {studioOpen ? (
        <aside className="hidden w-[420px] shrink-0 flex-col border-l border-black/[0.06] bg-[#F7F8FA] xl:flex">
          <div className="flex h-16 shrink-0 items-center px-4">
            <div className="flex w-full rounded-full bg-white p-1 shadow-sm ring-1 ring-black/[0.05]">
              <button
                type="button"
                onClick={() => setStudioTab("charts")}
                className={`font-mono-term flex flex-1 items-center justify-center gap-1.5 rounded-full px-3 py-1.5 text-[10.5px] font-bold uppercase tracking-wider transition-all duration-150 ${
                  studioTab === "charts"
                    ? "bg-[#0D0F12] text-white shadow-sm"
                    : "text-[#4A505C] hover:bg-[#F4F5F7] hover:text-[#0D0F12]"
                }`}
              >
                <IconSparkGraph />
                {locale === "fr" ? "GRAPHIQUES" : "CHARTS"}
                {allCharts.length > 0 ? ` (${allCharts.length})` : ""}
              </button>
              <button
                type="button"
                onClick={() => setStudioTab("sources")}
                className={`font-mono-term flex flex-1 items-center justify-center gap-1.5 rounded-full px-3 py-1.5 text-[10.5px] font-bold uppercase tracking-wider transition-all duration-150 ${
                  studioTab === "sources"
                    ? "bg-[#0D0F12] text-white shadow-sm"
                    : "text-[#4A505C] hover:bg-[#F4F5F7] hover:text-[#0D0F12]"
                }`}
              >
                <IconLayers />
                SOURCES
                {allCitations.length > 0 ? ` (${allCitations.length})` : ""}
              </button>
            </div>
          </div>

          <div className="flex-1 space-y-4 overflow-y-auto px-4 pb-4 pt-1">
            {studioTab === "charts" ? (
              allCharts.length > 0 ? (
                allCharts.map((chart, idx) => (
                  <ObsidianChart key={`${chart.title}-${idx}`} spec={chart} locale={locale} />
                ))
              ) : (
                <div className="flex h-64 flex-col items-center justify-center rounded-2xl bg-white/70 px-6 text-center ring-1 ring-black/[0.05]">
                  <div className="mb-3 flex h-11 w-11 items-center justify-center rounded-2xl bg-[#0047FF]/10 text-[#0047FF]">
                    <IconSparkGraph size={19} />
                  </div>
                  <div className="text-[13px] font-bold text-[#0D0F12]">
                    {locale === "fr" ? "Aucune visualisation active" : "No active charts"}
                  </div>
                  <p className="mt-1 text-[12px] leading-[1.55] text-[#4A505C]">
                    {locale === "fr"
                      ? "Les graphiques ECharts générés par l'agent apparaîtront ici avec export CSV, PNG, SVG et plein écran."
                      : "ECharts generated by the agent will appear here with CSV, PNG, SVG export and fullscreen."}
                  </p>
                </div>
              )
            ) : allCitations.length > 0 ? (
              <div className="space-y-2">
                {allCitations.map((c, idx) => (
                  <div
                    key={idx}
                    className="flex items-start gap-2.5 rounded-2xl bg-white p-3.5 text-[12px] shadow-sm ring-1 ring-black/[0.05] transition-shadow hover:shadow-md"
                  >
                    <span className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-lg bg-[#00875A]/10 text-[#00875A]">
                      <IconShield size={13} />
                    </span>
                    <div className="min-w-0">
                      {c.url ? (
                        <a
                          href={c.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          title={c.url}
                          className="inline-flex items-center gap-1 font-semibold text-[#0D0F12] hover:text-[#0047FF]"
                        >
                          {c.label}
                          <IconArrowUpRight size={11} />
                        </a>
                      ) : (
                        <div className="font-semibold text-[#0D0F12]">{c.label}</div>
                      )}
                      {c.url ? (
                        <div className="mt-0.5 break-all text-[10.5px] text-[#4A505C]">
                          {c.url}
                        </div>
                      ) : null}
                      {c.kind ? (
                        <div className="font-mono-term mt-1 inline-block rounded-full bg-[#F4F5F7] px-2 py-0.5 text-[9.5px] uppercase tracking-wider text-[#7A818E]">
                          {c.kind}
                        </div>
                      ) : null}
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="flex h-48 items-center justify-center rounded-2xl bg-white/70 px-6 text-center text-[12px] leading-[1.55] text-[#4A505C] ring-1 ring-black/[0.05]">
                {locale === "fr"
                  ? "Les citations et métadonnées de qualité apparaîtront après la première réponse."
                  : "Citations and quality metadata will appear after the first answer."}
              </div>
            )}
          </div>
        </aside>
      ) : null}
    </div>
  );
}
