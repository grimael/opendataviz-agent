<div align="center">

# OpenDataViz Agent

### L'intelligence économique africaine, en clair.

**Plateforme de données et copilote IA pour les indicateurs de développement africains.**

[![Version](https://img.shields.io/badge/version-v1.1.1_%C2%AB_Sentinelle_%C2%BB-2563EB?style=for-the-badge)](CHANGELOG.md)
[![CI](https://img.shields.io/github/actions/workflow/status/grimael/opendataviz-agent/ci.yml?branch=main&style=for-the-badge&logo=githubactions&logoColor=white&label=CI)](https://github.com/grimael/opendataviz-agent/actions)
[![License](https://img.shields.io/github/license/grimael/opendataviz-agent?style=for-the-badge&color=16A34A)](LICENSE)
[![Last commit](https://img.shields.io/github/last-commit/grimael/opendataviz-agent?style=for-the-badge&color=7C3AED)](https://github.com/grimael/opendataviz-agent/commits/main)

[![Application web](https://img.shields.io/badge/🌍_Application_web-ouvrir-2563EB?style=for-the-badge)](https://opendataviz-agent.onrender.com/)
[![Dashboard](https://img.shields.io/badge/📊_Dashboard-opendataviz--pipeline-D97706?style=for-the-badge)](https://github.com/grimael/opendataviz-pipeline)

<p>
  <img src="https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.12">
  <img src="https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white" alt="FastAPI">
  <img src="https://img.shields.io/badge/DuckDB-FFF000?style=for-the-badge&logo=duckdb&logoColor=black" alt="DuckDB">
  <img src="https://img.shields.io/badge/dbt-FF694B?style=for-the-badge&logoColor=white" alt="dbt">
  <img src="https://img.shields.io/badge/Dagster-654FF0?style=for-the-badge&logoColor=white" alt="Dagster">
  <img src="https://img.shields.io/badge/LangGraph-1C3C3C?style=for-the-badge&logo=langgraph&logoColor=white" alt="LangGraph">
  <img src="https://img.shields.io/badge/Google_Gemini-8E75B2?style=for-the-badge&logo=googlegemini&logoColor=white" alt="Google Gemini">
  <img src="https://img.shields.io/badge/Groq-F55036?style=for-the-badge&logoColor=white" alt="Groq">
  <img src="https://img.shields.io/badge/SQLGlot-2F6FED?style=for-the-badge&logoColor=white" alt="SQLGlot">
  <img src="https://img.shields.io/badge/Pydantic-E92063?style=for-the-badge&logo=pydantic&logoColor=white" alt="Pydantic">
  <img src="https://img.shields.io/badge/scikit--learn-F7931E?style=for-the-badge&logo=scikitlearn&logoColor=white" alt="scikit-learn">
  <img src="https://img.shields.io/badge/pandas-150458?style=for-the-badge&logo=pandas&logoColor=white" alt="pandas">
</p>
<p>
  <img src="https://img.shields.io/badge/Next.js_15-000000?style=for-the-badge&logo=nextdotjs&logoColor=white" alt="Next.js 15">
  <img src="https://img.shields.io/badge/React_19-61DAFB?style=for-the-badge&logo=react&logoColor=black" alt="React 19">
  <img src="https://img.shields.io/badge/TypeScript-3178C6?style=for-the-badge&logo=typescript&logoColor=white" alt="TypeScript">
  <img src="https://img.shields.io/badge/Apache_ECharts_6-AA344D?style=for-the-badge&logo=apacheecharts&logoColor=white" alt="Apache ECharts 6">
  <img src="https://img.shields.io/badge/Tailwind_CSS_4-06B6D4?style=for-the-badge&logo=tailwindcss&logoColor=white" alt="Tailwind CSS 4">
  <img src="https://img.shields.io/badge/Docker-2496ED?style=for-the-badge&logo=docker&logoColor=white" alt="Docker">
  <img src="https://img.shields.io/badge/Render-000000?style=for-the-badge&logo=render&logoColor=white" alt="Render">
  <img src="https://img.shields.io/badge/GitHub_Actions-2088FF?style=for-the-badge&logo=githubactions&logoColor=white" alt="GitHub Actions">
  <img src="https://img.shields.io/badge/Prometheus-E6522C?style=for-the-badge&logo=prometheus&logoColor=white" alt="Prometheus">
  <img src="https://img.shields.io/badge/pytest-0A9EDC?style=for-the-badge&logo=pytest&logoColor=white" alt="pytest">
  <img src="https://img.shields.io/badge/Ruff-D7FF64?style=for-the-badge&logo=ruff&logoColor=black" alt="Ruff">
</p>

<p>
  <img src="docs/assets/screenshots/landing.png" alt="Page d'accueil d'OpenDataViz Agent" width="880">
</p>

<sub>Un dépôt, un entrepôt versionné, deux expériences : le dashboard et le copilote IA.</sub>

</div>

---

## Sommaire

- [Pourquoi OpenDataViz ?](#pourquoi-opendataviz-)
- [Aperçu de l'application](#aperçu-de-lapplication)
- [Architecture globale](#architecture-globale)
- [Stack technique](#stack-technique)
- [Structure du dépôt](#structure-du-dépôt)
- [Le pipeline de données](#le-pipeline-de-données)
  - [Sources officielles](#sources-officielles)
  - [Étapes et commandes](#étapes-et-commandes)
  - [Imputation, projections et qualité](#imputation-projections-et-qualité)
- [Le modèle de données](#le-modèle-de-données)
- [Les snapshots versionnés](#les-snapshots-versionnés)
- [Le service applicatif](#le-service-applicatif)
  - [Sécurité](#sécurité)
  - [Performance et observabilité](#performance-et-observabilité)
- [Le copilote IA](#le-copilote-ia)
  - [Les 19 outils](#les-19-outils)
  - [Le Visualization Engine : 15 types de graphiques](#le-visualization-engine--15-types-de-graphiques)
  - [Grounding numérique et fallback intelligent](#grounding-numérique-et-fallback-intelligent)
  - [Streaming SSE progressif](#streaming-sse-progressif)
  - [Small talk, ambiguïté et mémoire](#small-talk-ambiguïté-et-mémoire)
- [Le frontend](#le-frontend)
- [Démarrage rapide](#démarrage-rapide)
- [Variables d'environnement](#variables-denvironnement)
- [Tests et qualité](#tests-et-qualité)
- [Déploiement et exploitation](#déploiement-et-exploitation)
- [Documentation](#documentation)
- [Feuille de route](#feuille-de-route)
- [Licence](#licence)

---

## Pourquoi OpenDataViz ?

Ce dépôt est le **moteur** du projet OpenDataViz. Chaque jour, il collecte les séries
officielles de développement africain, construit un entrepôt **DuckDB** versionné,
publie les JSON consommés par le [dashboard](https://github.com/grimael/opendataviz-pipeline)
et met à disposition un **copilote conversationnel** capable d'interroger les
données, de produire des graphiques et de citer ses sources.

Le dashboard et l'agent lisent **la même base**, produite par le même pipeline,
avec les mêmes méthodes d'imputation. Séparer les deux applications ne change
rien à la collecte : seule la livraison des JSON diffère.

| | |
|---|---|
| 🌍 **54** | pays africains, un référentiel unique |
| 📈 **124** | indicateurs (96 WDI + 28 séries secondaires FMI, OMS, UIT, BAD, UNESCO…) |
| 🗂️ **10** | pôles thématiques (Économie, Santé, Éducation, Infrastructure…) |
| 📊 **15** | types de graphiques validés et rendus nativement |
| 🧰 **19** | outils exposés à l'agent (exploration, analyse, production, connaissance) |
| 🧾 **6** | exports JSON par snapshot, checksumés en SHA-256 |
| 🧪 **594** | tests automatisés verts (2 ignorés sans clé LLM) |
| ⚡ **~172 000** | faits dans le snapshot de production, score qualité 87,6 |

**Ce qui distingue le projet :**

- **Fiabilité d'abord** : chaque chiffre affiché par l'agent est confronté aux
  résultats d'outils. Un écart déclenche une correction structurée, puis un repli
  prudent ou un résumé factuel — jamais de chiffre inventé.
- **Rapide par conception** : small talk instantané sans LLM, cache d'outils
  indexé par snapshot, cache de réponses GET par version, streaming SSE
  progressif, `thinking low` côté Gemini.
- **Complet** : du connecteur de données brut au graphique interactif exportable
  (CSV, PNG, SVG), en passant par dbt, l'imputation KNN, les projections
  backtestées, les snapshots atomiques et les métriques Prometheus.
- **Sûr** : SQL en lecture seule validé par AST SQLGlot, clés API à scopes,
  quotas, budget de tokens, journal d'audit sans contenu sensible, CSP stricte.

---

## Aperçu de l'application

### Bureau

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/assets/screenshots/conversation-answer.png" alt="Réponse de l'agent avec chiffres sourcés" width="100%">
      <br><sub><b>Réponse sourcée</b> — chiffres vérifiés, statut des données, sources cliquables.</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/assets/screenshots/chart-bar.png" alt="Graphique en barres généré par l'agent" width="100%">
      <br><sub><b>Graphique interactif</b> — spec validée, badges de statut, exports CSV / PNG / SVG.</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/assets/screenshots/chart-tooltip.png" alt="Infobulle d'un graphique en barres" width="100%">
      <br><sub><b>Infobulle</b> — valeur exacte au survol, unité et millésime.</sub>
    </td>
    <td width="50%" valign="middle">
      <p><b>Une expérience de copilote complète :</b></p>
      <p>
        • réponses sourcées, chiffres vérifiés et statut des données affiché ;<br>
        • graphiques interactifs exportables en CSV, PNG et SVG ;<br>
        • copie en un clic et téléchargement de l'analyse ;<br>
        • historique isolé par onglet, interface FR / EN, mobile-first.
      </p>
    </td>
  </tr>
</table>

### Mobile

<table>
  <tr>
    <td width="30%" align="center">
      <img src="docs/assets/screenshots/mobile-landing.png" alt="Accueil mobile" width="280">
      <br><sub><b>Accueil</b> — suggestions guidées, composer flottant.</sub>
    </td>
    <td width="30%" align="center">
      <img src="docs/assets/screenshots/mobile-chart-card.png" alt="Carte graphique mobile" width="280">
      <br><sub><b>Graphique</b> — carte arrondie, lisible, exports accessibles.</sub>
    </td>
    <td width="40%" valign="middle">
      <p>L'interface est pensée <b>mobile-first</b> : menu latéral escamotable, en-tête compact, composer auto-extensible, graphiques et tableaux adaptés à la largeur d'écran, historique isolé par onglet.</p>
    </td>
  </tr>
</table>

---

## Architecture globale

<p align="center">
  <img src="docs/assets/diagrams/architecture.svg" alt="Architecture globale d'OpenDataViz Agent" width="100%">
</p>

Le système s'organise en huit couches :

1. **Sources officielles** — 11 connecteurs (Banque mondiale, FMI WEO, FAOSTAT,
   ILOSTAT, UNESCO, UNICEF, OMS, UIT, BAD, UN Comtrade, données publiques).
   Les réponses brutes sont conservées et rejouables.
2. **Pipeline quotidien** — extraction, stockage brut réversible, transformation
   dbt sur DuckDB, imputation KNN, projections, qualité et export.
3. **Snapshot versionné** — un dossier immuable par exécution (`warehouse.duckdb`
   + 6 JSON + manifeste SHA-256), publié atomiquement via `current.json`.
4. **Dashboard** — dépôt séparé `opendataviz-pipeline`, qui consomme les 6 JSON
   (carte 3D de l'Afrique, classements, profils pays, projections, qualité).
5. **Service FastAPI** — lecture seule du snapshot courant : routes `/v1`, agent
   LangGraph, couche sémantique, Analytics Engine, Visualization Engine,
   sécurité et observabilité.
6. **Frontend** — application Next.js indépendante : chat SSE, graphiques
   ECharts, exports, copie, FR/EN, mobile-first.
7. **Services externes** — Gemini (et repli Groq), Wikipédia FR/EN pour le
   contexte encyclopédique cité.
8. **Ops et observabilité** — GitHub Actions (CI, ETL quotidien, keep-alive),
   API Docker et frontend statique sur Render (CDN, sans spin-down), métriques
   Prometheus, logs JSON corrélés.

**Flux quotidien, en une ligne :**

```
sources officielles → ingest/ → data/raw (brut, réversible) → transform/ (dbt) → DuckDB
  → imputation KNN → projections → qualité → snapshot versionné (DuckDB + 6 JSON + manifeste)
  → current.json ─┬→ DASHBOARD_DATA_DIR (6 JSON publiés)
                  └→ api/ (FastAPI, lecture seule validée par checksums) → frontend/
```

`DASHBOARD_DATA_DIR` est configurable : en local, on peut pointer vers
`../opendataviz-pipeline/dashboard/public/data` ; le workflow quotidien écrit dans
un dossier de staging avant de pousser vers le dépôt du dashboard.

---

## Stack technique

| Couche | Technologies | Rôle |
|---|---|---|
| **Langage** | Python 3.12, TypeScript 5.9 | Backend, pipeline et frontend typés |
| **Collecte & ingestion** | `httpx`, `dlt`, `pycountry`, Parquet | Connecteurs, validation, stockage brut millésimé |
| **Entrepôt & transformation** | DuckDB 2.x, dbt, SQL | Schéma en étoile, modèles staging → intermediate → mart |
| **Orchestration** | Dagster, GitHub Actions | Graphe d'assets, ETL quotidien 06:00 UTC |
| **ML & statistiques** | scikit-learn (`KNNImputer`), pandas, NumPy | Imputation par pôle, backtest de projections |
| **Service** | FastAPI, Pydantic, Uvicorn, slowapi, SQLGlot | Routes `/v1`, validation, quotas, garde-fou SQL |
| **Agent** | LangGraph, Google Gemini (`google-genai`), Groq (OpenAI SDK) | Boucle d'outils, prompts FR/EN, streaming |
| **Visualisation** | Spec JSON maison v1, Apache ECharts 6 | 15 types de graphiques, palettes accessibles |
| **Frontend** | Next.js 15 (App Router), React 19, TypeScript, Tailwind CSS 4 | Chat, graphiques, exports, i18n FR/EN |
| **Observabilité** | Prometheus, logs JSON, audit JSON | Métriques, latences, budget tokens, traçabilité |
| **Déploiement** | Docker, Render, GitHub Actions | API Docker + site statique, CI, ETL, keep-alive |
| **Qualité** | pytest, Ruff, fixtures dbt, benchmark Text-to-SQL | 594 tests, lint, cohérence doc ↔ code |

---

## Structure du dépôt

```text
opendataviz-agent/
│
├── ingest/                        # Collecte des données brutes
│   ├── sources/                   # 11 connecteurs : worldbank, imf_weo, faostat,
│   │                              #   ilostat, unesco, unicef, who, itu, afdb,
│   │                              #   comtrade, public_data
│   ├── pipeline.py                # Orchestration de l'ingestion par source
│   ├── raw_store.py               # Écriture Parquet/JSON millésimée (vintage)
│   ├── validation.py              # Contrôles de plausibilité à l'entrée
│   └── cli.py                     # python -m ingest --sources ... --start-year ...
│
├── pipeline/                      # Chaîne de transformation et de publication
│   ├── extract.py                 # Lecture des données brutes
│   ├── transform.py               # Construction du schéma en étoile
│   ├── load.py                    # Chargement DuckDB
│   ├── multi_source.py            # Fusion multi-sources : priorité, millésime
│   ├── imputation.py              # KNN par pôle (k=5) + replis temporel/moyenne
│   ├── projection.py              # 4 modèles, backtest roulant, fiabilité
│   ├── quality.py                 # Score global, complétude, validité, fraîcheur
│   ├── snapshots.py               # Snapshots versionnés, manifeste, rollback
│   ├── export.py                  # 6 exports JSON + bascule atomique
│   ├── config.py                  # Indicateurs, pôles, seuils de qualité
│   └── main.py                    # CLI : all | pipeline | impute | project | ...
│
├── transform/                     # Projet dbt (DuckDB)
│   ├── dbt_project.yml
│   ├── profiles.yml
│   └── models/
│       ├── staging/               # 10 modèles stg_<source>__observations
│       ├── intermediate/          # int_observations_unified (union + priorités)
│       └── marts/                 # mart_country_indicator_year (table de faits)
│
├── orchestration/                 # Définitions Dagster (assets, jobs, schedules)
│
├── semantic/                      # Couche sémantique déterministe
│   ├── aliases.py                 # Alias pays, indicateurs, concepts
│   ├── catalog.py                 # Catalogue des indicateurs et pôles
│   ├── resolver.py                # Résolution pays / indicateur / ambiguïtés
│   └── text.py                    # Normalisation du texte (FR/EN, accents)
│
├── analytics/                     # Analytics Engine déterministe (sans LLM)
│   ├── formulas.py                # Croissance, variation, corrélation, agrégats
│   ├── scores.py                  # Scores et rangs du digital twin pays
│   └── metadata.py                # Métadonnées et définitions des indicateurs
│
├── visualization/                 # Visualization Engine
│   ├── spec.py                    # Spec JSON v1, 15 types, validations strictes
│   ├── builders.py                # Constructeurs de specs (dont pie, histogram, box)
│   ├── recommend.py               # Recommandation automatique du type (kind=auto)
│   ├── mutation.py                # Mutations conversationnelles re-validées
│   ├── palette.py                 # Palettes accessibles clair / sombre
│   ├── format.py                  # Formats de nombres, unités, pourcentages
│   └── export.py                  # Export CSV / tableau de secours
│
├── agent/                         # Cœur conversationnel (sans dépendance HTTP)
│   ├── graph.py                   # Boucle LangGraph, exécution d'outils, cache
│   ├── service.py                 # Service, streaming progressif, grounding
│   ├── prompts.py                 # Prompts système FR/EN, réponses prudentes
│   ├── grounding.py               # Validation numérique des réponses
│   ├── fallback.py                # Fallback intelligent sans chiffre non vérifié
│   ├── guard.py                   # Garde-fous d'entrée/sortie
│   ├── smalltalk.py               # Salutations, remerciements, typos tolérées
│   ├── clarify.py                 # Demandes de clarification déterministes
│   ├── language.py                # Détection FR / EN
│   ├── citations.py               # Citations structurées (dont sources web)
│   ├── followup.py                # Suivi de conversation
│   ├── memory.py                  # Sessions bornées, isolées par jeton
│   ├── schemas.py                 # Schémas de réponse
│   └── tool_cache.py              # Cache TTL 90 s des outils, clé = snapshot
│
├── api/                           # Application FastAPI
│   ├── main.py                    # App, middlewares, sécurité, routeurs
│   ├── routes/
│   │   ├── agent.py               # /agent/chat et /agent/chat/stream (SSE)
│   │   ├── v1.py                  # /v1/meta, intelligence pays, copilote
│   │   ├── indicators.py          # /indicators
│   │   ├── countries.py           # /countries
│   │   ├── data.py                # /data/{indicator_code}
│   │   ├── projections.py         # /projections/{indicator_code}
│   │   ├── export.py              # /export/{indicator_code}, /export/bundle
│   │   └── health.py              # /health, /health/live, /health/ready, /metrics
│   ├── agent_tools.py             # 19 outils LLM + mutations de graphiques
│   ├── copilot.py                 # Copilote déterministe (sans LLM)
│   ├── sql_guard.py               # Validation AST SQLGlot + exécution bornée
│   ├── llm.py                     # Gemini / Groq, retries, streaming, tokens
│   ├── db.py                      # Résolution snapshot + DuckDB lecture seule
│   ├── cache.py                   # Cache de réponses GET indexé par version
│   ├── budget.py                  # Budget quotidien de tokens LLM
│   ├── limiter.py                 # Quotas slowapi (IP, session)
│   ├── security.py                # Clés API, scopes, en-têtes, CSP
│   ├── audit.py                   # Journal d'audit JSON sans contenu sensible
│   ├── observability.py           # Logs structurés, métriques Prometheus
│   ├── knowledge.py               # Recherche BM25 dans la documentation
│   ├── reference_search.py        # Contexte encyclopédique Wikipédia FR/EN
│   ├── intelligence.py            # Digital twin pays (scores, rangs, séries)
│   ├── models.py · utils.py
│   └── Dockerfile                 # Image API (entrepôt + snapshot intégrés)
│
├── frontend/                      # Application Next.js 15 indépendante
│   ├── src/app/                   # App Router : layout, page, styles globaux
│   ├── src/components/            # AgentWorkspace, ChatPanel, ChartCard,
│   │                              #   ObsidianChart, CopyButton, MarkdownText,
│   │                              #   Sidebar, KpiCards, DataTable, Icons…
│   ├── src/charts/                # Options ECharts (15 types), GeoJSON Afrique,
│   │                              #   export PNG/SVG/CSV, palettes
│   ├── src/api/                   # Client HTTP + types de la spec
│   ├── src/i18n/                  # Traductions FR / EN
│   ├── src/lib/                   # Presse-papiers, session, stockage, formats
│   ├── src/styles/                # Tokens de design, base, composants
│   ├── Dockerfile                 # Image Next.js de production
│   └── tests/                     # Tests de specs (Vitest, historiques)
│
├── tests/                         # 43 fichiers de tests pytest
├── scripts/                       # benchmark.py, loadtest.py, seed_dbt_fixtures.py
├── benchmarks/                    # corpus.json (questions FR/EN) + baseline v1.0.0
├── docs/
│   ├── assets/diagrams/           # Schémas SVG du README (sources éditables)
│   ├── assets/screenshots/        # Captures d'écran de l'application
│   └── audit/                     # Rapports par phase, contrat de données, dette
├── audit/                         # Rapport d'audit de sécurité
├── .github/workflows/             # ci.yml, etl.yml, keep-alive.yml
├── render.yaml                    # Blueprint Render (service + web)
├── pyproject.toml                 # Dépendances, configuration Ruff
├── requirements*.txt              # requirements, agent, ingest, transform, dev…
├── .env.example                   # Toutes les variables d'environnement
├── DEPLOY.md · SECURITY.md · CHANGELOG.md
└── README.md
```

---

## Le pipeline de données

### Sources officielles

| Source | Connecteur | Exemples de séries |
|---|---|---|
| **Banque mondiale** | `ingest/sources/worldbank.py` | 96 indicateurs WDI (PIB, inflation, santé, éducation, énergie…) |
| **FMI — WEO** | `imf_weo.py` | Croissance, dette publique, balance courante |
| **FAOSTAT** | `faostat.py` | Production agricole, sécurité alimentaire |
| **ILOSTAT** | `ilostat.py` | Emploi, chômage, participation |
| **UNESCO** | `unesco.py` | Alphabétisation, scolarisation |
| **UNICEF** | `unicef.py` | Mortalité infantile, protection de l'enfance |
| **OMS** | `who.py` | Espérance de vie, dépenses de santé |
| **UIT** | `itu.py` | Internet, mobile, connectivité |
| **BAD** | `afdb.py` | Indicateurs de développement africains |
| **UN Comtrade** | `comtrade.py` | Commerce international |
| **Données publiques** | `public_data.py` | Séries complémentaires |

Chaque exécution remplace les faits **par indicateur** : un incident réseau sur
une source ne peut pas effacer les séries des autres. Les réponses brutes sont
conservées dans `data/raw/` (Parquet/JSON millésimés) et peuvent être rejouées
sans re-télécharger.

### Étapes et commandes

```bash
python -m pipeline.main all        # collecte, transforme, impute, projette, publie un snapshot
python -m pipeline.main pipeline   # collecte + transformation uniquement
python -m pipeline.main impute     # imputation KNN par pôle
python -m pipeline.main project    # projections + backtest
python -m pipeline.main quality    # rapport de qualité
python -m pipeline.main export     # exporte et publie un nouveau snapshot versionné
python -m pipeline.main snapshots  # liste les snapshots et le courant
python -m pipeline.main rollback <version>
```

L'ingestion peut aussi être pilotée séparément :

```bash
python -m ingest --sources worldbank,imf_weo --start-year 2000
```

### Imputation, projections et qualité

- **Imputation KNN** — `KNNImputer` (k = 5, distance) entraîné par pôle sur les
  observations réelles, pour **tous les indicateurs chargés** (WDI et sources
  secondaires). Sont comblées les lignes `NULL` déclarées par la source et les
  années absentes entre la première observation d'un pays et la dernière année
  observée de l'indicateur. Si aucune variable du pôle n'est disponible, repli
  sur l'interpolation temporelle du pays (`*_time_interp`) puis sur la moyenne
  de colonne (`*_mean_fallback`). Chaque valeur imputée est marquée
  `is_imputed: true` avec sa méthode : elle reste distinguable d'une observation
  officielle dans l'API comme dans le dashboard.
- **Projections** — quatre modèles déterministes (naïve, dérive, linéaire,
  linéaire amortie) en compétition par backtest roulant sur 3 origines, pour tous
  les indicateurs observés. L'horizon de 5 ans démarre à l'année suivant la
  dernière observation de chaque série (`base_year + 1`), avec seuils de
  fiabilité (MASE ≤ 0,95, historique ≥ 10 ans, base ≤ 2 ans) et enveloppe de
  plausibilité ×3 exposés dans la table `projections`.
- **Qualité** — seuils de plausibilité par indicateur, détection d'aberrations,
  score global (complétude 35 %, validité 35 %, fraîcheur 30 %) et rapport de
  couverture publié avec chaque export.

---

## Le modèle de données

<p align="center">
  <img src="docs/assets/diagrams/data-model.svg" alt="Schéma en étoile DuckDB" width="100%">
</p>

Schéma en étoile dans `data/warehouse.duckdb` :

| Table | Rôle | Lignes (ordre de grandeur) |
|---|---|---|
| `dim_country` | 54 pays africains : ISO3, ISO2, nom, région, niveau de revenu, capitale, coordonnées | 54 |
| `dim_indicator` | Catalogue : code officiel, nom, pôle, unité, nom court (`short_name`) | 124 |
| `dim_date` | Axe temporel : année, décennie, indicateur de récence | 95 |
| `fact_indicators` | Une ligne par (pays, indicateur, année) : `value`, `yoy_change`, `is_imputed`, `imputation_method`, `extracted_at` | ≈ 170 000 |
| `projections` | Prévisions par pays et indicateur : valeur, méthode, MASE, intervalles 80/95 %, `is_reliable`, `base_year`, `is_plausible` | ≈ 23 000 |

Les colonnes clés de `fact_indicators` sont `country_key`, `indicator_key` et
`date_key` (jointures assurées par le code et les tests ; aucune clé étrangère
déclarée dans DuckDB). Les **dix pôles** publiés sont : Économie, Santé,
Éducation, Infrastructure, Agriculture, Travail & emploi, Environnement,
Gouvernance, Démographie et Commerce & industrie. L'ordre et les libellés vivent
dans `pipeline/config.py` (`POLES`) ; le dashboard dérive ses sélecteurs et ses
cartes directement de `indicators.json`, donc un nouveau pôle exporté par l'agent
apparaît sans modification du site.

### Les 6 exports JSON

| Fichier | Contenu | Taille indicative |
|---|---|---|
| `indicators.json` | Catalogue groupé par pôle : code, nom, unité, `short_name`, couverture | ~25 Ko |
| `country_profiles.json` | Profils pays : dernières valeurs, tendances, provenance | ~8,4 Mo |
| `rankings.json` | Classements continentaux par indicateur (dernier point non nul par pays) | ~772 Ko |
| `summary_stats.json` | Statistiques agrégées de la dernière coupe transversale | ~44 Ko |
| `projections.json` | Projections ML et intervalles 80/95 %, drapeaux de fiabilité | ~4,1 Mo |
| `quality_report.json` | Complétude, validité, fraîcheur, valeurs imputées, anomalies | ~139 Ko |

Le contrat détaillé (types, invariants, sémantique des statuts) est documenté
dans [`docs/audit/DATA_CONTRACT.md`](docs/audit/DATA_CONTRACT.md).

---

## Les snapshots versionnés

<p align="center">
  <img src="docs/assets/diagrams/snapshots.svg" alt="Cycle de vie des snapshots versionnés" width="100%">
</p>

Chaque `export` (et `all`) construit un snapshot **immuable** sous `SNAPSHOT_DIR`
(défaut `data/snapshots/`), puis le publie de façon **atomique** :

```text
data/snapshots/
  current.json                  # pointeur atomique : version + sha256 DuckDB
  <version>/                    # ex. 20261222T004307674685Z
    manifest.json               # schema_version, version, generated_at, status,
                                # sha256 (DuckDB + 6 exports), métadonnées qualité
    warehouse.duckdb            # entrepôt exact utilisé pour les exports
    exports/                    # indicators, country_profiles, rankings,
                                # summary_stats, projections, quality_report
```

- **Manifeste** (`schema_version: "1"`) : `status` vaut `candidate`, `published`
  ou `failed` ; `sha256` porte le condensat du fichier DuckDB et de chacun des
  six JSON ; `quality` reprend score global, scores par dimension et couverture.
- **Publication atomique** : les six exports et le rapport qualité sont écrits
  dans un répertoire de staging caché avec le fichier DuckDB, puis checksumés et
  renommés en `candidate`. La bascule copie les six JSON dans
  `DASHBOARD_DATA_DIR` (remplacement fichier par fichier avec sauvegarde et
  restauration en cas d'échec), passe le manifeste à `published` et remplace
  `current.json` — seul point de commit. Une panne pendant l'export ou la
  bascule laisse l'ancien jeu intact et enregistre un manifeste `failed` ou
  `candidate` non courant.
- **Résolution API** (`api/db.py`) : si `current.json` existe, chaque connexion
  ouvre en lecture seule le `warehouse.duckdb` du snapshot après validation du
  manifeste et des checksums ; la résolution est mise en cache par version et
  invalidée dès que le pointeur change. Un pointeur corrompu, un snapshot
  incomplet ou un checksum erroné est refusé en `503`, jamais servi. Sans
  pointeur, l'API ouvre `data/warehouse.duckdb` (mode historique local).
- **Rollback** : `python -m pipeline.main rollback <version>` (ou
  `python -m pipeline.snapshots rollback <version>`) revalide le snapshot cible
  puis rebascule `current.json` et les six JSON de `DASHBOARD_DATA_DIR` ; les
  snapshots corrompus, incomplets, `failed` ou inconnus sont refusés.
- **Rétention** : `SNAPSHOT_RETENTION` (défaut `5`, `0` = illimité) ne conserve
  que les N derniers snapshots publiés ; les candidats et échecs sont nettoyés
  à la publication suivante.
- **Exposition** : `/health` et `/v1/meta` renvoient un objet `snapshot`
  (`version`, `generated_at`, `checksum` court de 12 caractères, `status`), et
  `/health` lit le score qualité du snapshot servi.

---

## Le service applicatif

Le service FastAPI alimente l'application web, les exports et le copilote. Ses
points d'entrée techniques sont regroupés ci-dessous pour l'exploitation et les
tests de cohérence.

<details>
<summary><b>Annexe technique — points d'entrée du service</b></summary>

| Méthode | Route | Scope clé | Description |
|---|---|---|---|
| `GET` | `/` | — | Identité du service et version |
| `GET` | `/health` | `read` | Santé, compteurs, qualité et snapshot servi (version, date, checksum court) |
| `GET` | `/health/live` | — | Sonde de liveness (processus vivant), publique |
| `GET` | `/health/ready` | — | Sonde de readiness (snapshot résolu + DuckDB répond), publique |
| `GET` | `/metrics` | jeton dédié | Métriques texte Prometheus (`METRICS_ENABLED`, `METRICS_TOKEN`) |
| `GET` | `/v1/meta` | `read` | Métadonnées : sources, pôles, couverture et snapshot servi |
| `GET` | `/v1/countries/{iso3}/intelligence` | `read` | Digital twin : scores, rangs, séries, projections |
| `POST` | `/v1/copilot/ask` | `agent` | Copilote déterministe (sans LLM) |
| `GET` | `/indicators` | `read` | Catalogue des indicateurs groupés par pôle (`?pole=`) |
| `GET` | `/countries` | `read` | Les 54 pays (`?region=`) |
| `GET` | `/data/{indicator_code}` | `read` | Série historique (`?country=`, `?year_from=`, `?year_to=`, `?include_imputed=`, pagination `?limit=&offset=`) |
| `GET` | `/projections/{indicator_code}` | `read` | Projections (`?country=`, `?reliable_only=`, pagination `?limit=&offset=`) |
| `GET` | `/export/{indicator_code}` | `export` | Export CSV / XLSX / DTA / SAV / Parquet |
| `GET` | `/export/bundle` | `export` | Export multi-indicateurs CSV / XLSX / Parquet |
| `POST` | `/agent/chat` | `agent` | Agent conversationnel (LLM + outils) |
| `POST` | `/agent/chat/stream` | `agent` | Même agent, en streaming SSE |

</details>

### Sécurité

- **Clés API optionnelles** avec scopes (`X-API-Key` ou `Authorization: Bearer`,
  `API_KEYS=<clé>:read+export,...`, `REQUIRE_API_KEY=1` pour tout exiger).
- **CORS explicite** (`ALLOWED_ORIGINS`), en-têtes de sécurité, CSP stricte,
  `TrustedHostMiddleware` (`ALLOWED_HOSTS`), corps borné
  (`MAX_REQUEST_BODY_BYTES`, 64 Ko).
- **Quotas** par IP et par session (`slowapi`, `RATE_LIMIT_DEFAULT=120/minute`),
  stockage mémoire ou Redis (`RATE_LIMIT_STORAGE_URI`).
- **Budget quotidien de tokens LLM** (`DAILY_TOKEN_BUDGET`, défaut 1 000 000) :
  au-delà, `/agent/chat` et `/agent/chat/stream` répondent `429`
  (`code: token_budget_exhausted`, `Retry-After` jusqu'à minuit UTC) sans
  appeler le fournisseur.
- **Journal d'audit** (`api/audit.py`, logger `api.audit`) : chaque appel
  `/agent/*`, `/export/*`, `/v1/copilot/*` et chaque refus `401/403/429` produit
  une ligne JSON (action, route, statut, type d'auth, empreinte SHA-256 courte
  de la clé, scopes, IP, `request_id`) — jamais la clé, le message ni le corps.
- **Garde-fou SQL** : `run_sql` n'accepte qu'une requête `SELECT`/`WITH` validée
  par AST SQLGlot (liste blanche de nœuds et fonctions, cinq tables autorisées +
  CTE, aucun commentaire, aucun accès fichier/schéma externe), exécutée avec
  `enable_external_access=false`, timeout 5 s, 256 Mo, 2 threads et plafond de
  200 lignes / 100 colonnes.

### Performance et observabilité

- **Cache de réponses indexé par version** (`api/cache.py`) : les GET de lecture
  (`/indicators`, `/countries`, `/data/*`, `/projections/*`, `/v1/meta`,
  `/v1/countries/*/intelligence`) sont mémorisés en mémoire (LRU bornée,
  `API_CACHE_TTL_SECONDS` défaut 60, `API_CACHE_MAX_ENTRIES` défaut 128) sous
  une clé `(version de snapshot, checksum, endpoint, paramètres)`. Tout
  changement de pointeur invalide l'ensemble ; un hit n'ouvre aucune connexion
  DuckDB.
- **Connexions DuckDB** : ouvertes paresseusement à la première requête et
  refermées en fin de requête (aucun pool persistant : les fichiers des anciens
  snapshots restent supprimables par la rétention, y compris sous Windows).
- **Compression** : gzip sélectif (`GZIP_MINIMUM_SIZE`, défaut 500 octets) ; SSE
  et formats déjà compressés exclus.
- **Logs structurés** (`LOG_FORMAT=json`) : une ligne JSON par événement,
  corrélée par `request_id` (écho assaini de `X-Request-ID`). Événements :
  `http_request`, `llm_call`, `llm_retry`, `llm_fallback`, `agent_turn`, `audit`.
- **Métriques Prometheus** (`GET /metrics`) : requêtes HTTP et latence, appels
  LLM et tokens par fournisseur-modèle, exécutions SQL, appels d'outils,
  hits/misses du cache, budget tokens, informations snapshot et build.
- **Sondes** : `/health/live` (toujours `200`) et `/health/ready` (`200` si le
  snapshot servi est valide et DuckDB répond, `503` sinon).

---

## Le copilote IA

<p align="center">
  <img src="docs/assets/diagrams/agent-flow.svg" alt="Flux du copilote, du message à la réponse vérifiée" width="100%">
</p>

L'agent expose **19 outils** au modèle, répartis en quatre familles, et s'appuie
sur une boucle **LangGraph** bornée. Sans clé LLM, `/agent/chat` répond `503`
mais `/v1/copilot/ask` reste disponible : c'est le moteur déterministe,
utilisable hors ligne.

### Les 19 outils

| Famille | Outils |
|---|---|
| **Exploration (7)** | `list_indicators`, `list_countries`, `get_country_profile`, `get_indicator_timeseries`, `get_indicator_ranking`, `compare_countries`, `get_projections` |
| **Analyse (8)** | `get_indicator_growth`, `get_regional_aggregate`, `get_correlation`, `get_outliers`, `get_top_movers`, `get_coverage`, `get_country_intelligence`, `get_data_quality` |
| **Production (1)** | `make_chart` — 15 types validés, `kind="auto"` pour la recommandation, `base_chart` + `modification` pour muter une spec existante |
| **Connaissance (3)** | `search_documentation` (BM25 sur la documentation), `search_reference` (contexte encyclopédique Wikipédia FR/EN, cache TTL/LRU, timeout court), `run_sql` (SELECT/WITH en lecture seule) |

**Boucle et garde-fous :**

- Outils enchaînés dans une même question ; réponse en **français ou en anglais**
  selon la langue de la question ; suivi de conversation via `conversation_id`
  optionnel ou `history` borné.
- `MAX_TOOL_ROUNDS = 6`, `MAX_TOOL_CALLS = 12`, `MAX_HISTORY_MESSAGES = 16`,
  `MAX_TOKENS = 2200`, sorties d'outils tronquées (`AGENT_*` pour ajuster).
- **Cache d'outils** (`agent/tool_cache.py`) : TTL 90 s, 256 entrées, clé
  `nom:args`, indexé par version de snapshot ; seuls les outils en lecture sont
  mis en cache, sur une connexion DuckDB de type `LazyConnection`.
- **Sorties d'outils non fiables** : encadrées par un marqueur
  `__untrusted_data__` et tronquées avant d'être renvoyées au modèle ; les
  arguments d'outils et les specs de graphique sont validés côté serveur.
- **Prompt compact** : la spec `make_chart` envoyée au LLM est allégée
  (`_compact_tool_result`) pour réduire la latence et les tokens.
- **Mémoire bornée** : sessions en RAM (TTL 30 min, 500 sessions max en éviction
  LRU, 16 messages max par session, contenus tronqués), enregistrées uniquement
  après un tour réussi. La clé est le couple `(session_token, conversation_id)` :
  le jeton opaque `session_token` (corps, en-tête `X-Session-Token` ou paramètre
  `?session_token=`, motif `[A-Za-z0-9_-]{8,64}`) isole la mémoire entre sessions
  navigateur et sert aussi de clé de quota. Mono-instance par défaut ; une
  architecture multi-instances nécessitera un stockage partagé (Redis).
- **Références externes** : pour les questions générales hors entrepôt
  (concepts, institutions, histoire), `search_reference` interroge Wikipédia
  FR/EN ; le prompt impose de distinguer les deux sources et de citer la source
  externe (titre + URL) via des citations dynamiques `web::<label>::<url>`
  (kind `web`). En cas d'échec réseau, l'outil renvoie `reference_unavailable`
  et l'agent indique honnêtement qu'il ne peut pas vérifier le point.
- **Citations** : chaque réponse factuelle renvoie des citations (indicateur,
  pays, année, source).

### Le Visualization Engine : 15 types de graphiques

Le module `visualization/` décrit chaque graphique par une **spec JSON
versionnée** (`schema_version: "1"`), validée strictement côté serveur : champs
inconnus refusés, données non vides et séries alignées, unités portées par la
spec, statut `observed` / `imputed` / `mixed` / `projected_reliable`, aucune
chaîne JavaScript ni attribut `on*=`, axes non tronqués par défaut ou
`truncate_axes: true` explicite. Les couleurs viennent de palettes accessibles
clair/sombre (`light`/`dark`), jamais du modèle. Le frontend consomme ces specs
telles quelles : ECharts pour les graphiques, composants React pour `kpi` et
`table`, aucun code évalué.

| Famille | Types |
|---|---|
| **Tendances** | `line`, `area` |
| **Comparaisons** | `bar` (verticale ou horizontale), `stacked_bar`, `radar`, `heatmap` |
| **Relations** | `scatter`, `bubble` |
| **Composition** | `pie` (camembert / donut), `treemap` |
| **Distribution** | `histogram`, `box` (boîte à moustache) |
| **Géographie** | `choropleth` |
| **Synthèse** | `kpi`, `table` |

- **Recommandation automatique** (`kind="auto"`) : `part_to_whole` → `pie`,
  `distribution` → `histogram`, tendance → `line`/`area`, comparaison →
  `bar`/`stacked_bar`, etc.
- **Mutations conversationnelles** : « camembert / pie / donut » → `pie`,
  « boîte à moustache / box plot » → `box`, « histogramme » → `histogram`,
  « ajoute le Ghana », « en barres horizontales », « en milliards »,
  « tri croissant »… La spec résultante est toujours re-validée ; les changements
  de type vers `pie` / `histogram` / `box` sont régénérés depuis l'entrepôt
  lorsque la provenance `indicator` existe.
- **Détails des nouveaux types** :
  - `pie` : une seule série, valeurs ≥ 0, au moins une > 0, négatifs rejetés.
  - `histogram` : distribution des pays par classes (règle de Sturges / √n,
    8 classes max), effectifs ≥ 0.
  - `box` : pays explicites → une boîte par pays sur les années ; sinon une
    boîte par année sur le top des pays. Quantiles interpolés et outliers selon
    Tukey (1,5 × IQR), ordre `min ≤ q1 ≤ médiane ≤ q3 ≤ max`.
- **Export de secours** CSV/tableau pour tous les types (formules tableur
  neutralisées), et export **PNG / SVG** côté frontend pour les types rendus par
  ECharts (`kpi` et `table` n'exportent qu'en CSV).

### Grounding numérique et fallback intelligent

La fiabilité est la contrainte première du copilote :

1. **Validation stricte** (`validate_reply`) : chaque nombre de la réponse est
   comparé aux résultats des outils. En cas d'écart, une tentative de correction
   structurée (JSON schema) est demandée au modèle.
2. **Fallback intelligent** (`agent/fallback.py`) : si la correction échoue, la
   réponse n'est jamais remplacée par un refus sec. Les phrases non vérifiées
   sont retirées (`strip_ungrounded_sentences`) et la réponse est reconstruite à
   partir d'un résumé factuel des résultats d'outils (`summarize_tool_results`).
   Les réponses prudentes bilingues (« Je ne peux pas encore confirmer ce
   chiffre… » / « I cannot confirm that figure… ») restent un dernier recours
   encadré.
3. **Aucun chiffre non vérifié** n'est présenté comme réponse finale ; un
   avertissement `numeric_grounding_failed` peut être émis dans `warnings`.

### Streaming SSE progressif

`POST /agent/chat/stream` émet des événements `delta`, `replace`, `tool`,
`chart`, `heartbeat` (keep-alive), `done` (réponse, citations, journal,
graphiques, `warnings` / `conversation_id` si présents) et `error` normalisé
(`code`, `message`, `request_id`, aucune erreur brute ni clé).

Avec `progressive: true`, les phrases complètes déjà vérifiées numériquement
sont émises en `delta` pendant que le modèle écrit ; en cas de correction
numérique, un événement `replace` remplace le texte affiché et **`done.reply`
reste la réponse finale autoritaire**. La déconnexion client annule le tour en
cours.

### Small talk, ambiguïté et mémoire

- **Salutations, remerciements, au revoir, questions de présentation** (« que
  sais-tu faire ? ») : réponse instantanée bilingue **sans appel LLM ni outil**,
  avec les mêmes contrôles d'origine, de quota et de mémoire de session.
  Variantes et fautes de frappe tolérées (`slt`, `salu`, `saluuut`, `bjr`,
  `bsr`, `cc`, `plop`, `yop`, `wesh`, `howdy`, `bonjours`…), normalisation des
  répétitions (≥ 3) et tolérance d'une distance d'édition par mot
  (`_fuzzy_greeting`) ; les phrases comme « bonjour à tous » sont reconnues, et
  une vraie question contenant « bonjour » reste traitée comme une question.
- **Ambiguïté** : une mention ambiguë (« Congo », « CO2 ») déclenche une demande
  de clarification déterministe via la couche sémantique, sans appel LLM.
- **Langue** : détection automatique FR/EN de la question et de la réponse.

---

## Le frontend

Le frontend est une application **indépendante** dans `frontend/` (Next.js 15
App Router + React 19 + TypeScript strict + ECharts 6 + Tailwind CSS 4). Il vit
dans ce dépôt sans modifier ni partager de code avec le dashboard
`opendataviz-pipeline` ; seule l'API est appelée (`/health`,
`/agent/chat/stream` en SSE).

- **Parcours** : question → streaming SSE progressif (réponse, outils,
  graphiques) → réponse markdown sûre → citations sources cliquables (y compris
  les sources externes `web`) → état d'erreur → bouton Arrêter → Studio latéral
  (graphiques et sources) → bascule FR/EN.
- **Mémoire isolée par session** : l'historique des conversations est stocké en
  `sessionStorage` et purgé à la fermeture de l'onglet ; l'ancienne clé locale
  `odv-agent-terminal-v2` est supprimée au démarrage. Un jeton aléatoire par
  session (`sess_…`, généré via `crypto`) est envoyé dans le corps
  (`session_token`) et en paramètre d'URL pour le quota par session, sans
  en-tête personnalisé qui déclencherait un préflight CORS.
- **Copie et téléchargement** : petite icône de copie seule (façon
  ChatGPT/Claude/Copilot, sans libellé visible) sur chaque message utilisateur,
  chaque réponse et sur l'analyse complète (avec sources) ; export de l'analyse
  et de chaque réponse en `.txt`. Presse-papiers avec repli `execCommand` et
  passage temporaire de l'icône en coche. Les graphiques s'exportent en **CSV,
  PNG et SVG**.
- **Interface** : mise en page souple inspirée des copilotes modernes (bulles
  utilisateur arrondies, réponses sans cadre, cartes de suggestion et de
  graphiques arrondies avec ombres douces, composer flottant, transitions
  discrètes), identité OpenDataViz conservée (bleu cobalt, Space Grotesk, IBM
  Plex Mono).
- **Zone d'écriture dynamique** : la zone de saisie s'agrandit automatiquement
  avec le texte (jusqu'à 144 px, puis défilement interne) et revient à sa taille
  initiale après envoi.
- **Visualisation** : rendu des 15 types de la spec validée v1 à partir du seul
  JSON validé, sans évaluer de code. `choropleth` utilise ECharts + GeoJSON
  Afrique embarqué. Plein écran, badges de statut des données (observé / imputé
  / projeté, axe tronqué assumé, séries incomplètes).
- **Configuration** : seule la variable de build publique
  `NEXT_PUBLIC_API_BASE_URL` est utilisée (défaut local
  `http://127.0.0.1:8000`). Aucune clé LLM n'est jamais présente dans le bundle.

```bash
cd frontend
npm ci
npm run dev          # http://127.0.0.1:5173
npm run typecheck    # TypeScript strict
npm run build        # build Next.js de production
npm run start        # sert le build Next.js (serveur Node)
```

---

## Démarrage rapide

Prérequis : **Python 3.12+** (et **Node 22+** pour le frontend).

```bash
python -m venv .venv
source .venv/bin/activate        # Windows : .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # puis renseigner les clés LLM si besoin

# 1. Construire l'entrepôt et publier les JSON
python -m pipeline.main all

# 2. Lancer le service applicatif
uvicorn api.main:app --reload --port 8000

# 3. Lancer le frontend (dans un autre terminal)
cd frontend
npm ci
npm run dev
```

| Service | URL locale |
|---|---|
| Application web | <http://127.0.0.1:5173> |
| Service applicatif | <http://127.0.0.1:8000> |
| Santé | <http://127.0.0.1:8000/health> |
| Métriques | <http://127.0.0.1:8000/metrics> |

> Sur Windows, définir `PYTHONUTF8=1` et `PYTHONIOENCODING=utf-8` évite les
> erreurs d'encodage pendant l'export.

**Avec Docker :**

```bash
docker build -f api/Dockerfile -t opendataviz-agent-api .
docker run --rm -p 8000:8000 --env-file .env opendataviz-agent-api

docker build -f frontend/Dockerfile \
  --build-arg NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000 \
  -t opendataviz-agent-web ./frontend
docker run --rm -p 3000:3000 opendataviz-agent-web
```

> L'image API construit l'entrepôt et un snapshot frais **au build**
> (`python -m pipeline.main all`), ce qui nécessite un accès réseau aux API
> sources pendant `docker build`.

---

## Variables d'environnement

Liste complète et commentée : [`.env.example`](.env.example) et
[`frontend/.env.example`](frontend/.env.example). Aucune clé LLM ne doit être
exposée via des variables `NEXT_PUBLIC_*`.

### LLM et agent

| Clé | Défaut | Rôle |
|---|---|---|
| `GROQ_API_KEY` | — | Clé Groq |
| `GEMINI_API_KEY` | — | Clé Gemini (SDK officiel `google-genai`) |
| `LLM_PROVIDER` | `groq` | `groq` ou `gemini` |
| `LLM_MODEL` | `openai/gpt-oss-120b` | Modèle Groq (n'affecte pas Gemini) |
| `GEMINI_MODEL` | — | Modèle Gemini, obligatoire si `LLM_PROVIDER=gemini` |
| `GEMINI_FALLBACK_MODEL` | — | Modèle Gemini de secours optionnel |
| `GEMINI_THINKING_LEVEL` | `low` | Niveau de réflexion Gemini 3 (`minimal`, `low`, `medium`, `high`, `off`) ; plus bas = premier token plus rapide |
| `LLM_TIMEOUT_SECONDS` | `30` | Timeout d'un appel LLM |
| `LLM_STREAM_TIMEOUT_SECONDS` | `60` | Timeout d'un appel LLM en streaming |
| `LLM_MAX_RETRIES` | `2` | Retries par modèle sur 429/5xx/timeout |
| `SQL_TIMEOUT_SECONDS` | `5` | Timeout d'exécution de `run_sql` |
| `SQL_MEMORY_LIMIT` | `256MB` | Plafond mémoire DuckDB appliqué par `run_sql` |
| `SQL_THREADS` | `2` | Plafond de threads DuckDB appliqué par `run_sql` |
| `AGENT_SITE_ONLY` | `1` | Réserve l'agent à l'origine du site |
| `AGENT_MAX_TOOL_ROUNDS` | `6` | Tours d'outils max par question |
| `AGENT_MAX_TOOL_CALLS` | `12` | Appels d'outils max par question |
| `AGENT_MAX_TOKENS` | `2200` | Tokens de sortie max par appel LLM |
| `AGENT_MAX_HISTORY_MESSAGES` | `16` | Messages d'historique max |
| `AGENT_MAX_TOOL_OUTPUT_CHARS` | `24000` | Taille max d'une sortie d'outil renvoyée au modèle |
| `AGENT_SESSION_TTL_SECONDS` | `1800` | TTL des sessions en mémoire |
| `AGENT_MAX_SESSIONS` | `500` | Sessions max en RAM (éviction LRU) |
| `AGENT_SESSION_MAX_MESSAGES` | `16` | Messages max par session |
| `AGENT_SSE_HEARTBEAT_SECONDS` | `15` | Intervalle du heartbeat SSE (`0` pour désactiver) |

### Service, sécurité et quotas

| Clé | Défaut | Rôle |
|---|---|---|
| `ALLOWED_ORIGINS` | `https://opendataviz-agent.onrender.com` + `https://opendataviz-agent-web.onrender.com` + `https://opendataviz.onrender.com` + `localhost:4321` + `localhost:5173` | Liste CORS explicite |
| `API_KEYS` | — | Clés acceptées, séparées par des virgules ; scopes optionnels `<clé>:read+export` (sans scope = tous) |
| `REQUIRE_API_KEY` | `0` | Exige une clé sur toutes les routes |
| `ALLOWED_HOSTS` | vide | Liste blanche d'hôtes (`TrustedHostMiddleware`) ; à renseigner en production |
| `ALLOW_WILDCARD_CORS` | `0` | Autorise `*` dans `ALLOWED_ORIGINS` (déconseillé) |
| `RATE_LIMIT_DEFAULT` | `120/minute` | Quota global |
| `RATE_LIMIT_STORAGE_URI` | `memory://` | Compteurs de quotas (Redis si multi-instances) |
| `MAX_REQUEST_BODY_BYTES` | `65536` | Taille maximale du corps de requête |
| `DAILY_TOKEN_BUDGET` | `1000000` | Budget quotidien de tokens LLM (`0` = illimité) |
| `TOKEN_BUDGET_STORAGE_URI` | = `RATE_LIMIT_STORAGE_URI` | Stockage Redis optionnel du compteur de tokens |
| `TRUST_PROXY_HEADERS` | `1` | Derrière un proxy TLS (Render) |
| `ENV` | vide | `production` active l'avertissement `ALLOWED_HOSTS` vide |

### Performance, observabilité et snapshots

| Clé | Défaut | Rôle |
|---|---|---|
| `API_CACHE_TTL_SECONDS` | `60` | TTL du cache de réponses GET (`0` = désactivé) |
| `API_CACHE_MAX_ENTRIES` | `128` | Entrées max du cache (LRU) |
| `GZIP_MINIMUM_SIZE` | `500` | Taille minimale avant compression gzip (`0` = désactivé) |
| `LOG_FORMAT` | `text` | `json` pour des logs structurés sur stderr |
| `LOG_LEVEL` | `INFO` | Niveau racine quand `LOG_FORMAT=json` |
| `METRICS_ENABLED` | `1` | Expose `GET /metrics` (`0` = 404) |
| `METRICS_TOKEN` | vide | Jeton `Bearer`/`X-API-Key` exigé sur `/metrics` s'il est défini |
| `DASHBOARD_DATA_DIR` | `data/export` | Dossier des JSON publiés (bascule atomique depuis le snapshot) |
| `SNAPSHOT_DIR` | `data/snapshots` | Stockage des snapshots versionnés et de `current.json` |
| `SNAPSHOT_RETENTION` | `5` | Nombre de snapshots publiés conservés (`0` = illimité) |
| `KEEPALIVE_SELF_PING_SECONDS` | `600` | Auto-ping interne de `/health/live` via `RENDER_EXTERNAL_URL` pour garder l'API éveillée (`0` = désactivé) |
| `KEEPALIVE_PUBLIC_URL` | `RENDER_EXTERNAL_URL` | URL publique de l'API pour le self-ping si la plateforme ne la fournit pas |
| `WB_END_YEAR` | année courante − 1 | Fin de la fenêtre World Bank |
| `NEXT_PUBLIC_API_BASE_URL` | `http://127.0.0.1:8000` (local) / URL API Render (prod) | *Frontend (build)* : URL de base de l'API, sans clé |

---

## Tests et qualité

```bash
pip install -r requirements-dev.txt
ruff check .
python -m pytest -q
```

La suite couvre le pipeline, l'imputation, les projections, l'export, les
snapshots versionnés (manifeste, checksums, panne simulée, bascule atomique,
rollback, refus des snapshots corrompus/incomplets, rétention, exposition
`/health` et `/v1/meta`, invalidation du cache par version), l'API, la
sécurité, le RAG, le garde-fou SQL, les outils de l'agent, le service
conversationnel (`agent/` : langue FR/EN, mémoire bornée et isolée par jeton de
session, validation des chiffres, fallback intelligent, small talk tolérant aux
typos, clarification, streaming SSE, références externes Wikipédia avec
transport mocké et citations `web`), l'accès concurrent à la mémoire et le
Visualization Engine (`visualization/` : 15 types, validations, palettes,
exports, recommandation, mutations).

**Phase 9** (`tests/test_phase9.py`, `tests/test_docs_sync.py`) : scopes de clés,
journal d'audit, budget tokens, cache par version de snapshot et invalidation,
compression gzip/SSE, métriques Prometheus, logs JSON corrélés, sondes,
pagination, alignement documentation ↔ code. Script de charge local :
`python scripts/loadtest.py` (seuils en tête de script, rapport dans
[`docs/audit/PHASE9_LOADTEST.md`](docs/audit/PHASE9_LOADTEST.md)).

**Frontend** : `npm run typecheck` et `npm run build` valident l'application
Next.js. Les anciens tests Vitest/Playwright sont conservés dans
`frontend/tests/` mais leurs dépendances ne sont pas installées dans le
`package.json` Next actuel.

### Intégration continue

Le workflow [`.github/workflows/ci.yml`](.github/workflows/ci.yml) s'exécute à
chaque push et pull request, avec quatre jobs :

| Job | Contenu |
|---|---|
| **Backend (Python 3.12)** | `ruff check .` puis `pytest -q` (ingestion incluse) |
| **dbt (DuckDB)** | Fixtures brutes générées (`scripts/seed_dbt_fixtures.py`) puis `dbt build` |
| **Orchestration (Dagster)** | Validation du graphe d'assets |
| **Security audit** | Audit des dépendances Python |

Le test `tests/test_docs_sync.py` vérifie automatiquement que toute variable
d'environnement lue dans `api/` ou `agent/` figure dans `.env.example`, que
chaque route HTTP exposée et chaque outil de l'agent sont documentés dans ce
README, et que l'ancienne origine du dashboard n'a pas réapparu.

---

## Déploiement et exploitation

Le service applicatif se déploie en service web Docker (`api/Dockerfile`) sur **Render Free** :
l'entrepôt, le snapshot publié (manifeste + DuckDB + six JSON) et le pointeur
`current.json` sont construits dans l'image. Le frontend est un **site statique
Render** (CDN global, export Next.js `NEXT_STATIC_EXPORT=1` → `frontend/out/`),
sans spin-down ni consommation d'heures d'instance. Le blueprint
[`render.yaml`](render.yaml) décrit l'API Docker et le site statique.

```text
Production
├── Web   : https://opendataviz-agent.onrender.com/      (site statique, CDN)
└── Service : https://opendataviz-agent-api.onrender.com/   (FastAPI, Docker)
              ├── /health  santé + snapshot + qualité
              └── /metrics Prometheus (jeton optionnel)
```

**Workflows GitHub Actions :**

| Workflow | Déclencheur | Rôle |
|---|---|---|
| `ci.yml` | push / pull request | Lint, tests, dbt, Dagster, audit de sécurité |
| `etl.yml` | chaque jour à **06:00 UTC** + manuel | `pipeline.main all`, commit du stamp, publication des JSON vers le dépôt du dashboard, redéploiement Render de l'API |
| `keep-alive.yml` | toutes les 5 minutes + manuel | Ping `/health/live` de l'API (3 tentatives) |

**Maintien éveillé Render** : un service web Free s'endort après ~15 min sans
trafic et le quota de **750 h d'instance/mois par workspace est partagé** entre
tous les services web Free (deux services 24/7 ≈ 1460 h épuiseraient le quota
et suspendraient les services). Le frontend est donc servi par un site statique
Render, qui **ne s'endort jamais** et ne consomme aucune heure d'instance ; seul
le service API est maintenu éveillé (≈ 730 h/mois, marge incluse), par trois
couches : un **auto-ping interne** (`api/keepalive.py`, appel de
`RENDER_EXTERNAL_URL/health/live` toutes les 10 min), le workflow
`keep-alive.yml` toutes les 5 minutes, et un moniteur externe gratuit
(cron-job.org, UptimeRobot) recommandé en primaire car le cron GitHub peut être
retardé de plusieurs heures. Détails et procédure de migration :
[`DEPLOY.md`](DEPLOY.md).

> Les workflows planifiés GitHub peuvent être désactivés après 60 jours sans
> activité du dépôt : le moniteur externe reste alors la garantie.

Détails de déploiement, rollback et migration statique : [`DEPLOY.md`](DEPLOY.md).
Politique de sécurité : [`SECURITY.md`](SECURITY.md).

---

## Documentation

| Document | Contenu |
|---|---|
| [`docs/audit/DATA_CONTRACT.md`](docs/audit/DATA_CONTRACT.md) | Contrat de données : schéma physique, invariants, métriques de référence, sémantique des statuts |
| [`docs/audit/ARCHITECTURE_AUDIT.md`](docs/audit/ARCHITECTURE_AUDIT.md) | Audit d'architecture complet |
| [`docs/audit/FEATURE_INVENTORY.md`](docs/audit/FEATURE_INVENTORY.md) | Inventaire des fonctionnalités |
| [`docs/audit/PHASE1_SEMANTIC_COVERAGE.md`](docs/audit/PHASE1_SEMANTIC_COVERAGE.md) | Couverture de la couche sémantique |
| [`docs/audit/PHASE2_LLM_PROVIDER.md`](docs/audit/PHASE2_LLM_PROVIDER.md) | Fournisseurs LLM et bascule |
| [`docs/audit/PHASE3_TEXT_TO_SQL.md`](docs/audit/PHASE3_TEXT_TO_SQL.md) | Text-to-SQL sécurisé (`run_sql`) |
| [`docs/audit/PHASE4_ANALYTICS_ENGINE.md`](docs/audit/PHASE4_ANALYTICS_ENGINE.md) | Analytics Engine déterministe |
| [`docs/audit/PHASE5_AGENT.md`](docs/audit/PHASE5_AGENT.md) | Agent conversationnel |
| [`docs/audit/PHASE6_VISUALIZATION_ENGINE.md`](docs/audit/PHASE6_VISUALIZATION_ENGINE.md) | Visualization Engine |
| [`docs/audit/PHASE7_FRONTEND.md`](docs/audit/PHASE7_FRONTEND.md) | Frontend Next.js |
| [`docs/audit/PHASE8_SNAPSHOTS.md`](docs/audit/PHASE8_SNAPSHOTS.md) | Snapshots versionnés |
| [`docs/audit/PHASE9_SECURITY_PERF_OPS.md`](docs/audit/PHASE9_SECURITY_PERF_OPS.md) · [`PHASE9_LOADTEST.md`](docs/audit/PHASE9_LOADTEST.md) | Sécurité, performance, exploitation, charge |
| [`docs/audit/PHASE10_BENCHMARK.md`](docs/audit/PHASE10_BENCHMARK.md) · [`PHASE10_RELEASE.md`](docs/audit/PHASE10_RELEASE.md) | Benchmark Text-to-SQL et release |
| [`docs/audit/SECURITY_AUDIT.md`](docs/audit/SECURITY_AUDIT.md) · [`TECHNICAL_DEBT.md`](docs/audit/TECHNICAL_DEBT.md) | Audit de sécurité et dette technique |
| [`CHANGELOG.md`](CHANGELOG.md) | Historique des versions |

Les schémas de ce README sont des **SVG sources** dans
[`docs/assets/diagrams/`](docs/assets/diagrams) (architecture, modèle de données,
flux de l'agent, cycle de vie des snapshots) et les captures dans
[`docs/assets/screenshots/`](docs/assets/screenshots). Ils peuvent être édités
directement ou régénérés sans dépendance.

---

## Feuille de route

- **Phase 10 — Benchmark Text-to-SQL** (en cours) : corpus de ≥ 100 questions
  FR/EN (`benchmarks/corpus.json`), script `scripts/benchmark.py`, objectif de
  rapport ≥ 95 %.
- **Graphiques** : les 15 types sont disponibles ; itérations prévues sur les
  recommandations et les mutations conversationnelles.
- **Multi-instances** : externalisation de la mémoire de session, du cache et
  des quotas dans Redis (déjà accepté par `RATE_LIMIT_STORAGE_URI` /
  `TOKEN_BUDGET_STORAGE_URI`).
- **Frontend** : site statique Render en production (voir [`DEPLOY.md`](DEPLOY.md))
  et réactivation d'une suite de tests navigateur.

---

## Licence

MIT — voir [LICENSE](LICENSE).

Version actuelle : **1.1.1 — « Sentinelle »** (22 décembre 2026). Historique complet dans
[`CHANGELOG.md`](CHANGELOG.md).

<div align="center">
  <sub>Construit avec soin pour rendre les données africaines lisibles, vérifiables et utiles.</sub>
</div>
