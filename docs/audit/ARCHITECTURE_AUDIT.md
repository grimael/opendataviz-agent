# Audit d'architecture — OpenDataViz Agent

- **Date :** 2026-12-19
- **Dépôt :** `grimael/opendataviz-agent` — branche `main`, HEAD `34bc2c6`
- **Périmètre :** code applicatif `ingest/`, `pipeline/`, `transform/`, `orchestration/`, `api/`, `scripts/`, `tests/`, CI/CD, documentation, données locales du warehouse et exports.
- **Méthode :** lecture complète des modules, inspection AST des fonctions/routes/outils, requêtes sur `data/warehouse.duckdb` (lecture seule), inspection des 6 JSON de `data/export/`, exécution de `pytest` et `ruff`, sondes SQL contrôlées, métadonnées GitHub/PyPI/npm pour les briques open source.
- **Limites :** aucune clé LLM n'est configurée localement → pas d'appel réel aux fournisseurs (testé uniquement par tests avec faux client) ; pas de test de charge ; pas de test d'intrusion externe ; l'API déployée sur Render n'a pas été re-testée pendant cette phase.
- **Statut Phase 0 :** audit terminé, **aucune modification du code applicatif ni du pipeline** n'a été effectuée. Seuls les documents `docs/audit/` ont été créés.

---

## 1. Synthèse exécutive

Le dépôt n'est pas un projet vide : c'est déjà une plateforme data + API fonctionnelle.

| Bloc | État constaté | Preuve |
|---|---|---|
| Pipeline de données (extraction → warehouse → imputation → projections → qualité → export) | **EXISTANTE ET VALIDÉE** localement sur les données du 17–19 déc. | Warehouse 168 937 faits, 124 indicateurs, 54 pays, 23 485 projections, 36 720 imputés ; `data/export/` contient 6 JSON ; 228 tests passent. |
| API FastAPI en lecture seule | **EXISTANTE ET VALIDÉE** | Routes `/health`, `/indicators`, `/countries`, `/data/{id}`, `/projections/{id}`, `/export/*`, `/v1/*`, `/v1/copilot/ask`, `/agent/chat`, `/agent/chat/stream` ; tests `test_api.py`, `test_security.py`, `test_sql_guard.py`. |
| Copilote déterministe `/v1/copilot/ask` | **EXISTANTE ET VALIDÉE** (sans LLM) | `api/copilot.py` (graphe LangGraph déterministe), 6 tests `test_copilot.py`. |
| Agent conversationnel LLM + 18 outils | **EXISTANTE MAIS À AMÉLIORER** | `api/routes/agent.py`, `api/agent_tools.py`, `api/llm.py` ; boucle d'outils + SSE testés avec un faux client ; aucun appel LLM réel vérifié (pas de clé). |
| Fournisseur Gemini officiel (`google-genai`) | **PARTIELLEMENT IMPLÉMENTÉE** | Gemini est appelé via l'API OpenAI-compatible avec `openai.OpenAI`, pas via le SDK `google-genai` ; modèle par défaut `gemini-3.6-flash` non vérifié. |
| Couche sémantique | **ABSENTE** (résolution ad hoc par SQL exact) | `_resolve_indicator` / `_resolve_country` dans `api/agent_tools.py` ; aucune gestion de synonymes, pas de catalogue sémantique dédié. |
| Text-to-SQL avancé | **PARTIELLEMENT IMPLÉMENTÉE** | `api/sql_guard.py` : regex + liste noire + plafond 200 lignes + connexion DuckDB `read_only` ; pas d'AST SQLGlot, pas de timeout, pas de correction contrôlée, **contournement par scan de remplacement DuckDB vérifié** (voir `SECURITY_AUDIT.md` S-01). |
| Analytics Engine | **EXISTANTE MAIS À AMÉLIORER** | Croissance/CAGR, agrégats régionaux, corrélation Pearson, outliers z-score, top movers, couverture, intelligence pays ; pas de NumPy/SciPy, pas d'analyse de tendance/saisonnalité, pas de validation métier systématique des résultats SQL. |
| Visualization Engine | **PARTIELLEMENT IMPLÉMENTÉE** | `make_chart` produit uniquement des spécifications JSON `line`, `bar`, `scatter` ; aucun moteur ECharts, aucun rendu, aucun export, aucune interaction. |
| Frontend / Design system | **ABSENTE** du dépôt agent | Aucun fichier frontend dans `opendataviz-agent` ; le dashboard Astro vit dans un autre dépôt (`opendataviz-pipeline`). |
| Mémoire conversationnelle | **PARTIELLEMENT IMPLÉMENTÉE** | `history` fourni par le client, borné à 16 messages × 2 000 caractères ; aucune persistance serveur, aucune session, aucune expiration. |
| Streaming SSE | **EXISTANTE ET VALIDÉE** au niveau événements | `POST /agent/chat/stream` émet `delta`, `tool`, `done`, `error` ; testé avec un faux client (`test_agent_stream_emits_delta_and_done_events`). |
| Observabilité / performance | **PARTIELLEMENT IMPLÉMENTÉE** | Logs texte, `X-Request-ID`, `lru_cache` sur client LLM et clés ; pas de métriques, pas de tracing, pas de suivi de tokens, pas de cache de requêtes. |
| Publication versionnée / snapshots | **ABSENTE** | `data/warehouse.duckdb` unique, non versionné ; l'image Docker est reconstruite ; pas de checksum/rollback d'instantané côté API. |
| Tests et benchmark | **PARTIELLEMENT IMPLÉMENTÉE** | 228 passed, 1 skipped, ruff OK ; pas de benchmark 100 questions, pas de test réel Gemini, pas de test des contraintes de performance. |
| Sécurité | **EXISTANTE MAIS À AMÉLIORER** | CORS explicite, CSP/en-têtes, rate limiting, body cap, clés API optionnelles, garde d'origine, DB read-only, CSV-safe ; failles et limites détaillées dans `SECURITY_AUDIT.md`. |
| CI/CD | **EXISTANTE ET VALIDÉE** pour la CI | `.github/workflows/ci.yml` : backend (ruff + pytest), sécurité (`pip-audit`), dbt, orchestration ; `etl.yml` quotidien à 6 h UTC. |

