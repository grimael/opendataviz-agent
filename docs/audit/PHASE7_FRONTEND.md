# Phase 7 — Frontend indépendant React + TypeScript + Vite et design system

## Ce qui a changé

- Nouveau dossier `frontend/` **entièrement indépendant** du dashboard
  `opendataviz-pipeline` : aucun fichier du dashboard n'est modifié, aucun code
  n'est partagé, seule l'API est appelée.
  - Stack : React 19.3.1, TypeScript 5.9 strict (`tsc --noEmit`), Vite 8.4.4,
    ECharts 6.1.0 (imports ciblés `echarts/core` + `echarts/charts` /
    `echarts/components` / `echarts/renderers`), aucune dépendance UI externe.
  - Découpage du bundle : chunks séparés `echarts` (ECharts + zrender) et
    `react` (React + scheduler) via `manualChunks`, le code applicatif reste
    dans le chunk d'entrée.
  - Design system maison en CSS pur avec tokens (`src/styles/tokens.css`,
    `base.css`, `components.css`) : couleurs, typographie, espacements, rayons,
    ombres, thèmes clair/sombre (`[data-theme]`) et `[data-lang]`, focus visible,
    `prefers-reduced-motion`, points de rupture 1260 / 900 / 520 px. Tailwind et
    shadcn/ui ne sont pas utilisés (équivalent assumé).
  - Configuration de build : `VITE_API_BASE_URL` (vide = même origine) et
    `VITE_DEV_PROXY_TARGET` (proxy Vite de développement pour `/agent`,
    `/health`, `/v1`, `/indicators`, `/countries`). Aucune clé LLM dans le
    bundle ; aucun envoi de `language` au backend (détection par la question).
- **Client API** (`src/api/client.ts`, `src/api/types.ts`) :
  - `POST /agent/chat/stream` en `fetch` + lecture incrémentale du flux SSE
    (`delta`, `tool`, `chart`, `heartbeat`, `done`, `error`), avec annulation
    par `AbortController` ; `POST /agent/chat` et `GET /health` également
    disponibles.
  - Erreurs normalisées : `ApiError` typée, `detail` FastAPI chaîne/liste/objet
    gérée (422 de validation → `invalid_request`), `429` avec `Retry-After`,
    erreurs SSE `error` avec `code`/`message`/`request_id`, flux interrompu
    sans `done` → `stream_interrupted`, abort utilisateur distingué.
- **Visualisation** (`src/charts/`) :
  - Rendu des **12 types** de la spec validée `schema_version: "1"` à partir du
    seul JSON serveur, sans évaluation de code : `line`, `area`, `bar`
    (verticale/horizontale), `stacked_bar`, `scatter`, `bubble`, `heatmap`,
    `treemap`, `radar`, `choropleth` via ECharts ; `kpi` et `table` en
    composants React (`KpiCards`, `DataTable`).
  - Palettes clair/sombre alignées sur `visualization/palette.py` (séries
    accessibles), tooltips formatés FR/EN, `dataZoom` pour les séries longues
    (plus de 12 catégories), axes tronqués signalés, badges de statut
    (`observé`, `imputé`, `projeté fiable`, `mixte`, `axe tronqué assumé`),
    séries incomplètes.
  - `choropleth` : ECharts `MapChart` + GeoJSON Afrique embarqué
    (`src/charts/africa.geo.json`, 50 entités, ~36 Ko) ; les pays sans
    géométrie sont listés à côté de la carte. **Pas de MapLibre en Phase 7**
    (optionnel selon Q6).
  - `runtime.ts` : rendu PNG (canvas hors écran) et SVG (`ssr: true` +
    `renderToSVGString`), avec titre ; `export.py` côté serveur reste la
    référence pour le CSV, le frontend le reproduit à l'identique
    (`src/charts/csv.ts` : BOM UTF-8 au téléchargement, neutralisation des
    formules `= + - @ \t \r` dans les cellules texte, noms de fichiers
    assainis). `kpi` et `table` n'exportent qu'en CSV.
