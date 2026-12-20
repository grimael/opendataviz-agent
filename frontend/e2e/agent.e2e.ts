import { readFile } from "node:fs/promises";

import { expect, test, type Page, type Route } from "@playwright/test";

import type { ChartSpec, StreamEvent } from "../src/api/types";

const baseChart = {
  schema_version: "1" as const,
  source: "World Bank — WDI",
  status: "observed" as const,
  period: "2022",
};

const bar: ChartSpec = {
  ...baseChart,
  kind: "bar",
  title: "PIB des pays africains en 2022",
  subtitle: "Milliards USD courants",
  unit: "USD",
  labels: ["Nigeria", "Afrique du Sud", "Égypte", "Algérie", "Maroc", "Ghana", "Kenya"],
  series: [{ label: "PIB", data: [477.4, 405.7, 476.7, 225.6, 141.1, 73.8, 113.4] }],
};

const line: ChartSpec = {
  ...baseChart,
  kind: "line",
  title: "Population du Ghana et du Kenya",
  unit: "hab.",
  labels: Array.from({ length: 16 }, (_, index) => String(2005 + index)),
  series: [
    { label: "Ghana", data: [22.1, 23.0, 24.0, 25.0, 26.0, 27.0, 28.0, 29.0, 30.0, 31.0, 32.0, 33.0, 34.0, 35.0, 36.0, 37.0] },
    { label: "Kenya", data: [36.0, 37.2, 38.5, 39.8, 41.2, 42.5, 43.8, 45.0, 46.3, 47.6, 48.9, 50.1, 51.4, 52.6, 53.8, 55.1] },
  ],
};

const kpi: ChartSpec = {
  ...baseChart,
  kind: "kpi",
  title: "Inflation 2022",
  status: "mixed",
  kpis: [
    { label: "Ghana", value: 31.9, unit: "%", delta_pct: 2.4, year: 2022, status: "observed" },
    { label: "Kenya", value: 7.6, unit: "%", delta_pct: -0.5, year: 2022, status: "imputed" },
    { label: "Nigeria", value: 18.8, unit: "%", delta_pct: 1.0, year: 2022, status: "projected_reliable" },
  ],
};

const table: ChartSpec = {
  ...baseChart,
  kind: "table",
  title: "Classement PIB",
  columns: [
    { key: "country", label: "Pays" },
    { key: "gdp", label: "PIB", unit: "USD", align: "right" },
  ],
  rows: [
    { country: "Nigeria", gdp: 477.4 },
    { country: "Afrique du Sud", gdp: 405.7 },
    { country: "Sahara occidental", gdp: null },
  ],
};

const allKinds: ChartSpec[] = [
  line,
  { ...line, kind: "area", title: "Aire" },
  { ...line, kind: "bar", title: "Barres" },
  { ...line, kind: "stacked_bar", title: "Barres empilées" },
  { ...bar, kind: "bar", orientation: "horizontal", title: "Barres horizontales" },
  {
    ...baseChart,
    kind: "scatter",
    title: "Nuage de points",
    x_label: "PIB",
    y_label: "Population",
    x_unit: "USD",
    y_unit: "hab.",
    points: [
      { x: 73.8, y: 33.5, label: "Ghana" },
      { x: 113.4, y: 54.0, label: "Kenya" },
      { x: 477.4, y: 218.5, label: "Nigeria" },
    ],
  },
  {
    ...baseChart,
    kind: "bubble",
    title: "Bulles",
    x_label: "PIB",
    y_label: "Population",
    size_label: "Émissions",
    size_unit: "Mt",
    points: [
      { x: 73.8, y: 33.5, label: "Ghana", size: 40 },
      { x: 113.4, y: 54.0, label: "Kenya", size: 70 },
      { x: 477.4, y: 218.5, label: "Nigeria", size: 130 },
    ],
  },
  {
    ...baseChart,
    kind: "heatmap",
    title: "Carte de chaleur",
    unit: "%",
    cells: [
      { x: "2020", y: "Ghana", value: 10 },
      { x: "2020", y: "Kenya", value: 5 },
      { x: "2021", y: "Ghana", value: 12 },
      { x: "2021", y: "Kenya", value: 7 },
    ],
  },
  {
    ...baseChart,
    kind: "treemap",
    title: "Trésorerie",
    unit: "USD",
    nodes: [
      { label: "Nigeria", value: 477 },
      { label: "Afrique du Sud", value: 406 },
      { label: "Égypte", value: 477 },
    ],
  },
  {
    ...baseChart,
    kind: "radar",
    title: "Radar",
    unit: "pts",
    labels: ["PIB", "Population", "Inflation", "Chômage"],
    series: [
      { label: "Ghana", data: [3, 4, 4, 2] },
      { label: "Kenya", data: [4, 4, 3, 3] },
    ],
  },
  {
    ...baseChart,
    kind: "choropleth",
    title: "Carte choroplèthe",
    unit: "USD",
    regions: [
      { iso3: "NGA", label: "Nigeria", value: 477 },
      { iso3: "GHA", label: "Ghana", value: 74 },
      { iso3: "KEN", label: "Kenya", value: 113 },
      { iso3: "ZAF", label: "Afrique du Sud", value: 406 },
      { iso3: "ZZZ", label: "Pays sans géométrie", value: null },
    ],
  },
];

