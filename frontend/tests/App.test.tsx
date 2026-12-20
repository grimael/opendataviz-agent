import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "../src/App";
import type { ChartSpec, StreamEvent } from "../src/api/types";

vi.mock("../src/components/EChart", () => ({
  EChart: ({ spec }: { spec: ChartSpec }) => (
    <div role="img" aria-label={`rendered-chart:${spec.kind}:${spec.title}`} />
  ),
}));

const health = {
  status: "ok",
  database: "ok",
  llm_configured: true,
  total_facts: 1240,
};

const barChart: ChartSpec = {
  schema_version: "1",
  kind: "bar",
  title: "PIB par pays en 2022",
  subtitle: "Milliards USD",
  unit: "USD",
  source: "World Bank",
  status: "observed",
  period: "2022",
  labels: ["Ghana", "Kenya"],
  series: [{ label: "PIB", data: [70.4, 113.4] }],
  countries: ["Ghana", "Kenya"],
};

const kpiChart: ChartSpec = {
  schema_version: "1",
  kind: "kpi",
  title: "Inflation 2022",
  source: "World Bank",
  status: "mixed",
  kpis: [
    { label: "Ghana", value: 31.9, unit: "%", delta_pct: 2.4, year: 2022, status: "observed" },
    { label: "Kenya", value: 7.6, unit: "%", delta_pct: -0.5, year: 2022, status: "imputed" },
  ],
};

const tableChart: ChartSpec = {
  schema_version: "1",
  kind: "table",
  title: "Classement PIB",
  source: "World Bank",
  status: "observed",
  columns: [
    { key: "country", label: "Pays" },
    { key: "gdp", label: "PIB", unit: "USD", align: "right" },
  ],
  rows: [
    { country: "Nigeria", gdp: 477000 },
    { country: "Afrique du Sud", gdp: null },
  ],
};

const choroplethChart: ChartSpec = {
  schema_version: "1",
  kind: "choropleth",
  title: "PIB en Afrique",
  unit: "USD",
  source: "World Bank",
  status: "observed",
  regions: [
    { iso3: "GHA", label: "Ghana", value: 70.4 },
    { iso3: "ZZZ", label: "Pays sans géométrie", value: null },
  ],
  y_min: 20,
  truncate_axes: true,
};

function sseBody(events: StreamEvent[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (const event of events) {
        controller.enqueue(encoder.encode(`data: ${JSON.stringify(event)}\n\n`));
      }
      controller.close();
    },
  });
}

function sseResponse(events: StreamEvent[]): Response {
  return new Response(sseBody(events), {
    status: 200,
    headers: { "Content-Type": "text/event-stream" },
  });
}

interface FetchPlan {
  healthResponse?: () => Response;
  streamResponses?: Array<() => Response | Promise<Response>>;
}

function installFetch(plan: FetchPlan = {}) {
  const streamBodies: Array<Record<string, unknown>> = [];
  let streamIndex = 0;
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (url.endsWith("/health")) {
      if (plan.healthResponse) return plan.healthResponse();
      return new Response(JSON.stringify(health), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }
    if (url.endsWith("/agent/chat/stream")) {
      streamBodies.push(JSON.parse(String(init?.body ?? "{}")));
      const next = plan.streamResponses?.[streamIndex] ?? plan.streamResponses?.[streamIndex];
      streamIndex += 1;
      if (!next) {
        return new Response("no plan", { status: 500 });
      }
      return next();
    }
    return new Response("not found", { status: 404 });
  });
  vi.stubGlobal("fetch", fetchMock);
  return { fetchMock, streamBodies };
}

function donePayload(overrides: Partial<Record<string, unknown>> = {}) {
  return {
    type: "done" as const,
    reply: "Réponse complète.",
    tool_calls: [{ name: "query_indicator", args: {} }],
    citations: [{ label: "World Bank — WDI", kind: "dataset", url: "https://data.worldbank.org" }],
    charts: [],
    conversation_id: "server-conv-1",
    warnings: [],
    ...overrides,
  };
}