**Conclusion :** la base « données + API + agent à outils » est saine et testée. Les écarts majeurs par rapport à la cible sont : (1) absence de couche sémantique, (2) Text-to-SQL non sécurisé par AST, (3) fournisseur Gemini non officiel et non paramétré, (4) aucun frontend ni moteur de visualisation dans ce dépôt, (5) absence de snapshots versionnés, (6) dérive documentaire et double chemin d'ingestion. Aucun de ces constats ne justifie de reconstruire le pipeline existant.

---

## 2. Cartographie des modules

```
opendataviz-agent/
├── ingest/                     Collecte multi-sources (dlt + validation + raw store)
│   ├── config.py               Sources, datasets, indicateurs, licences, URLs
│   ├── pipeline.py             Pipelines dlt, archive raw, chargement DuckDB ingest
│   ├── raw_store.py            Vintages Parquet + manifest + sha256 + lock
│   ├── validation.py           Schémas Pandera (worldbank, imf)
│   ├── cli.py / __main__.py    CLI `python -m ingest`
│   └── sources/                10 sources : worldbank, imf_weo, unicef, ilostat,
│                               faostat, who, itu, unesco, comtrade, afdb
├── pipeline/                   Orchestration principale (CLI `python -m pipeline.main`)
│   ├── config.py               54 pays, 96 indicateurs WDI, 10 pôles, seuils qualité,
│   │                           28 indicateurs secondaires publiés, URLs
│   ├── extract.py              Extraction directe World Bank API v2 (httpx, retries)
│   ├── transform.py            Normalisation → dim/facts, yoy_change
│   ├── load.py                 Schéma DuckDB + upsert dimensions + remplacement par indicateur
│   ├── multi_source.py         Pont vers ingest/sources/* → sync 9 sources secondaires
│   ├── imputation.py           KNNImputer par pôle, repli time_interp / mean_fallback
│   ├── projection.py           4 modèles déterministes, backtest 3 origines, fiabilité
│   ├── quality.py              Complétude, validité, fraîcheur → score pondéré
│   ├── export.py               6 JSON publiés + garde de complétude catalogue
│   └── main.py                 Commandes all | pipeline | backfill | impute | project | quality | export | extract
├── transform/                  Projet dbt (staging → intermediate → mart) sur data/analytics.duckdb
├── orchestration/              Définitions Dagster (10 assets ingestion + dbt_mart)
├── api/                        FastAPI (l'application Agent)
│   ├── main.py                 App, CORS, en-têtes sécurité, body cap, X-Request-ID
│   ├── routes/                 health, indicators, countries, data, projections, export,
│   │                           v1 (meta, intelligence, copilot/ask), agent (chat, chat/stream)
│   ├── db.py                   Connexion DuckDB read_only par requête
│   ├── security.py             Origines, IP proxy-aware, clés API, garde d'origine
│   ├── limiter.py              slowapi + GlobalRateLimitMiddleware
│   ├── llm.py                  Client OpenAI-compatible (Groq / Gemini) + config
│   ├── agent_tools.py          18 outils + schémas + dispatch
│   ├── sql_guard.py            Garde-fou SQL (regex + liste blanche tables + cap lignes)
│   ├── copilot.py              Graphe LangGraph déterministe /v1/copilot/ask
│   ├── knowledge.py            Retrieval BM25 sur README/SECURITY/DEPLOY/audit sécurité
│   ├── intelligence.py         Scores pays coverage-aware (percentiles continentaux)
│   ├── models.py               Modèles Pydantic de réponse
│   └── Dockerfile              Image API (build : pipeline.main all)
├── scripts/seed_dbt_fixtures.py  Fixtures Parquet pour CI dbt uniquement
├── tests/                      35 fichiers de tests, 228 tests exécutés
├── audit/SECURITY-AUDIT-2026-12.md  Audit de sécurité antérieur (9 déc. 2026)
├── .github/workflows/          ci.yml, etl.yml
├── README.md, SECURITY.md, DEPLOY.md, .env.example
└── data/ (gitignoré)           warehouse.duckdb + export/*.json
```

