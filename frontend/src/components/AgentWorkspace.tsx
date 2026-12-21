"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import type { ChartSpec, Citation, Language, ToolCallLog } from "@/api/types";
import { fetchHealth, type HealthInfo, normalizeChatError, streamChat } from "@/api/client";
import {
  BrandMark,
  IconArrowUpRight,
  IconExport,
  IconLayers,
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
    const maxHeight = 144; // Tailwind max-h-36
    el.style.height = "auto";
    el.style.height = `${Math.max(44, Math.min(el.scrollHeight, maxHeight))}px`;
    el.style.overflowY = el.scrollHeight > maxHeight ? "auto" : "hidden";
  };

  useEffect(() => {
    resizeInput();
  }, [input]);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [activeConv?.messages, activeTools]);

  const createConversation = () => {
    if (isStreaming) abortRef.current?.abort();
    const next = makeConversation();
    next.title = locale === "fr" ? "Nouvelle analyse" : "New analysis";
    setConversations((prev) => [next, ...prev]);
    setActiveId(next.id);
    setInput("");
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
        },
        (event) => {
          if (event.type === "delta" && event.text) {
            updateAssistant(convId, assistantId, (m) => ({
              ...m,
              content: m.content + event.text,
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
    const blob = new Blob([analysisText], { type: "text/plain;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = analysisFileName(activeConv?.title ?? "");
    anchor.click();
    URL.revokeObjectURL(url);
  };

  const isEmpty = !activeConv || activeConv.messages.length === 0;

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-white text-[#0D0F12]">
      {/* LEFT SIDEBAR — Crisp Swiss Terminal */}
      <aside className="hidden w-[256px] shrink-0 flex-col border-r border-[#D8DCE3] bg-[#F4F5F7] md:flex">
        {/* LOGO LOCKUP — Exact match with opendataviz.onrender.com */}
        <div className="flex h-16 items-center gap-3 border-b border-[#D8DCE3] bg-white px-4">
          <div className="group flex min-w-0 items-center gap-3">
            <BrandMark size={32} />
            <div className="min-w-0 leading-none">
              <div className="text-[16px] font-bold tracking-tight text-[#0D0F12]">
                Open<span className="text-[#0047FF]">Data</span>Viz
              </div>
              <div className="font-mono-term mt-1 text-[10px] font-medium uppercase tracking-[0.08em] text-[#7A818E]">
                AFRICA INTELLIGENCE
              </div>
            </div>
          </div>
        </div>

        <div className="border-b border-[#D8DCE3] p-3">
          <button
            type="button"
            onClick={createConversation}
            className="btn-primary flex w-full items-center justify-center gap-2 px-3.5 py-2.5 text-[12.5px] font-bold tracking-[-0.01em]"
          >
            <IconPlus />
            {locale === "fr" ? "Nouvelle analyse" : "New analysis"}
          </button>
        </div>

        <div className="font-mono-term border-b border-[#D8DCE3] bg-white px-4 py-2 text-[10px] font-semibold uppercase tracking-[0.08em] text-[#7A818E]">
          {locale === "fr" ? "Historique des sessions" : "Session history"}
        </div>

        <nav className="flex-1 divide-y divide-[#D8DCE3] overflow-y-auto">
          {conversations.map((c) => {
            const active = c.id === activeConv?.id;
            return (
              <div
                key={c.id}
                onClick={() => setActiveId(c.id)}
                className={`group flex cursor-pointer items-center justify-between gap-2 px-4 py-2.5 text-[12.5px] transition-colors ${
                  active
                    ? "border-l-2 border-l-[#0047FF] bg-white font-semibold text-[#0047FF]"
                    : "text-[#4A505C] hover:bg-[#EBEDF0] hover:text-[#0D0F12]"
                }`}
              >
                <span className="truncate">{c.title}</span>
                <button
                  type="button"
                  onClick={(e) => deleteConversation(c.id, e)}
                  className="opacity-0 transition-opacity hover:text-[#C81E1E] group-hover:opacity-100"
                  title={locale === "fr" ? "Supprimer" : "Delete"}
                >
                  <IconTrash />
                </button>
              </div>
            );
          })}
        </nav>

        {/* SYSTEM STATUS BLOCK */}
        <div className="border-t border-[#D8DCE3] bg-white p-3.5">
          <div className="flex items-center justify-between">
            <span className="font-mono-term flex items-center gap-1.5 text-[10.5px] font-bold uppercase tracking-[0.06em] text-[#0D0F12]">
              <IconNodes className="text-[#0047FF]" />
              LangGraph
            </span>
            <span className="font-mono-term border border-[#00875A]/30 bg-[#00875A14] px-1.5 py-0.5 text-[9.5px] font-semibold uppercase tracking-wider text-[#00875A]">
              STATEGRAPH
            </span>
          </div>
          <div className="mt-3 grid grid-cols-2 border-t border-l border-[#D8DCE3]">
            <div className="border-r border-b border-[#D8DCE3] bg-[#F4F5F7] px-2.5 py-2">
              <div className="font-mono-term text-[14px] font-bold text-[#0D0F12]">54</div>
              <div className="font-mono-term text-[9.5px] uppercase tracking-wider text-[#7A818E]">
                {locale === "fr" ? "PAYS" : "COUNTRIES"}
              </div>
            </div>
            <div className="border-r border-b border-[#D8DCE3] bg-[#F4F5F7] px-2.5 py-2">
              <div className="font-mono-term text-[14px] font-bold text-[#0D0F12]">124</div>
              <div className="font-mono-term text-[9.5px] uppercase tracking-wider text-[#7A818E]">
                {locale === "fr" ? "INDICATEURS" : "INDICATORS"}
              </div>
            </div>
          </div>
        </div>
      </aside>

      {/* CENTER CONVERSATION STAGE */}
      <main className="flex min-w-0 flex-1 flex-col bg-white">
        {/* TOPBAR */}
        <header className="flex h-16 shrink-0 items-center justify-between border-b border-[#D8DCE3] bg-white px-5">
          <div className="flex min-w-0 items-center gap-3">
            <div className="md:hidden">
              <BrandMark size={28} />
            </div>
            <div className="min-w-0">
              <div className="font-mono-term text-[10px] font-semibold uppercase tracking-[0.08em] text-[#0047FF]">
                {locale === "fr"
                  ? "AGENT IA · OBSERVATOIRE ÉCONOMIQUE"
                  : "AI AGENT · ECONOMIC OBSERVATORY"}
              </div>
              <div className="truncate text-[14px] font-bold tracking-[-0.015em] text-[#0D0F12]">
                {activeConv?.title ?? (locale === "fr" ? "Nouvelle analyse" : "New analysis")}
              </div>
            </div>
            <span className="font-mono-term hidden items-center gap-2 border border-[#D8DCE3] bg-[#F4F5F7] px-2.5 py-1 text-[10.5px] font-medium uppercase tracking-wider text-[#4A505C] sm:inline-flex">
              <span
                className={`h-2 w-2 ${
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

          <div className="flex items-center gap-2">
            {/* Segmented FR / EN toggle */}
            <div className="flex border border-[#D8DCE3]">
              {(["fr", "en"] as const).map((lang) => (
                <button
                  key={lang}
                  type="button"
                  onClick={() => setLocale(lang)}
                  className={`font-mono-term px-2.5 py-1.5 text-[10.5px] font-bold uppercase tracking-wider transition-colors ${
                    locale === lang
                      ? "bg-[#0D0F12] text-white"
                      : "bg-white text-[#4A505C] hover:bg-[#F4F5F7]"
                  }`}
                >
                  {lang}
                </button>
              ))}
            </div>

            <button
              type="button"
              onClick={() => setStudioOpen((v) => !v)}
              className={`font-mono-term flex items-center gap-1.5 px-3 py-1.5 text-[11px] font-bold uppercase tracking-wider transition-colors ${
                studioOpen ? "btn-ink" : "btn-outline-strong"
              }`}
            >
              <IconPanel />
              <span className="hidden sm:inline">Studio</span>
              {allCharts.length > 0 ? (
                <span className="ml-0.5 bg-[#0047FF] px-1.5 py-0.5 text-[9.5px] text-white">
                  {allCharts.length}
                </span>
              ) : null}
            </button>
          </div>
        </header>

        {/* SCROLLABLE BODY */}
        <div ref={scrollRef} className="flex-1 overflow-y-auto px-5 py-6">
          <div className="mx-auto max-w-3xl">
            {isEmpty ? (
              <div className="flex min-h-[calc(100vh-230px)] flex-col justify-center py-6">
                <div className="font-mono-term mb-4 inline-flex w-fit items-center gap-2 border border-[#0047FF]/30 bg-[#0047FF14] px-3 py-1 text-[10.5px] font-bold uppercase tracking-[0.08em] text-[#0047FF]">
                  <IconNodes />
                  {locale === "fr"
                    ? "LANGGRAPH · GEMINI · DUCKDB READ-ONLY"
                    : "LANGGRAPH · GEMINI · DUCKDB READ-ONLY"}
                </div>

                <h1 className="max-w-2xl text-[34px] font-bold leading-[1.03] tracking-[-0.03em] text-[#0D0F12] sm:text-[48px]">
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

                <p className="mt-4 max-w-xl text-[14.5px] leading-[1.6] text-[#4A505C]">
                  {locale === "fr"
                    ? "Interrogez 54 économies et 124 indicateurs vérifiés. L'agent combine SQL sécurisé, moteur analytique déterministe et graphiques interactifs."
                    : "Query 54 economies and 124 verified indicators. The agent combines guarded SQL, deterministic analytics, and interactive charts."}
                </p>

                {/* Crisp 2x2 hairline terminal grid */}
                <div className="mt-8 grid w-full grid-cols-1 border-t border-l border-[#D8DCE3] sm:grid-cols-2">
                  {SUGGESTIONS[locale].map((s) => (
                    <button
                      key={s.title}
                      type="button"
                      onClick={() => sendMessage(s.prompt)}
                      className="group flex flex-col justify-between border-r border-b border-[#D8DCE3] bg-white p-4 text-left transition-colors hover:bg-[#F4F5F7]"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono-term text-[10px] font-bold uppercase tracking-[0.08em] text-[#0047FF]">
                          {s.code} / {s.tag}
                        </span>
                        <IconArrowUpRight className="text-[#7A818E] transition-colors group-hover:text-[#0047FF]" />
                      </div>
                      <div className="mt-2.5 text-[15px] font-bold tracking-[-0.015em] text-[#0D0F12]">
                        {s.title}
                      </div>
                      <div className="mt-1 line-clamp-2 text-[12.5px] leading-[1.5] text-[#4A505C]">
                        {s.prompt}
                      </div>
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <div className="space-y-6 pb-4">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#D8DCE3] pb-2">
                  <span className="font-mono-term text-[10px] font-semibold uppercase tracking-[0.06em] text-[#7A818E]">
                    {locale === "fr"
                      ? `${activeConv.messages.length} message(s) · session isolée`
                      : `${activeConv.messages.length} message(s) · isolated session`}
                  </span>
                  <div className="flex items-center gap-1.5">
                    <CopyButton
                      text={analysisText}
                      label={locale === "fr" ? "Copier l'analyse" : "Copy analysis"}
                      copiedLabel={locale === "fr" ? "Analyse copiée" : "Analysis copied"}
                      className="font-mono-term inline-flex items-center gap-1.5 border border-[#D8DCE3] bg-white px-2 py-1 text-[10px] font-semibold uppercase tracking-wider text-[#4A505C] transition-colors hover:border-[#0D0F12] hover:text-[#0D0F12]"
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
                      className="font-mono-term inline-flex items-center gap-1.5 border border-[#D8DCE3] bg-white px-2 py-1 text-[10px] font-semibold uppercase tracking-wider text-[#4A505C] transition-colors hover:border-[#0D0F12] hover:text-[#0D0F12] disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      <IconExport />
                      {locale === "fr" ? "TXT" : "TXT"}
                    </button>
                  </div>
                </div>

                {activeConv.messages.map((msg) => (
                  <div
                    key={msg.id}
                    className={msg.role === "user" ? "flex justify-end" : "flex justify-start"}
                  >
                    {msg.role === "user" ? (
                      <div className="max-w-[82%] border border-[#0D0F12] bg-[#0D0F12] px-4 py-3 text-[14px] font-medium leading-[1.55] text-white">
                        <div>{msg.content}</div>
                        <div className="mt-2 flex justify-end border-t border-white/15 pt-1.5">
                          <CopyButton
                            text={msg.content}
                            label={locale === "fr" ? "Copier" : "Copy"}
                            copiedLabel={locale === "fr" ? "Copié" : "Copied"}
                            className="font-mono-term inline-flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wider text-white/70 transition-colors hover:text-white"
                          />
                        </div>
                      </div>
                    ) : (
                      <div className="w-full space-y-2">
                        <div className="flex items-center gap-2 text-[11px] text-[#4A505C]">
                          <BrandMark size={20} />
                          <span className="font-bold tracking-tight text-[#0D0F12]">
                            Open<span className="text-[#0047FF]">Data</span>Viz Agent
                          </span>
                          <span className="text-[#D8DCE3]">/</span>
                          <span className="font-mono-term inline-flex items-center gap-1 border border-[#00875A]/30 bg-[#00875A14] px-1.5 py-0.5 text-[9.5px] font-semibold uppercase tracking-wider text-[#00875A]">
                            <IconShield />
                            {locale === "fr" ? "VÉRIFIÉ" : "GROUNDED"}
                          </span>
                        </div>

                        {msg.tools && msg.tools.length > 0 ? (
                          <div className="flex flex-wrap gap-1.5">
                            {msg.tools.map((t, i) => (
                              <span
                                key={`${t.name}-${i}`}
                                className="font-mono-term inline-flex items-center gap-1.5 border border-[#D8DCE3] bg-[#F4F5F7] px-2 py-0.5 text-[10px] font-medium text-[#4A505C]"
                              >
                                <IconTerminal className="text-[#0047FF]" />
                                {t.name}
                              </span>
                            ))}
                          </div>
                        ) : null}

                        <div className="border border-[#D8DCE3] bg-white px-5 py-4">
                          {msg.content ? (
                            <MarkdownText content={msg.content} />
                          ) : msg.streaming ? (
                            <div className="font-mono-term flex items-center gap-2.5 py-1 text-[11.5px] uppercase tracking-wider text-[#4A505C]">
                              <span className="h-2 w-2 bg-[#0047FF] animate-blink" />
                              {activeTools.length > 0
                                ? `${locale === "fr" ? "EXÉCUTION" : "RUNNING"} ${activeTools[activeTools.length - 1]}`
                                : locale === "fr"
                                  ? "LANGGRAPH EN COURS..."
                                  : "LANGGRAPH REASONING..."}
                            </div>
                          ) : null}

                          {msg.error ? (
                            <div className="mt-2 border border-[#C81E1E]/30 bg-[#C81E1E14] px-3.5 py-2.5 text-[12.5px] font-medium text-[#C81E1E]">
                              {msg.error}
                            </div>
                          ) : null}

                          {msg.citations && msg.citations.length > 0 ? (
                            <div className="mt-4 flex flex-wrap items-center gap-1.5 border-t border-[#D8DCE3] pt-3">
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
                                    className="font-mono-term inline-flex items-center gap-1 border border-[#D8DCE3] bg-[#F4F5F7] px-2 py-0.5 text-[10px] text-[#4A505C] transition-colors hover:border-[#0047FF] hover:text-[#0047FF]"
                                  >
                                    {c.label}
                                    <IconArrowUpRight size={10} />
                                  </a>
                                ) : (
                                  <span
                                    key={idx}
                                    className="font-mono-term border border-[#D8DCE3] bg-[#F4F5F7] px-2 py-0.5 text-[10px] text-[#4A505C]"
                                  >
                                    {c.label}
                                  </span>
                                ),
                              )}
                            </div>
                          ) : null}

                          {msg.content && !msg.streaming ? (
                            <div className="mt-3 flex items-center justify-end gap-2 border-t border-[#D8DCE3] pt-2">
                              <CopyButton
                                text={msg.content}
                                label={locale === "fr" ? "Copier la réponse" : "Copy answer"}
                                copiedLabel={locale === "fr" ? "Réponse copiée" : "Answer copied"}
                                className="font-mono-term inline-flex items-center gap-1.5 border border-[#D8DCE3] bg-white px-2 py-1 text-[10px] font-semibold uppercase tracking-wider text-[#4A505C] transition-colors hover:border-[#0D0F12] hover:text-[#0D0F12]"
                              />
                            </div>
                          ) : null}
                        </div>

                        {msg.charts && msg.charts.length > 0 ? (
                          <div className="grid grid-cols-1 gap-3 pt-1 xl:hidden">
                            {msg.charts.map((chart, ci) => (
                              <ObsidianChart key={ci} spec={chart} locale={locale} />
                            ))}
                          </div>
                        ) : null}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* COMMAND COMPOSER — Sharp Terminal Input Bar */}
        <div className="shrink-0 border-t border-[#D8DCE3] bg-[#F4F5F7] px-5 py-3.5">
          <div className="mx-auto max-w-3xl">
            <div className="flex items-end border border-[#0D0F12] bg-white">
              <textarea
                ref={inputRef}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={handleKeyDown}
                rows={1}
                placeholder={
                  locale === "fr"
                    ? "Posez une question économique, demandez une comparaison ou un graphique..."
                    : "Ask an economic question, request a comparison or chart..."
                }
                className="max-h-36 min-h-[44px] flex-1 resize-none overflow-y-hidden bg-transparent px-3.5 py-2.5 text-[14px] leading-[1.5] text-[#0D0F12] placeholder:text-[#7A818E] focus:outline-none"
              />
              {isStreaming ? (
                <button
                  type="button"
                  onClick={() => abortRef.current?.abort()}
                  title={locale === "fr" ? "Arrêter" : "Stop"}
                  className="flex h-[44px] w-[44px] shrink-0 items-center justify-center border-l border-[#0D0F12] bg-[#C81E1E] text-white transition-colors hover:bg-[#a61818]"
                >
                  <IconStop />
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => sendMessage()}
                  disabled={!input.trim()}
                  title={locale === "fr" ? "Envoyer" : "Send"}
                  className="btn-primary flex h-[44px] shrink-0 items-center justify-center gap-1.5 px-4 text-[12px] font-bold uppercase tracking-wider"
                >
                  <span className="font-mono-term hidden sm:inline">
                    {locale === "fr" ? "ENVOYER" : "SEND"}
                  </span>
                  <IconSend />
                </button>
              )}
            </div>
            <div className="font-mono-term mt-2 flex items-center justify-between text-[10px] uppercase tracking-[0.04em] text-[#7A818E]">
              <span>
                {locale === "fr"
                  ? "OBSERVÉ · IMPUTÉ · PROJETÉ — SQLGLOT LECTURE SEULE"
                  : "OBSERVED · IMPUTED · PROJECTED — READ-ONLY SQLGLOT"}
              </span>
              <span>{locale === "fr" ? "ENTRÉE POUR ENVOYER" : "ENTER TO SEND"}</span>
            </div>
          </div>
        </div>
      </main>

      {/* RIGHT ANALYTICS STUDIO */}
      {studioOpen ? (
        <aside className="hidden w-[420px] shrink-0 flex-col border-l border-[#D8DCE3] bg-[#F4F5F7] xl:flex">
          <div className="flex h-16 shrink-0 items-center border-b border-[#D8DCE3] bg-white px-4">
            <div className="flex w-full border border-[#D8DCE3]">
              <button
                type="button"
                onClick={() => setStudioTab("charts")}
                className={`font-mono-term flex flex-1 items-center justify-center gap-1.5 px-3 py-2 text-[10.5px] font-bold uppercase tracking-wider transition-colors ${
                  studioTab === "charts"
                    ? "bg-[#0D0F12] text-white"
                    : "bg-white text-[#4A505C] hover:bg-[#F4F5F7]"
                }`}
              >
                <IconSparkGraph />
                {locale === "fr" ? "GRAPHIQUES" : "CHARTS"}
                {allCharts.length > 0 ? ` (${allCharts.length})` : ""}
              </button>
              <button
                type="button"
                onClick={() => setStudioTab("sources")}
                className={`font-mono-term flex flex-1 items-center justify-center gap-1.5 border-l border-[#D8DCE3] px-3 py-2 text-[10.5px] font-bold uppercase tracking-wider transition-colors ${
                  studioTab === "sources"
                    ? "bg-[#0D0F12] text-white"
                    : "bg-white text-[#4A505C] hover:bg-[#F4F5F7]"
                }`}
              >
                <IconLayers />
                SOURCES
                {allCitations.length > 0 ? ` (${allCitations.length})` : ""}
              </button>
            </div>
          </div>

          <div className="flex-1 space-y-3 overflow-y-auto p-4">
            {studioTab === "charts" ? (
              allCharts.length > 0 ? (
                allCharts.map((chart, idx) => (
                  <ObsidianChart key={`${chart.title}-${idx}`} spec={chart} locale={locale} />
                ))
              ) : (
                <div className="flex h-64 flex-col items-center justify-center border border-[#D8DCE3] bg-white px-6 text-center">
                  <div className="mb-3 flex h-10 w-10 items-center justify-center border border-[#0047FF]/30 bg-[#0047FF14] text-[#0047FF]">
                    <IconSparkGraph size={18} />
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
              <div className="divide-y divide-[#D8DCE3] border border-[#D8DCE3] bg-white">
                {allCitations.map((c, idx) => (
                  <div key={idx} className="flex items-start gap-2.5 p-3 text-[12px]">
                    <IconShield className="mt-0.5 shrink-0 text-[#00875A]" />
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
                        <div className="font-mono-term mt-0.5 text-[10px] uppercase tracking-wider text-[#7A818E]">
                          {c.kind}
                        </div>
                      ) : null}
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="flex h-48 items-center justify-center border border-[#D8DCE3] bg-white px-6 text-center text-[12px] text-[#4A505C]">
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