interface MockOptions {
  stream?: () => { status?: number; headers?: Record<string, string>; body: string };
}

async function mockApi(page: Page, options: MockOptions = {}): Promise<{ requests: Array<Record<string, unknown>> }> {
  const requests: Array<Record<string, unknown>> = [];
  await page.route("**/health", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        status: "ok",
        database: "ok",
        llm_configured: true,
        total_facts: 1240,
      }),
    }),
  );
  await page.route("**/agent/chat/stream", async (route: Route) => {
    requests.push(JSON.parse(route.request().postData() ?? "{}") as Record<string, unknown>);
    if (options.stream) {
      const response = options.stream();
      await route.fulfill({
        status: response.status ?? 200,
        headers: { "content-type": "text/event-stream", ...(response.headers ?? {}) },
        body: response.body,
      });
      return;
    }
    const charts = [bar, kpi, line];
    const events: StreamEvent[] = [
      { type: "delta", text: "Le **Nigeria** domine" },
      { type: "delta", text: " le classement 2022." },
      { type: "tool", name: "resolve_indicator" },
      { type: "heartbeat" },
      { type: "chart", chart: bar },
      { type: "chart", chart: kpi },
      { type: "chart", chart: line },
      {
        type: "done",
        reply: "Le **Nigeria** domine le classement 2022. Les données sont observées.",
        tool_calls: [{ name: "resolve_indicator", args: {} }, { name: "make_chart", args: {} }],
        citations: [
          { label: "World Bank — WDI", kind: "dataset", url: "https://data.worldbank.org" },
        ],
        charts,
        conversation_id: "e2e-conversation",
        warnings: ["Les projections 2024 sont signalées comme fiables mais restent des projections."],
      },
    ];
    await route.fulfill({
      status: 200,
      headers: { "content-type": "text/event-stream", "cache-control": "no-cache" },
      body: events.map((event) => `data: ${JSON.stringify(event)}\n\n`).join(""),
    });
  });
  return { requests };
}

async function runAxe(page: Page): Promise<void> {
  await page.addScriptTag({ path: "node_modules/axe-core/axe.min.js" });
  const violations = await page.evaluate(async () => {
    const axe = (window as unknown as { axe: { run: (context: Document, options: object) => Promise<{ violations: Array<{ id: string; help: string; nodes: Array<{ target: string[] }> }> }> } }).axe;
    const results = await axe.run(document, {
      runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
    });
    return results.violations.map((violation) => ({
      id: violation.id,
      help: violation.help,
      nodes: violation.nodes.map((node) => node.target.join(" ")).slice(0, 4),
    }));
  });
  expect(violations).toEqual([]);
}