### Dépendances entre couches (sens des imports)

```
api/routes/* ──► api/db.py ──► pipeline/config.py (DB_PATH)
api/routes/agent.py ──► api/agent_tools.py ──► api/sql_guard.py
                                         ├──► api/intelligence.py
                                         ├──► api/knowledge.py
                                         └──► pipeline/config.py, pipeline/export.py
api/routes/v1.py ──► api/copilot.py ──► api/intelligence.py, pipeline/export.py
api/llm.py ──► OpenAI SDK (Groq ou endpoint Gemini compatible OpenAI)

pipeline/main.py ──► extract, transform, load, multi_source, imputation, projection, quality, export
pipeline/multi_source.py ──► ingest/sources/* (imports paresseux dans _collect_source_rows)
ingest/pipeline.py ──► ingest/sources/*, raw_store, validation, dlt

orchestration/definitions.py ──► ingest/pipeline.py (dlt) + subprocess dbt
transform/* (dbt) ──► data/raw/**/observations*.parquet ──► data/analytics.duckdb
```

Constats structurants :

1. **Pas de cycle d'import** détecté côté API : `pipeline` ne dépend jamais de `api`. `api` dépend de `pipeline` (config, export). C'est acceptable à court terme, mais crée un couplage fort de l'API au chemin de configuration du pipeline.
2. **Deux chemins d'ingestion coexistent** :
   - chemin réellement exécuté par `python -m pipeline.main all` : `pipeline/extract.py` (World Bank direct) + `pipeline/multi_source.py` (appelle les fonctions `*_resource` de `ingest/sources/*` en mémoire, sans passer par dlt ni par `data/raw`) ;
   - chemin « Phase 1 » : `ingest/pipeline.py` (pipelines dlt + validation Pandera + `RawStore` avec manifest/sha256 + `data/ingest.duckdb`), utilisé par les tests d'ingestion et par les assets Dagster.
   Le workflow quotidien n'utilise que le premier. Le second n'est donc pas sur le chemin critique de production.
3. **La chaîne dbt/Dagster est un univers séparé** : `transform/` construit `data/analytics.duckdb` à partir de `data/raw/**/observations*.parquet` (vintages seedés par `scripts/seed_dbt_fixtures.py` en CI). Ni l'API ni le warehouse `data/warehouse.duckdb` ne lisent cet entrepôt dbt. Dagster n'est pas exécuté par le workflow quotidien (seulement testé en CI dans un job dédié).
4. **Aucun module frontend** n'existe dans ce dépôt. Le dashboard et l'éventuelle UI assistant vivent dans `opendataviz-pipeline` (autre dépôt), ce qui contredit l'exigence produit d'une application Agent indépendante avec son propre frontend.
5. **`api/knowledge.py` charge son corpus à l'import** (4 fichiers Markdown dont `README.md`, `SECURITY.md`, `DEPLOY.md`, `audit/SECURITY-AUDIT-2026-12.md`). Les nouveaux documents `docs/audit/*.md` n'y sont pas inclus.

---

## 3. Flux d'exécution

### 3.1 Flux quotidien (production)