- **Fonctionnalités** :
  - Parcours question → streaming SSE progressif (réponse, puces d'outils,
    graphiques, curseur de flux) → réponse markdown sûre (`RichText` construit
    des nœuds React, aucun `dangerouslySetInnerHTML`), citations sources,
    avertissements, 429 avec compte à rebours et Réessayer désactivé,
    bouton Arrêter (réponse partielle conservée, mention « interrompue »),
    Réessayer après erreur.
  - Historique local des conversations (30 max, 80 messages max, 16 messages
    d'historique envoyés), suppression, épingles de graphiques (30 max),
    réglages langue FR/EN et thème clair/sombre, effacement des données
    locales. Tout est persisté en `localStorage` (`odv.agent.*.v1`) ; les
    écritures sont suspendues pendant un flux.
  - Panneau latéral rétractable (tiroir mobile), panneau « Graphiques et
    analyse » (onglets Graphiques / Analyse : citations, outils, avertissements,
    statuts des graphiques), dialogue Paramètres, dialogue plein écran
    (focus piégé puis restitué, fermeture `Échap`).
  - États UI : chargement/vide (suggestions), streaming, succès, erreur,
    partiel/interrompu, 429, API hors ligne, graphique en erreur (boundary).
- **Accessibilité** : lien d'évitement, rôles ARIA (`log`, `alert`, `status`,
    `tablist`/`tab`/`tabpanel`, dialogues modaux `aria-modal`), `aria-pressed`
    sur les épingles, libellés explicites, focus visible, respect de
    `prefers-reduced-motion`, thèmes à contraste WCAG 2.2 AA.
- **Déploiement / API** :
  - `frontend/Dockerfile` (build Node 22 puis nginx 1.27-alpine, port 8080,
    healthcheck `/healthz`) + `frontend/nginx.conf` (repli SPA, cache immuable
    des assets, `index.html` non mis en cache, en-têtes de sécurité, CSP
    `script-src 'self'` sans `unsafe-eval`, `connect-src 'self' https:`),
    `frontend/.dockerignore`.
  - `api/security.py` : `DEFAULT_ALLOWED_ORIGINS` inclut désormais
    `http://localhost:5173` et `http://127.0.0.1:5173` ; `.env.example` mis à
    jour (`ALLOWED_ORIGINS`). Aucun autre changement backend.
  - `README.md` (section Frontend, variables, tests, déploiement) et
    `DEPLOY.md` (conteneur statique séparé, origine croisée, dev local).

## Tests et vérifications

- `npm run typecheck` → OK (TypeScript strict).
- `npm run build` → OK : `dist/index.html` 0,98 Ko (gzip 0,49), CSS 28,99 Ko
  (gzip 6,11), runtime 0,29 Ko, chunk applicatif 100,89 Ko (gzip 32,00), chunk
  `react` 217,84 Ko (gzip 67,88), chunk `echarts` 729,87 Ko (gzip 244,52) ;
  tous sous la limite d'avertissement (900 Ko).
- `npm test` (Vitest + Testing Library + axe-core, jsdom) → **52 passed** dans
  4 fichiers :
  - `tests/client.test.ts` : parsing SSE (fragments, multi-lignes, cœur de
    flux), stream complet, 429 + `Retry-After`, 422 FastAPI, normalisation des
    erreurs ;
  - `tests/charts.test.ts` : options ECharts des 12 types, palettes, `dataZoom`,
    bulles, choroplèthe, export CSV/PNG/SVG (options), neutralisation des
    formules, formats FR/EN, noms de fichiers ;
  - `tests/storage.test.ts` : bornes conversations/historique/épingles,
    réglages, mapping des erreurs ;
  - `tests/App.test.tsx` : parcours conversation + SSE, historique et
    Réessayer, 429, Arrêter, langue/thème, conversations, exports CSV, plein
    écran, KPI/table/choroplèthe, axe-core (sans contraste, jsdom sans moteur de
    rendu).