test.describe("OpenDataViz Agent frontend", () => {
  test("FR journey: question → SSE answer → charts → fullscreen → exports → settings", async ({ page }) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));
    const { requests } = await mockApi(page);

    await page.goto("/");
    await expect(page.locator("html")).toHaveAttribute("lang", "fr");
    await expect(
      page.getByRole("heading", { name: "Posez une question sur les données africaines" }),
    ).toBeVisible();
    await expect(page.getByText("API en ligne")).toBeVisible();

    const input = page.getByLabel("Votre question");
    await input.fill("Classe les pays africains par PIB en 2022");
    await input.press("Enter");

    await expect(page.getByText("Le Nigeria domine le classement 2022.")).toBeVisible();
    await expect(page.getByRole("link", { name: "World Bank — WDI" })).toBeVisible();
    expect(requests[0]).toEqual({
      message: "Classe les pays africains par PIB en 2022",
      history: [],
    });

    // Sidebar history lists the conversation.
    await expect(
      page.getByRole("navigation", { name: "Conversations" }).getByText("Classe les pays africains par PIB en 2022"),
    ).toBeVisible();

    await page.getByRole("button", { name: "Voir 3 graphique(s)" }).click();
    const panel = page.getByRole("complementary", { name: "Graphiques et analyse" });
    const barCard = panel.getByRole("article", { name: "PIB des pays africains en 2022" });
    await expect(barCard).toBeVisible();

    // Real ECharts canvas rendered with a non-zero size.
    const canvas = barCard.locator("canvas").first();
    await expect(canvas).toBeVisible();
    const box = await canvas.boundingBox();
    expect(box?.width ?? 0).toBeGreaterThan(150);
    expect(box?.height ?? 0).toBeGreaterThan(150);

    // KPI cards and status badges.
    await expect(panel.getByText("31,9 %")).toBeVisible();
    await expect(panel.getByText("+2,4 %")).toBeVisible();
    await expect(panel.getByText("Mixte (observé + imputé)").first()).toBeVisible();

    // Long line chart exposes the dataZoom reset control.
    const lineCard = panel.getByRole("article", { name: "Population du Ghana et du Kenya" });
    await expect(lineCard.getByRole("button", { name: "Réinitialiser le zoom" })).toBeVisible();

    // Fullscreen dialog + keyboard close + focus restored.
    await barCard.getByRole("button", { name: "Plein écran" }).click();
    const dialog = page.getByRole("dialog", { name: "PIB des pays africains en 2022" });
    await expect(dialog).toBeVisible();
    const dialogBox = await dialog.boundingBox();
    expect(dialogBox?.width ?? 0).toBeGreaterThan(900);
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();
    await expect(barCard.getByRole("button", { name: "Plein écran" })).toBeFocused();

    // CSV export (with UTF-8 BOM and neutralised cells).
    const csvPromise = page.waitForEvent("download");
    await barCard.getByRole("button", { name: "CSV", exact: true }).click();
    const csvDownload = await csvPromise;
    expect(csvDownload.suggestedFilename()).toBe("PIB-des-pays-africains-en-2022.csv");
    const csvBytes = await readFile((await csvDownload.path()) as string);
    expect(Array.from(csvBytes.subarray(0, 3))).toEqual([0xef, 0xbb, 0xbf]);
    expect(csvBytes.toString("utf8")).toContain("label,PIB");
    expect(csvBytes.toString("utf8")).toContain("Nigeria,477.4");

    // SVG export.
    const svgPromise = page.waitForEvent("download");
    await barCard.getByRole("button", { name: "SVG", exact: true }).click();
    const svgDownload = await svgPromise;
    expect(svgDownload.suggestedFilename()).toBe("PIB-des-pays-africains-en-2022.svg");
    const svg = await readFile((await svgDownload.path()) as string, "utf8");
    expect(svg.trimStart().startsWith("<svg")).toBe(true);
    expect(svg).toContain("PIB des pays africains en 2022");
    expect(svg).toContain("Nigeria");

    // PNG export.
    const pngPromise = page.waitForEvent("download");
    await barCard.getByRole("button", { name: "PNG", exact: true }).click();
    const pngDownload = await pngPromise;
    const png = await readFile((await pngDownload.path()) as string);
    expect(Array.from(png.subarray(0, 8))).toEqual([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
    expect(png.length).toBeGreaterThan(5000);

    // KPI/table specs export CSV only.
    const kpiCard = panel.getByRole("article", { name: "Inflation 2022" });
    await expect(kpiCard.getByRole("button", { name: "PNG", exact: true })).toHaveCount(0);
    await expect(kpiCard.getByRole("button", { name: "CSV", exact: true })).toBeVisible();

    // Analytics tab: sources, tools, warnings, chart statuses.
    await panel.getByRole("tab", { name: "Analyse" }).click();
    await expect(panel.getByText("resolve_indicator").first()).toBeVisible();
    await expect(panel.getByText(/projections 2024/)).toBeVisible();
    await expect(panel.getByRole("heading", { name: "Statuts des graphiques" })).toBeVisible();
    await expect(panel.getByText("Mixte (observé + imputé)").first()).toBeVisible();

    // Pin a chart, check persistence after reload.
    await panel.getByRole("tab", { name: /^Graphiques/ }).click();
    await barCard.getByRole("button", { name: "Épingler" }).click();
    await expect(barCard.getByRole("button", { name: "Désépingler" }).first()).toBeVisible();

    // Theme toggle and English settings.
    await page.getByRole("button", { name: "Basculer le thème clair/sombre" }).click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
    await page.getByRole("button", { name: "Paramètres" }).click();
    const settings = page.getByRole("dialog", { name: "Paramètres" });
    await settings.getByRole("radio", { name: "English" }).check();
    await expect(page.locator("html")).toHaveAttribute("lang", "en");
    // The dialog's accessible name follows the interface language.
    const settingsEn = page.getByRole("dialog", { name: "Settings" });
    await expect(settingsEn.getByRole("heading", { name: "Settings" })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(settingsEn).toBeHidden();
    await expect(page.getByLabel("Your question")).toBeVisible();

    // Settings, language and pinned charts survive a reload (localStorage only).
    await page.reload();
    await expect(page.locator("html")).toHaveAttribute("lang", "en");
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
    await expect(page.getByText("API online")).toBeVisible();
    const reloadedPanel = page.getByRole("complementary", { name: "Charts and analytics" });
    await expect(
      reloadedPanel.getByRole("article", { name: "PIB des pays africains en 2022" }),
    ).toBeVisible();

    expect(pageErrors).toEqual([]);

    // Automated WCAG 2.2 AA check on the reloaded English/dark view, colour contrast included.
    await runAxe(page);
  });

  test("renders every ECharts chart kind in light and dark themes", async ({ page }) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));
    await mockApi(page, {
      stream: () => ({
        body: [
          { type: "delta", text: "Onze graphiques validés." },
          ...allKinds.map((chart) => ({ type: "chart", chart })),
          {
            type: "done",
            reply: "Onze graphiques validés.",
            tool_calls: [{ name: "make_chart", args: {} }],
            citations: [{ label: "World Bank — WDI", kind: "dataset" }],
            charts: allKinds,
            conversation_id: "e2e-all-kinds",
          },
        ]
          .map((event) => `data: ${JSON.stringify(event)}\n\n`)
          .join(""),
      }),
    });

    await page.goto("/");
    await page.getByLabel("Votre question").fill("Montre tous les types de graphiques");
    await page.keyboard.press("Enter");
    await expect(page.getByText("Onze graphiques validés.")).toBeVisible();
    await page.getByRole("button", { name: "Voir 11 graphique(s)" }).click();
    const panel = page.getByRole("complementary", { name: "Graphiques et analyse" });

    for (const kind of ["line", "area", "bar", "stacked_bar", "scatter", "bubble", "heatmap", "treemap", "radar", "choropleth"]) {
      const card = panel.locator(`article.chart-card[data-kind="${kind}"]`).first();
      await card.scrollIntoViewIfNeeded();
      const canvas = card.locator("canvas").first();
      await expect(canvas).toBeVisible();
      const box = await canvas.boundingBox();
      expect(box?.width ?? 0, `${kind} canvas width`).toBeGreaterThan(100);
      expect(box?.height ?? 0, `${kind} canvas height`).toBeGreaterThan(100);
    }

    // Unmapped country listed under the choropleth.
    await expect(panel.getByText(/Pays sans géométrie/).first()).toBeVisible();

    // Dark theme still renders every kind without page errors.
    await page.getByRole("button", { name: "Basculer le thème clair/sombre" }).click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
    for (const kind of ["choropleth", "heatmap", "treemap", "radar"]) {
      const card = panel.locator(`article.chart-card[data-kind="${kind}"]`).first();
      await card.scrollIntoViewIfNeeded();
      await expect(card.locator("canvas").first()).toBeVisible();
    }

    // Fullscreen dialog of a choropleth stays inside the viewport.
    const mapCard = panel.locator('article.chart-card[data-kind="choropleth"]').first();
    await mapCard.getByRole("button", { name: "Plein écran" }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();
    const box = await dialog.boundingBox();
    expect(box?.width ?? 0).toBeLessThanOrEqual(1440);
    expect(box?.height ?? 0).toBeLessThanOrEqual(900);
    await page.keyboard.press("Escape");

    expect(pageErrors).toEqual([]);

    // Automated WCAG 2.2 AA check in dark theme with charts on screen.
    await runAxe(page);
  });

  test("handles rate limiting, SSE errors, retry and truncated streams", async ({ page }) => {
    let call = 0;
    await mockApi(page, {
      stream: () => {
        call += 1;
        if (call === 1) {
          return {
            status: 429,
            headers: { "content-type": "application/json", "retry-after": "30" },
            body: JSON.stringify({
              detail: { code: "rate_limited", message: "Too many requests", request_id: "req-rate" },
            }),
          };
        }
        if (call === 2) {
          return {
            body: `data: ${JSON.stringify({ type: "error", code: "llm_timeout", message: "timeout", request_id: "req-sse" })}\n\n`,
          };
        }
        if (call === 3) {
          return {
            body: [
              { type: "delta", text: "Réponse après réessai." },
              {
                type: "done",
                reply: "Réponse après réessai.",
                tool_calls: [],
                citations: [],
                charts: [],
                conversation_id: "e2e-retry",
              },
            ]
              .map((event) => `data: ${JSON.stringify(event)}\n\n`)
              .join(""),
          };
        }
        return {
          body: `data: ${JSON.stringify({ type: "delta", text: "Réponse partielle" })}\n\n`,
        };
      },
    });

    await page.goto("/");
    await page.getByLabel("Votre question").fill("Question limitée");
    await page.keyboard.press("Enter");

    const rateAlert = page.getByRole("alert");
    await expect(rateAlert).toContainText("Trop de requêtes");
    await expect(rateAlert).toContainText("Réessayez dans 30 secondes.");
    await expect(rateAlert).toContainText("Référence : req-rate");
    await expect(rateAlert.getByRole("button", { name: "Réessayer" })).toBeDisabled();

    // New conversation → SSE error frame is rendered as a safe notice with reference.
    await page.getByRole("button", { name: "Nouvelle conversation" }).click();
    await page.getByLabel("Votre question").fill("Question timeout");
    await page.keyboard.press("Enter");
    const timeoutAlert = page.getByRole("alert");
    await expect(timeoutAlert).toContainText("La demande n'a pas abouti");
    await expect(timeoutAlert).toContainText("Référence : req-sse");

    // Retry succeeds.
    await timeoutAlert.getByRole("button", { name: "Réessayer" }).click();
    await expect(page.getByText("Réponse après réessai.")).toBeVisible();
    await expect(page.getByRole("alert")).toHaveCount(0);

    // Next turn: the stream ends without a done frame, partial answer is kept
    // and an explicit interruption notice is shown with a retry action.
    await page.getByLabel("Votre question").fill("Question interrompue");
    await page.keyboard.press("Enter");
    await expect(page.getByText("Réponse partielle")).toBeVisible();
    const truncatedAlert = page.getByRole("alert");
    await expect(truncatedAlert).toContainText("La demande n'a pas abouti");
    await expect(truncatedAlert).toContainText("La réponse s'est interrompue avant la fin.");
    await expect(truncatedAlert.getByRole("button", { name: "Réessayer" })).toBeEnabled();
    // Streaming ended: the composer is idle (empty input disables Send).
    const composer = page.getByLabel("Votre question");
    await expect(composer).toBeEnabled();
    await expect(composer).toHaveValue("");
    await expect(page.getByRole("button", { name: /Envoyer/ })).toBeDisabled();
  });

  test("mobile layout: drawers, no horizontal overflow, accessible navigation", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await mockApi(page);
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "Posez une question sur les données africaines" })).toBeVisible();

    // Skip link is the first focusable element and targets the chat column.
    await page.keyboard.press("Tab");
    const skipLink = page.getByRole("link", { name: "Aller à la conversation" });
    await expect(skipLink).toBeFocused();
    await expect(skipLink).toBeVisible();
    await expect(skipLink).toHaveAttribute("href", "#chat-main");

    // Next tab stop is the menu button opening the off-canvas sidebar.
    await page.keyboard.press("Tab");
    const menuButton = page.getByRole("button", { name: "Ouvrir le menu" });
    await expect(menuButton).toBeFocused();
    const sidebar = page.getByRole("complementary", { name: "Conversations et navigation" });
    await expect(sidebar).toBeHidden();
    await page.keyboard.press("Enter");
    await expect(sidebar).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(sidebar).toBeHidden();

    await page.getByLabel("Votre question").fill("Question mobile");
    await page.keyboard.press("Enter");
    await expect(page.getByText("Le Nigeria domine le classement 2022.")).toBeVisible();

    // Charts open in a full-width overlay on mobile; no horizontal scroll.
    await page.getByRole("button", { name: "Voir 3 graphique(s)" }).click();
    const panel = page.getByRole("complementary", { name: "Graphiques et analyse" });
    await expect(panel).toBeVisible();
    await runAxe(page);

    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow).toBeLessThanOrEqual(1);
  });
});