```
GitHub Actions `etl.yml` (cron 0 6 * * * UTC + workflow_dispatch)
  └─ pip install -r requirements.txt
  └─ python -m pipeline.main all          [DASHBOARD_DATA_DIR=.../export]
       ├─ run_pipeline()
       │    ├─ extract_all(strict=True)          World Bank API v2, 4 workers, 5 essais
       │    ├─ extract_country_metadata()        métadonnées pays (World Bank)
       │    ├─ transform_records()               facts + dim_country/indicator/date
       │    ├─ load_all()                        remplace les faits PAR indicateur
       │    └─ sync_multi_sources_to_duckdb()    9 sources secondaires (strict sur les 28 indicateurs)
       ├─ run_imputation()                       KNN k=5 par pôle + replis
       ├─ run_projection()                       4 modèles, backtest, fiabilité, plausibilité
       ├─ run_quality()                          complétude/validité/fraîcheur
       └─ run_export(report)                     _ensure_catalog_complete puis 6 JSON
  └─ commit api/BUILD_STAMP + push (invalide le cache Docker)
  └─ clone opendataviz-pipeline, remplace dashboard/public/data par les 6 JSON,
     restaure africa.geojson, countries.json, map-data.json, commit + push
  └─ POST RENDER_DEPLOY_HOOK_URL (si secret présent)
```

Points vérifiés :