- `npm run test:e2e` (Playwright 1.66.1, Chromium, build de production
  `vite preview`, API simulée par interception réseau) → **4 passed** :
  1. parcours FR : question → SSE → réponse + citations → 3 graphiques →
     canvas ECharts réel non vide → KPI → zoom → plein écran + focus restitué
     → téléchargements réels CSV (BOM, contenu), SVG (balise `<svg>`, titre,
     pays) et PNG (signature, > 5 Ko) → onglet Analyse → épingle → thème sombre
     → réglages English → rechargement (persistance) → axe WCAG 2.2 AA
     (incluant le contraste en navigateur réel) ;
  2. rendu réel des types ECharts (`line`, `area`, `bar`, `stacked_bar`,
     `scatter`, `bubble`, `heatmap`, `treemap`, `radar`, `choropleth`) en
     thèmes clair et sombre, pays sans géométrie listé, plein écran du
     choroplèthe dans le viewport, axe ;
  3. 429 (compte à rebours, Réessayer désactivé), erreur SSE avec
     `request_id`, Réessayer réussi, flux tronqué sans `done` → avertissement
     d'interruption + Réessayer ;
  4. mobile 390×844 : lien d'évitement, navigation clavier, tiroir latéral,
     graphiques, axe, aucun débordement horizontal.
- Scan du bundle `dist/` : aucune occurrence de `GEMINI_API_KEY`,
  `GROQ_API_KEY`, `AIza…`, `gsk_…`, `sk-…`, `process.env` ; seul
  `VITE_API_BASE_URL` est lu via `import.meta.env` (vide dans le build testé).
- `py -m ruff check .` → OK ; `py -m pytest -q` → **511 passed, 2 skipped**
  (510 existants + 1 test sur les origines par défaut incluant `localhost:5173`
  et `127.0.0.1:5173` ; les skips restent Dagster préexistant et test LLM live
  sans clé).
- **Conteneur Docker** : image `opendataviz-agent-frontend` construite
  (`docker build`, multi-stage Node 22 → nginx 1.27-alpine) et exécutée
  localement :
  - `/healthz` → `200 ok`, healthcheck Docker `healthy` ;
  - `/` → `200` avec `Cache-Control: no-cache` et CSP `script-src 'self'` ;
  - lien profond `/some/deep/link` → `200 text/html` (repli SPA) ;
  - asset absent `/assets/nope.js` → `404` ;
  - asset haché → `200`, `Content-Encoding: gzip`,
    `Cache-Control: public, max-age=31536000, immutable` ;
  - parcours réel dans Chromium headless contre le conteneur (interception
    réseau de `/health` et `/agent/chat/stream`) : rendu ECharts réel
    (canvas 373×280), réponse SSE, téléchargements SVG (titre présent), PNG
    (signature valide, 87 828 octets) et CSV (BOM + contenu), bascule de thème,
    **zéro erreur console ni exception de page** sous la CSP de production.
- **Lighthouse indicatif** (build de production sur `vite preview`, API non
  lancée) : performance 89, accessibilité 100, bonnes pratiques 96, SEO 91.
  Les seuls points rouges sont attendus hors ligne : `errors-in-console`
  (échec du `fetch /health` sans API), `valid-source-maps` (sourcemaps
  désactivées volontairement), `robots.txt` absent.

## Limites et hors périmètre

- **MapLibre non intégré** (optionnel Q6) : choroplèthe via ECharts + GeoJSON
  local, sans tuiles ni fond de carte.
- **Exports image** : PNG/SVG pour les 11 types graphiques et la carte ; `kpi`
  et `table` n'exportent qu'en CSV.
- **Persistance locale uniquement** : conversations et épingles vivent dans le
  `localStorage` du navigateur, pas de synchronisation multi-appareils ni de
  compte utilisateur.
- **E2E sans LLM réel** : l'API est interceptée dans Playwright pour rejouer le
  contrat SSE ; aucun test de bout en bout contre un backend avec clé LLM
  n'a été exécuté (pas de clé locale).
- **Lighthouse** : mesure indicative sur l'API éteinte, pas un budget de
  performance contractuel ; aucune optimisation d'images/polices (pas
  d'image ni de police externe) ni de préchargement du chunk ECharts.
- **Checklist manuelle lecteur d'écran** non réalisée (les parcours clavier,
  focus, `Échap`, lien d'évitement et contrastes sont couverts par Playwright
  et axe-core).
- Aucun déploiement, aucun commit, aucun push.
- Aucun fichier du dashboard `opendataviz-pipeline` modifié ; pipeline,
  entrepôt, JSON et contrat de données inchangés.