beforeEach(() => {
  vi.spyOn(window, "confirm").mockReturnValue(true);
  window.localStorage.setItem(
    "odv.agent.settings.v1",
    JSON.stringify({ language: "fr", theme: "light" }),
  );
  document.title = "OpenDataViz Agent";
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("App — conversation flow", () => {
  it("shows the empty state, suggestions and API health", async () => {
    installFetch();
    render(<App />);
    expect(
      screen.getByRole("heading", { name: "Posez une question sur les données africaines" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Classe les pays africains par PIB en 2022" }),
    ).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("API en ligne")).toBeInTheDocument());
  });

  it("streams a question into an answer, charts, citations and analytics", async () => {
    const { streamBodies } = installFetch({
      streamResponses: [
        () =>
          sseResponse([
            { type: "delta", text: "Le " },
            { type: "delta", text: "**Ghana** arrive en tête." },
            { type: "tool", name: "query_indicator" },
            { type: "heartbeat" },
            {
              type: "chart",
              chart: barChart,
            },
            { type: "chart", chart: kpiChart },
            {
              type: "chart",
              chart: tableChart,
            },
            donePayload({
              reply: "Le **Ghana** arrive en tête.",
              charts: [barChart, kpiChart, tableChart],
              warnings: ["Données projetées pour 2024."],
            }),
          ]),
      ],
    });
    const user = userEvent.setup();
    render(<App />);

    const input = screen.getByLabelText("Votre question");
    await user.type(input, "Classe les pays par PIB");
    await user.click(screen.getByRole("button", { name: /Envoyer/ }));

    await waitFor(() =>
      expect(screen.getByText("Ghana", { selector: "strong" })).toBeInTheDocument(),
    );
    expect(await screen.findByText("World Bank — WDI")).toBeInTheDocument();
    expect(screen.getByText("Données projetées pour 2024.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Voir 3 graphique\(s\)/ })).toBeInTheDocument();

    // Request payload carries the user message and an empty history for a new conversation.
    expect(streamBodies[0]).toEqual({ message: "Classe les pays par PIB", history: [] });

    // The conversation is listed with a derived title.
    const nav = screen.getByRole("navigation", { name: "Conversations" });
    expect(within(nav).getByText("Classe les pays par PIB")).toBeInTheDocument();

    // Open the charts panel: all three chart kinds render through the mocked ECharts slot,
    // KPI cards and the data table.
    await user.click(screen.getByRole("button", { name: /Voir 3 graphique\(s\)/ }));
    const panel = screen.getByRole("complementary", { name: "Graphiques et analyse" });
    expect(within(panel).getByRole("img", { name: /rendered-chart:bar:PIB par pays/ })).toBeInTheDocument();
    expect(within(panel).getByText("31,9 %")).toBeInTheDocument();
    expect(within(panel).getByText("+2,4 %")).toBeInTheDocument();
    expect(within(panel).getByText("Nigeria")).toBeInTheDocument();
    expect(within(panel).getByRole("columnheader", { name: /PIB/ })).toBeInTheDocument();

    // Status badges and flags (mixed status on the KPI chart).
    expect(within(panel).getAllByText("Mixte (observé + imputé)").length).toBeGreaterThan(0);
    expect(within(panel).getByText("Données incomplètes ou imputées : voir les statuts.")).toBeInTheDocument();

    // Analytics tab shows sources, tools, warnings and chart statuses.
    await user.click(within(panel).getByRole("tab", { name: "Analyse" }));
    const analytics = within(panel).getByRole("tabpanel");
    expect(within(analytics).getByText("World Bank — WDI")).toBeInTheDocument();
    expect(within(analytics).getByText("query_indicator")).toBeInTheDocument();
    expect(within(analytics).getByText("Données projetées pour 2024.")).toBeInTheDocument();
    expect(within(analytics).getAllByText("PIB par pays en 2022").length).toBeGreaterThan(0);

    // Pin a chart and find it in the pinned section (and after reload via localStorage).
    await user.click(within(panel).getByRole("tab", { name: /^Graphiques/ }));
    const pinButtons = within(panel).getAllByRole("button", { name: "Épingler" });
    await user.click(pinButtons[0]);
    expect(within(panel).getByRole("heading", { name: "Graphiques épinglés" })).toBeInTheDocument();
    expect(within(panel).getAllByRole("button", { name: "Désépingler" }).length).toBeGreaterThan(0);
    const stored = JSON.parse(window.localStorage.getItem("odv.agent.pins.v1") ?? "[]");
    expect(stored).toHaveLength(1);
  });

  it("sends bounded history on the next turn and supports retry after a server error", async () => {
    const { streamBodies } = installFetch({
      streamResponses: [
        () =>
          sseResponse([
            { type: "delta", text: "Première réponse." },
            donePayload({ reply: "Première réponse." }),
          ]),
        () =>
          new Response(
            JSON.stringify({
              detail: { code: "llm_provider_error", message: "provider down", request_id: "req-42" },
            }),
            { status: 502, headers: { "Content-Type": "application/json" } },
          ),
        () =>
          sseResponse([
            { type: "delta", text: "Deuxième réponse." },
            donePayload({ reply: "Deuxième réponse.", conversation_id: "server-conv-1" }),
          ]),
      ],
    });
    const user = userEvent.setup();
    render(<App />);
    const input = screen.getByLabelText("Votre question");

    await user.type(input, "Première question");
    await user.keyboard("{Enter}");
    await waitFor(() => expect(screen.getByText("Première réponse.")).toBeInTheDocument());

    await user.type(input, "Deuxième question");
    await user.keyboard("{Enter}");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("La demande n'a pas abouti");
    expect(alert).toHaveTextContent("Référence : req-42");
    // The request reused the server conversation id and included prior turns.
    expect(streamBodies[1]).toEqual({
      message: "Deuxième question",
      history: [
        { role: "user", content: "Première question" },
        { role: "assistant", content: "Première réponse." },
      ],
      conversation_id: "server-conv-1",
    });

    await user.click(within(alert).getByRole("button", { name: "Réessayer" }));
    await waitFor(() => expect(screen.getByText("Deuxième réponse.")).toBeInTheDocument());
    expect(streamBodies[2]).toEqual({
      message: "Deuxième question",
      history: [
        { role: "user", content: "Première question" },
        { role: "assistant", content: "Première réponse." },
      ],
      conversation_id: "server-conv-1",
    });
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows a rate-limit notice with countdown and disables retry", async () => {
    installFetch({
      streamResponses: [
        () =>
          new Response(
            JSON.stringify({ detail: { code: "rate_limited", message: "limit", request_id: "req-9" } }),
            {
              status: 429,
              headers: { "Content-Type": "application/json", "Retry-After": "30" },
            },
          ),
      ],
    });
    const user = userEvent.setup();
    render(<App />);
    await user.type(screen.getByLabelText("Votre question"), "Bonjour");
    await user.keyboard("{Enter}");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Trop de requêtes");
    expect(alert).toHaveTextContent("Réessayez dans 30 secondes.");
    expect(within(alert).getByRole("button", { name: "Réessayer" })).toBeDisabled();
  });

  it("stops a streaming answer and marks it as interrupted", async () => {
    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).endsWith("/health")) {
        return Promise.resolve(
          new Response(JSON.stringify(health), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      const encoder = new TextEncoder();
      const body = new ReadableStream<Uint8Array>({
        start(controller) {
          controller.enqueue(
            encoder.encode('data: {"type":"delta","text":"Réponse partielle"}\n\n'),
          );
          init?.signal?.addEventListener("abort", () => {
            try {
              controller.error(new DOMException("Aborted", "AbortError"));
            } catch {
              // already closed
            }
          });
        },
      });
      return Promise.resolve(
        new Response(body, { status: 200, headers: { "Content-Type": "text/event-stream" } }),
      );
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    render(<App />);
    await user.type(screen.getByLabelText("Votre question"), "Question longue");
    await user.keyboard("{Enter}");
    await waitFor(() => expect(screen.getByText("Réponse partielle")).toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: /Arrêter/ }));
    await waitFor(() => expect(screen.getByText("Réponse interrompue.")).toBeInTheDocument());
    expect(screen.getByRole("button", { name: /Envoyer/ })).toBeInTheDocument();
    // The partial answer is kept and no error notice is shown for a user abort.
    expect(screen.getByText("Réponse partielle")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("updates language and theme from settings and persists them", async () => {
    installFetch();
    const user = userEvent.setup();
    render(<App />);
    await user.click(screen.getByRole("button", { name: "Paramètres" }));
    const dialog = screen.getByRole("dialog", { name: "Paramètres" });
    await user.click(within(dialog).getByRole("radio", { name: "Sombre" }));
    await user.click(within(dialog).getByRole("radio", { name: "English" }));

    expect(document.documentElement.lang).toBe("en");
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(screen.getByRole("button", { name: "Settings" })).toBeInTheDocument();
    expect(JSON.parse(window.localStorage.getItem("odv.agent.settings.v1") ?? "{}")).toEqual({
      language: "en",
      theme: "dark",
    });

    // Escape closes the dialog and restores focus to the trigger.
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Settings" })).toHaveFocus();

    // Topbar quick toggle flips the theme back to light.
    await user.click(screen.getByRole("button", { name: "Toggle light/dark theme" }));
    expect(document.documentElement.dataset.theme).toBe("light");
  });

  it("creates, switches and deletes persistent conversations", async () => {
    installFetch({
      streamResponses: [
        () =>
          sseResponse([
            { type: "delta", text: "Alpha" },
            donePayload({ reply: "Alpha" }),
          ]),
        () =>
          sseResponse([
            { type: "delta", text: "Beta" },
            donePayload({ reply: "Beta" }),
          ]),
      ],
    });
    const user = userEvent.setup();
    render(<App />);
    const input = screen.getByLabelText("Votre question");

    await user.type(input, "Premier sujet");
    await user.keyboard("{Enter}");
    await waitFor(() => expect(screen.getByText("Alpha")).toBeInTheDocument());

    await user.click(screen.getByRole("button", { name: /Nouvelle conversation/ }));
    expect(screen.getByRole("heading", { name: "Nouvelle conversation" })).toBeInTheDocument();
    await user.type(input, "Deuxième sujet");
    await user.keyboard("{Enter}");
    await waitFor(() => expect(screen.getByText("Beta")).toBeInTheDocument());

    const nav = screen.getByRole("navigation", { name: "Conversations" });
    await user.click(within(nav).getByText("Premier sujet"));
    expect(screen.getByText("Alpha")).toBeInTheDocument();

    await user.click(within(nav).getByRole("button", { name: /Supprimer la conversation : Premier sujet/ }));
    expect(within(nav).queryByText("Premier sujet")).not.toBeInTheDocument();
    expect(screen.getByText("Beta")).toBeInTheDocument();
  });
});

describe("ChartCard — exports, fullscreen and a11y", () => {
  function seedConversation(charts: ChartSpec[]) {
    const now = Date.now();
    window.localStorage.setItem(
      "odv.agent.conversations.v1",
      JSON.stringify([
        {
          id: "conv-seed",
          title: "Conversation de test",
          createdAt: now,
          updatedAt: now,
          messages: [
            { id: "u1", role: "user", content: "Montre les graphiques" },
            {
              id: "a1",
              role: "assistant",
              content: "Voici les graphiques.",
              charts,
              citations: [],
              toolCalls: [{ name: "make_chart", args: {} }],
              warnings: [],
            },
          ],
        },
      ]),
    );
  }

  it("opens charts from the conversation list and toggles fullscreen with Escape", async () => {
    seedConversation([barChart, kpiChart, tableChart]);
    installFetch();
    const user = userEvent.setup();
    render(<App />);
    const nav = screen.getByRole("navigation", { name: "Conversations" });
    await user.click(within(nav).getByText("Conversation de test"));
    expect(screen.getByText("Voici les graphiques.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Voir 3 graphique\(s\)/ }));
    const panel = screen.getByRole("complementary", { name: "Graphiques et analyse" });

    const barCard = within(panel).getByRole("article", { name: "PIB par pays en 2022" });
    const fullscreen = within(barCard).getByRole("button", { name: "Plein écran" });
    await user.click(fullscreen);
    const dialog = screen.getByRole("dialog", { name: "PIB par pays en 2022" });
    expect(within(dialog).getByRole("img", { name: /rendered-chart:bar/ })).toBeInTheDocument();
    expect(dialog).toHaveAttribute("aria-modal", "true");
    // Focus is moved inside the dialog.
    await waitFor(() => expect(dialog.contains(document.activeElement)).toBe(true));

    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    // The trigger is re-mounted when the dialog closes: focus returns to the new node.
    await waitFor(() =>
      expect(within(barCard).getByRole("button", { name: "Plein écran" })).toHaveFocus(),
    );
  });

  it("downloads CSV through a blob URL", async () => {
    seedConversation([barChart]);
    installFetch();
    const createObjectURL = vi.fn((_blob: Blob) => "blob:csv");
    const revokeObjectURL = vi.fn();
    Object.defineProperty(URL, "createObjectURL", { configurable: true, value: createObjectURL });
    Object.defineProperty(URL, "revokeObjectURL", { configurable: true, value: revokeObjectURL });
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    const user = userEvent.setup();
    render(<App />);
    const nav = screen.getByRole("navigation", { name: "Conversations" });
    await user.click(within(nav).getByText("Conversation de test"));
    await user.click(screen.getByRole("button", { name: /Voir 1 graphique\(s\)/ }));
    const panel = screen.getByRole("complementary", { name: "Graphiques et analyse" });
    await user.click(within(panel).getByRole("button", { name: "CSV" }));

    expect(createObjectURL).toHaveBeenCalledTimes(1);
    const blob = createObjectURL.mock.calls[0][0];
    expect(blob.type).toContain("text/csv");
    // Blob.text() strips the UTF-8 BOM on decode; check the raw bytes instead.
    const bytes = new Uint8Array(await blob.arrayBuffer());
    expect(Array.from(bytes.slice(0, 3))).toEqual([0xef, 0xbb, 0xbf]);
    expect(new TextDecoder().decode(bytes.slice(3))).toBe("label,PIB\nGhana,70.4\nKenya,113.4\n");
    expect(clickSpy).toHaveBeenCalledTimes(1);
    expect(await within(panel).findByText("Export CSV téléchargé.")).toBeInTheDocument();
  });

  it("renders KPI deltas, table fallbacks, truncated-axis and unmapped country notices", async () => {
    seedConversation([
      kpiChart,
      tableChart,
      choroplethChart,
      { ...barChart, title: "PIB tronqué", y_min: 50, truncate_axes: true },
    ]);
    installFetch();
    const user = userEvent.setup();
    render(<App />);
    const nav = screen.getByRole("navigation", { name: "Conversations" });
    await user.click(within(nav).getByText("Conversation de test"));
    await user.click(screen.getByRole("button", { name: /Voir 4 graphique\(s\)/ }));
    const panel = screen.getByRole("complementary", { name: "Graphiques et analyse" });

    expect(within(panel).getByText("-0,5 %")).toBeInTheDocument();
    expect(within(panel).getByRole("img", { name: /rendered-chart:choropleth/ })).toBeInTheDocument();
    expect(
      within(panel).getByText(/Pays sans géométrie sur la carte : Pays sans géométrie/),
    ).toBeInTheDocument();
    expect(within(panel).getByText("Axe tronqué (assumé)")).toBeInTheDocument();
    // Table cell with null value renders a dash.
    const table = within(panel).getByRole("table");
    expect(within(table).getByText("—")).toBeInTheDocument();
    // The choropleth is not flagged as a truncated axis.
    const mapCard = within(panel).getByRole("article", { name: "PIB en Afrique" });
    expect(within(mapCard).queryByText("Axe tronqué (assumé)")).not.toBeInTheDocument();
  });

  it("has no automated axe violations on the main flow, dialog and charts panel", async () => {
    seedConversation([barChart, kpiChart, tableChart, choroplethChart]);
    installFetch();
    const user = userEvent.setup();
    render(<App />);

    const options: axe.RunOptions = {
      rules: {
        // jsdom has no layout engine, so colour contrast cannot be computed here.
        "color-contrast": { enabled: false },
        region: { enabled: false },
      },
    };
    const check = async (context: Element | Document = document) => {
      const results = await axe.run(context, options);
      expect(results.violations.map((violation) => `${violation.id}: ${violation.help}`)).toEqual([]);
    };

    await check();

    const nav = screen.getByRole("navigation", { name: "Conversations" });
    await user.click(within(nav).getByText("Conversation de test"));
    await user.click(screen.getByRole("button", { name: /Voir 4 graphique\(s\)/ }));
    const panel = screen.getByRole("complementary", { name: "Graphiques et analyse" });
    await check(panel);

    const barCard = within(panel).getByRole("article", { name: "PIB par pays en 2022" });
    await user.click(within(barCard).getByRole("button", { name: "Plein écran" }));
    const dialog = screen.getByRole("dialog", { name: "PIB par pays en 2022" });
    await waitFor(() => expect(dialog.contains(document.activeElement)).toBe(true));
    await act(async () => {
      await check(dialog);
    });
    await user.keyboard("{Escape}");

    await user.click(screen.getByRole("button", { name: "Paramètres" }));
    const settings = screen.getByRole("dialog", { name: "Paramètres" });
    await check(settings);
    await user.keyboard("{Escape}");

    await check();
  });
});