- En cas d'échec d'un indicateur World Bank en mode strict, `extract_all(strict=True)` lève une erreur et **rien n'est publié** (comportement attendu et protecteur).
- `load_facts` remplace les faits d'un indicateur seulement s'il a été rechargé ; un indicateur absent du run conserve son historique (`tests/test_load.py`).
- `_ensure_catalog_complete` refuse l'export si un des 124 short_names attendus n'a aucune valeur non nulle.
- Les exports sont écrits séquentiellement dans `DASHBOARD_DATA_DIR` (pas d'atomicité de répertoire ; voir `TECHNICAL_DEBT.md`).
- Le workflow `etl.yml` pousse un commit sur `grimael/opendataviz-agent` à chaque exécution (stamp). Un push de code en cours de run peut entrer en conflit ; non testé ici.

### 3.2 Flux API à l'exécution

```
Requête HTTP
  └─ middleware _request_guard (X-Request-ID, body cap, no-store)
  └─ CORS (origine explicite)
  └─ TrustedHost (si ALLOWED_HOSTS)
  └─ GlobalRateLimitMiddleware (slowapi, quota RATE_LIMIT_DEFAULT)
  └─ _security_headers (CSP, HSTS, nosniff, etc.)
  └─ require_api_key (si REQUIRE_API_KEY=1 et API_KEYS)
  └─ route
       ├─ get_connection() : duckdb.connect(DB_PATH, read_only=True) par requête
       ├─ /agent/chat : require_site_origin → boucle LLM (max 6 tours) → execute_tool()
       ├─ /agent/chat/stream : même boucle, StreamingResponse SSE
       └─ /v1/copilot/ask : graphe déterministe, sans LLM
```

- `get_connection` ouvre et ferme une connexion par requête. En cas de verrou pendant l'ETL, renvoie 503.
- Aucun cache de réponse, aucun cache de résultat de requête DuckDB.
- Le client LLM est mis en cache (`lru_cache(maxsize=1)`) et le `read_only` DuckDB est la seule barrière d'écriture côté SQL.

---

## 4. Dépendances Python

| Fichier | Contenu | Remarque |
|---|---|---|
| `requirements.txt` | httpx, duckdb, click, rich, scikit-learn, pandas, fastapi, uvicorn, pyarrow, openpyxl, pyreadstat, openai, python-dotenv, slowapi<0.2, langgraph==1.2.24, dlt[duckdb,parquet]==1.32.0, pycountry | Installé par `etl.yml`, le Dockerfile et la CI backend |
| `requirements-agent.txt` | langgraph==1.2.24 | Déjà inclus dans `requirements.txt` |
| `requirements-ingest.txt` | dlt, httpx, pandera[pandas]==0.36.0, pyarrow==26.0.1, pycountry | Utilisé par les jobs CI dbt/orchestration et `ingest/` |
| `requirements-transform.txt` | dbt-duckdb==1.11.1 | Job CI `transform` |
| `requirements-orchestration.txt` | dagster==1.13.31 | Job CI `orchestration` ; non installé localement |
| `requirements-dev.txt` | pytest>=8.0, ruff>=0.8,<1.0 | Lint + tests |

Vérifié localement le 2026-12-19 :

- Python `3.14.7` ; CI et Docker utilisent Python `3.12` (le projet déclare `requires-python >=3.12`).
- Versions installées : fastapi 0.141.1, duckdb 2.0.1, langgraph 1.2.24, openai 3.14.1, slowapi 0.1.10, pydantic 2.13.5, httpx 0.28.1, dlt 1.32.0.
- **Absents** des dépendances : `sqlglot`, `google-genai`, `numpy`, `scipy`, `langfuse`, tout client de métriques/tracing.
- Pas de lockfile ni de contraintes de version sur la plupart des paquets (`>=`), sauf langgraph, dlt, slowapi, pandera, dbt-duckdb, dagster.

---

## 5. Audit de l'intégration LLM

| Élément | Constat | Statut |
|---|---|---|
| Fournisseurs déclarés | `groq` (`https://api.groq.com/openai/v1`, `GROQ_API_KEY`, défaut `openai/gpt-oss-120b`) et `gemini` (`https://generativelanguage.googleapis.com/v1beta/openai/`, `GEMINI_API_KEY`, défaut `gemini-3.6-flash`) | EXISTANT |
| SDK utilisé | `openai.OpenAI` pour les deux fournisseurs (endpoint compatible OpenAI de Gemini) | EXISTANT MAIS À AMÉLIORER (pas le SDK officiel `google-genai`) |
| Sélection du fournisseur | `LLM_PROVIDER` sinon premier avec clé (Groq d'abord) sinon `groq` | EXISTANT |
| Variable de modèle | `LLM_MODEL` uniquement ; **pas** de `GEMINI_MODEL` ni `GEMINI_FALLBACK_MODEL` | ABSENTE |
| Modèle Gemini par défaut | `gemini-3.6-flash` — identifiant non vérifié auprès de l'API (aucune clé) ; les noms observés dans la documentation Gemini consultée sont de la forme `gemini-2.5-*`, `gemini-3*`, `gemini-3.1-*` | NON VÉRIFIABLE / risque élevé |
| Function calling | `tools=TOOL_SCHEMAS`, `tool_choice="auto"`, boucle max 6 tours, exécution locale des outils | EXISTANTE ET VALIDÉE (tests faux client + outils) |
| Structured outputs | Non utilisés | ABSENTE |
| Streaming | `/agent/chat/stream` SSE (`delta`, `tool`, `done`, `error`) ; `/agent/chat` non streamé | EXISTANTE (testée avec faux client) |
| Gestion des erreurs | Traduction `RateLimitError`→429, `AuthenticationError`→401, connexion/timeout→504, autre→502 ; sans clé→503 | EXISTANTE |
| Retry / backoff LLM | Uniquement `OpenAI(..., timeout=30.0, max_retries=1)` ; pas de backoff exponentiel explicite, pas de respect de `Retry-After` au-delà du SDK | PARTIELLEMENT IMPLÉMENTÉE |
| Suivi des tokens | Aucun logging d'usage (`completion.usage` ignoré), aucun budget | ABSENTE |
| Journalisation | `logger.exception` sur échec ; pas de log du provider/modèle/tokens par requête ; les clés ne sont pas journalisées | PARTIELLEMENT IMPLÉMENTÉE |
| Prompt système | ~40 lignes dans `api/routes/agent.py` ; impose ancrage données, distinction observée/imputée/projetée, format strict | EXISTANT |
| Mémoire | `history` client (max 16 messages) ; pas de mémoire serveur | PARTIELLEMENT IMPLÉMENTÉE |
| Sécurité de sortie | Les sorties d'outils et de documentation sont renvoyées telles quelles au modèle ; le modèle peut appeler `run_sql` | À renforcer (voir `SECURITY_AUDIT.md`) |
| Tests | Faux client OpenAI pour `/agent/chat` et le stream ; `test_health_reports_llm_configuration_without_network` ; aucun test du SDK Gemini réel ni de la sélection de modèle | PARTIELLEMENT TESTÉE |

**Source de vérité :** `api/llm.py`, `api/routes/agent.py`, `tests/test_api.py` (lignes ~211–339 et suivantes).

---

## 6. Audit du Text-to-SQL

Flux actuel dans l'agent :

```
Question utilisateur → LLM (function calling) → run_sql(sql, max_rows)
  → execute_tool("run_sql") → run_sql_tool()
  → run_readonly_sql(conn, sql, max_rows)
      → validate_sql(sql)   [regex + tokens interdits + tables autorisées]
      → SELECT * FROM (<sql>) AS guarded_query LIMIT <cap ≤ 200>
      → conn.execute(guarded)  [connexion DuckDB read_only]
  → {"sql","columns","rows","row_count","truncated","note"} ou {"error": ...}
  → résultat JSON renvoyé au LLM dans un message "tool"
```

Contrôles réellement présents (`api/sql_guard.py`) :

- longueur max 4 000 caractères ; une seule instruction (refus de `;` hors `;` final) ; refus des commentaires `--` et `/*` ;
- la requête doit commencer par `SELECT` ou `WITH` ;
- liste noire de tokens (ATTACH, COPY, CREATE, DROP, INSERT, UPDATE, DELETE, PRAGMA, SET, CALL, LOAD, INSTALL, read_csv, read_text, read_parquet, glob, etc.) ;
- refus de `CROSS` ;
- tables référencées après `FROM`/`JOIN` limitées à `dim_country`, `dim_indicator`, `dim_date`, `fact_indicators`, `projections` (+ CTE déclarées) ;
- result set plafonné à 200 lignes ; erreurs tronquées à 300 caractères ; connexion DuckDB ouverte `read_only=True`.

Sondes exécutées le 2026-12-19 sur `data/warehouse.duckdb` (lecture seule) :

| Sonde | Résultat |
|---|---|
| `SELECT * FROM '<fichier.csv temporaire>'` | **ALLOWED** — le contenu du fichier a été lu (`secret=hello`) → contournement du garde-fou |
| `SELECT * FROM read_csv('<fichier>')` | bloqué (mot-clé interdit `read_csv`) |
| `SELECT * FROM glob('...')` | bloqué (`glob` interdit) |
| `SELECT current_setting('threads')` | ALLOWED (renvoie 14) |
| `SELECT * FROM "dim_country" LIMIT 1` / `main.dim_country` | ALLOWED (normal) |
| `SELECT * FROM duckdb_settings() LIMIT 1` | bloqué (table inconnue) |
| `WITH RECURSIVE ...` | bloqué à tort (table `t` inconnue) |
| `SELECT 'DROP TABLE fact_indicators' AS s` | bloqué à tort (mot-clé `drop` dans une chaîne) |
| `SELECT ';' AS s` | bloqué à tort (point-virgule dans une chaîne) |
| `SELECT 1 -- x` | bloqué (commentaire) |
| `SELECT query('...')` (table function) | bloqué si référencée après FROM |

Ce qui manque par rapport à la cible : analyse syntaxique réelle (SQLGlot non installé), liste blanche d'expressions et de fonctions plutôt que liste noire de tokens, refus explicite des scans de remplacement (`FROM 'chemin'`), timeout d'exécution et limites mémoire, contrôle des résultats métier, correction SQL contrôlée (max 2 tentatives), non-exposition des erreurs SQL brutes au modèle, validation de l'unité/cohérence des colonnes retournées.

Détail complet et correctifs : `SECURITY_AUDIT.md` (S-01, S-02) et `TECHNICAL_DEBT.md` (TD-03, TD-04).

---

## 7. Audit des visualisations

- **Existant :** outil `make_chart` (`api/agent_tools.py`, ~lignes 1039–1320) qui produit un dictionnaire `chart` :
  - `line` : `kind`, `title`, `subtitle`, `unit` (probable), `x`/`years`, `series` (label, data, color), `source` ;
  - `bar` : `kind`, `title`, `subtitle`, `unit`, `labels`, `series`, `source` ;
  - `scatter` : `kind`, `title`, `subtitle`, `points` (`x`, `y`, `label`), `x_label`, `y_label`, `source`.
- **Stockage / transport :** le graphique est placé dans `ChatResponse.charts` ; en SSE, il est émis dans l'événement final `done` (pas de rendu côté serveur).
- **Validé par tests :** `test_make_chart_line_aligns_series_on_years`, `test_make_chart_bar_uses_ranking`, `test_make_chart_scatter_exposes_points`, `test_make_chart_rejects_unknown_kind`, `test_make_chart_is_exposed_to_the_llm`.
- **Absent :**
  - tout moteur de rendu (Apache ECharts ou autre) et tout frontend dans ce dépôt ;
  - les types de graphiques demandés : area, stacked bar, horizontal bar, bubble, heatmap, treemap, choropleth/MapLibre, radar, KPI cards, tables ;
  - la validation formelle d'une spécification de graphique (schéma JSON, unités, séries incomplètes, choix anti-trompeur) ;
  - les interactions : zoom, filtres, sélection de séries, export PNG/SVG/CSV, plein écran ;
  - la modification conversationnelle d'une visualisation existante (« ajoute le Ghana », « transforme en histogramme », « passe en milliards ») ;
  - les états UI (loading, vide, erreur, partiel, rate limited), le mode clair/sombre et le design system.
- **Verdict :** briques de données de graphique **PARTIELLEMENT IMPLÉMENTÉES** ; moteur de visualisation et frontend **ABSENTS** du dépôt agent. Le travail existe partiellement dans l'autre dépôt (`opendataviz-pipeline`, page `assistant.astro` dans un commit local divergent), à ne pas confondre avec ce dépôt et à réintégrer selon la nouvelle exigence d'application Agent indépendante.

---

## 8. Architecture cible proposée (à valider — non implémentée)

Objectif : modularité, frontières explicites, pas de refonte du pipeline ni du contrat DuckDB.

```
┌─────────────────────────────────────────────────────────────────────┐
│ Frontend Agent indépendant (React + TypeScript + Vite)              │
│  ECharts renderer · MapLibre (option) · design system · états UI    │
└───────────────────────────────┬─────────────────────────────────────┘
                                │ REST + SSE (contrats Pydantic)
┌───────────────────────────────▼─────────────────────────────────────┐
│ API (FastAPI) — api/main.py, api/routes/*                            │
│  auth/quota · validation · streaming · gestion d'erreurs            │
└───────┬───────────────────────┬─────────────────────────┬───────────┘
        │                       │                         │
┌───────▼────────┐   ┌──────────▼──────────┐   ┌──────────▼──────────┐
│ Agent orchestr.│   │ Analytics Engine    │   │ Visualization Engine│
│ LangGraph      │──►│ calculs déterministes│──►│ spec JSON validée   │
│ (outils, garde-│   │ (pandas/numpy/scipy │   │ (schéma, types,     │
│  fous, mémoire)│   │  si justifié)       │   │  choix anti-trompeur)│
└───────┬────────┘   └──────────┬──────────┘   └─────────────────────┘
        │                       │
┌───────▼────────┐   ┌──────────▼──────────┐   ┌─────────────────────┐
│ LLM Provider   │   │ Semantic Layer      │   │ SQL Engine          │
│ interface      │   │ (catalogue dérivé   │   │ génération + SQLGlot│
│ Gemini (SDK    │   │  du schéma réel,    │   │ AST + validation +  │
│ google-genai)  │   │  synonymes, unités) │   │ exécution contrôlée │
│ + fallback     │   └──────────┬──────────┘   └──────────┬──────────┘
└────────────────┘              │                         │
                       ┌────────▼─────────────────────────▼──────────┐
                       │ Data Access — snapshot DuckDB read-only      │
                       │ (versionné, checksum, validé, rollback)     │
                       └────────▲─────────────────────────▲──────────┘
                                │                         │
                     ┌──────────┴──────────┐   ┌──────────┴──────────┐
                     │ Pipeline existant   │   │ Publication JSON    │
                     │ (inchangé, source   │   │ (6 fichiers) +      │
                     │  de vérité)         │   │ snapshots           │
                     └─────────────────────┘   └─────────────────────┘
```

Correspondance avec l'existant :

| Couche cible | État actuel | Action Phase 1+ |
|---|---|---|
| Data access | `api/db.py` + `pipeline/config.py` | introduire un résolveur de snapshot (chemin + version + checksum) sans changer le schéma DuckDB |
| Semantic layer | inexistant | créer `semantic/` dérivé de `dim_indicator`, `dim_country`, `dim_date`, `fact_indicators`, `projections` + alias vérifiés |
| LLM provider | `api/llm.py` monolithique OpenAI-compatible | interface `LLMProvider` + adaptateur Gemini officiel (`google-genai`), fallback, télémétrie tokens |
| Agent orchestration | `api/routes/agent.py` + `api/agent_tools.py` | extraire la boucle dans un service testable, brancher les outils existants, mémoire bornée |
| SQL generation / validation | `run_sql` outil + `sql_guard.py` regex | module SQL dédié : génération contrainte, SQLGlot AST, whitelist, timeout, retries bornés |
| Analytics | fonctions dans `agent_tools.py` | conserver les fonctions, ajouter tests métier et éventuellement numpy/scipy |
| Visualization | `make_chart` 3 types | schéma de spécification validé + moteur ECharts côté frontend |
| Mémoire | `history` client | mémoire serveur bornée avec expiration, ou documenter le choix client-only |
| API | FastAPI | conserver routes et contrats, ajouter observabilité/erreurs normalisées |
| Frontend | absent | créer l'application indépendante, ne pas l'intégrer au dashboard |

---

## 9. Risques de régression et invariants à préserver

1. **Contrat DuckDB** : noms de tables/colonnes, types, clés primaires, convention `is_imputed` / `imputation_method`, `projections.is_reliable`.
2. **Contrat JSON** : 6 fichiers exportés et leurs champs (voir `DATA_CONTRACT.md`) ; le dashboard dépend de `indicators.json`, `rankings.json`, `summary_stats.json`, `projections.json`, `country_profiles.json` ; `quality_report.json` est lu par `/health` et `get_data_quality`.
3. **Sémantique métier** : fenêtre World Bank dynamique (`WB_END_YEAR` = année courante − 1), strict mode sans publication partielle, remplacement des faits par indicateur, imputation KNN par pôle, projections sélectionnées par backtest et seuils MASE.
4. **Sécurité existante** : CORS explicite, quotas, garde d'origine, clés API optionnelles, connexion read-only, neutralisation des formules CSV — ne pas régresser en ajoutant des routes ou des outils.
5. **CI** : `ruff check .` + `pytest -q` doivent rester verts ; les 228 tests existants sont le filet minimal.

---

## 10. Anomalies d'architecture (détail des causes et correctifs dans `TECHNICAL_DEBT.md`)

| ID | Anomalie | Fichier(s) | Cause | Impact | Gravité | Correctif proposé | Test de validation |
|---|---|---|---|---|---|---|---|
| A-01 | Documentation désynchronisée du code (noms d'outils, `max_tokens=700` vs 2200, liste « 18 outils » avec anciens noms) | `README.md`, `SECURITY.md`, `audit/SECURITY-AUDIT-2026-12.md` | Mises à jour successives du code sans mise à jour doc | Modèle et agents de maintenance induits en erreur ; audit de sécurité obsolète | Moyenne | Générer l'inventaire des outils depuis `TOOL_SCHEMAS` dans un test/doc ; corriger les chiffres | Test qui compare les noms de `TOOL_SCHEMAS` au tableau README ; revue doc |
| A-02 | Deux chemins d'ingestion (pipeline direct + ingest dlt) non unifiés ; le second n'est pas exécuté en production | `pipeline/extract.py`, `pipeline/multi_source.py`, `ingest/pipeline.py` | Évolution par phases sans convergence | Risque de divergence de comportement, dette de maintenance ; confusion sur la source de vérité | Moyenne | Ne pas modifier le pipeline en Phase 1 ; documenter le chemin de production ; convergence ultérieure avec validation explicite | Tests de non-régression comparant les sorties des deux parseurs (worldbank, imf) |
| A-03 | Chaîne dbt/Dagster déconnectée du warehouse et de l'API (analytics.duckdb séparé, Dagster non exécuté en prod) | `transform/`, `orchestration/`, `.github/workflows/ci.yml`, `.github/workflows/etl.yml` | Architecture Phase 1 non branchée au flux quotidien | Travail dbt/Dagster non utilisé par le produit ; dette | Moyenne | Décider avec le porteur : garder en CI comme référence ou brancher plus tard sans toucher au flux quotidien | Test d'intégration qui compare le mart dbt au warehouse sur fixtures |
| A-04 | Aucun frontend ni moteur de rendu dans le dépôt agent | `api/routes/agent.py` (champ `charts`), absence de `frontend/` | Le dashboard historique vit dans `opendataviz-pipeline` | Impossible de livrer l'expérience Agent indépendante | Élevée (produit) | Créer un frontend indépendant (Phase 7) consommant les contrats API, avec moteur ECharts | Build frontend + tests composants + test E2E SSE/charts |
| A-05 | Aucun snapshot versionné du warehouse pour l'API | `api/db.py`, `api/Dockerfile`, `etl.yml` | L'image Docker embarque le warehouse au build | Pas de version/checksum/rollback ; données figées entre rebuilds | Moyenne | Ajouter manifeste de snapshot (version, date, sha256, statut qualité) et chargement atomique par lien/pointeur | Test unitaire de sélection/rollback de snapshot |
| A-06 | Corpus documentaire RAG figé à l'import et limité à 4 fichiers | `api/knowledge.py` | Chargement module-level | Les nouveaux docs d'audit/méthodo ne sont pas interrogeables ; nécessite redémarrage | Basse | Recharger explicitement ou inclure `docs/` sélectionnés ; invalidation au déploiement | Test vérifiant qu'un nouveau document est indexé après rechargement |

---

## 11. Plan de lecture des autres livrables

- `FEATURE_INVENTORY.md` — inventaire exhaustif des fonctionnalités avec statut.
- `SECURITY_AUDIT.md` — contrôles vérifiés, failles (dont S-01 contournement SQL), limites.
- `DATA_CONTRACT.md` — schéma DuckDB, métriques, contrats JSON, invariants.
- `TECHNICAL_DEBT.md` — dette technique et anomalies détaillées (cause, impact, test).
- `IMPLEMENTATION_ROADMAP.md` — phases 0 à 10, périmètre, risques, critères d'acceptation.
- `OPEN_SOURCE_EVALUATION.md` — évaluation des 10 projets open source.
