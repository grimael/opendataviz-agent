# Changelog

Toutes les modifications notables de **OpenDataViz Agent** sont documentées dans ce fichier.
Le format suit [Keep a Changelog](https://keepachangelog.com/fr/1.1.0/) et le projet adhère au [Semantic Versioning](https://semver.org/).

## [1.1.1] - 2026-12-22 — « Sentinelle »

Version « Sentinelle » : frontend servi en site statique (jamais endormi, hors quota d'heures Render) et garde-veille de l'API documenté et durci.

### Ajouté
- **Auto keep-alive in-process** (`api/keepalive.py`, activé dans le lifespan FastAPI) : sur Render, `RENDER_EXTERNAL_URL` étant fourni automatiquement, l'API appelle sa propre URL publique `/health/live` toutes les 10 minutes (`KEEPALIVE_SELF_PING_SECONDS`, défaut `600`, `0` désactive ; `KEEPALIVE_PUBLIC_URL` pour un override). Une erreur de ping est journalisée (`keepalive_self_ping_failed`) sans arrêter la boucle. Tests dédiés : `tests/test_keepalive.py`.
- **Export statique du frontend** (`frontend/next.config.mjs`) : `NEXT_STATIC_EXPORT=1 npm run build` active `output: "export"` et produit `frontend/out/` ; le build Docker/Next.js classique reste inchangé sans cette variable.
- **Site statique Render** dans `render.yaml` (`opendataviz-agent`, `runtime: static`, `rootDir: ./frontend`, en-têtes de sécurité, `ALLOWED_ORIGINS` mis à jour) : servi par le CDN global, sans spin-down ni consommation d'heures d'instance.

### Modifié
- **Garde-veille (keep-alive)** : commentaires et documentation mis à jour ; constat que le cron GitHub Actions peut être retardé de plusieurs heures (ETL décalé de 5 à 8 h, keep-alive déclenché une seule fois en plus de deux heures) → un moniteur externe gratuit toutes les 5 minutes sur `/health/live` est recommandé en primaire, le workflow `keep-alive.yml` restant en secours.
- **Documentation** : `DEPLOY.md` et `README.md` décrivent l'architecture API Docker + frontend statique, le quota Render partagé de 750 h/mois et la procédure de migration depuis l'ancien service web `opendataviz-agent-web`.
- **Version du service portée à `1.1.1`** (`pyproject.toml`, `api/main.py`, `/v1/meta`).

## [1.1.0] - 2026-12-22 — « Boussole »

Version « Boussole » : un copilote plus rapide, plus complet et plus lisible, avec une documentation vitrine.

### Ajouté
- **Visualization Engine étendu à 15 types** (`visualization/`, `api/agent_tools.py`, `frontend/`) : `pie` (camembert / donut), `histogram` (distribution par classes, règle de Sturges / √n, 8 classes max) et `box` (boîte à moustache, quantiles interpolés, outliers de Tukey) ; constructeurs, validations strictes, recommandation automatique (`part_to_whole` → `pie`, `distribution` → `histogram`) et mutations conversationnelles (« camembert », « histogramme », « boîte à moustache ») avec régénération depuis l'entrepôt.
- **Fallback intelligent et numériquement sûr** (`agent/fallback.py`) : en cas d'échec du grounding, les phrases non vérifiées sont retirées et la réponse est reconstruite à partir d'un résumé factuel des résultats d'outils — remplace le refus sec.
- **Cache d'outils** (`agent/tool_cache.py`) : TTL 90 s, 256 entrées, clé `nom:args`, indexé par version de snapshot ; spec `make_chart` compactée avant envoi au LLM.
- **Small talk tolérant aux typos** (`agent/smalltalk.py`) : variantes (`slt`, `saluuut`, `bjr`, `cc`, `plop`, `wesh`…), répétitions normalisées, distance d'édition 1 par mot ; détection stricte conservée pour les vraies questions.
- **Documentation vitrine** : README réécrit (architecture, pipeline, modèle de données, snapshots, copilote, frontend, service applicatif, déploiement), 4 schémas SVG (`docs/assets/diagrams/`) et 6 captures d'écran (`docs/assets/screenshots/`), badges technologiques.

### Modifié
- **Frontend mobile-first** : mise en page adaptée au mobile, historique en tiroir, graphiques tactiles, composer auto-extensible.
- **Streaming SSE progressif** : émission des phrases déjà vérifiées en `delta`, événement `replace` en cas de correction, `done.reply` autoritaire ; niveau de réflexion Gemini par défaut `low`.
- **Réponses prudentes** reformulées en FR/EN (« Je ne peux pas encore confirmer ce chiffre… »).
- **Documentation** : l'exposé de l'API open data et la capture Swagger sont retirés du README ; les points d'entrée techniques restent dans une annexe repliée.
- **Version du service portée à `1.1.0`** (`pyproject.toml`, `api/main.py`, `/v1/meta`).

### Performance
- Latence des tours d'agent réduite (cache d'outils, prompt compact, `thinking low`).
- Stabilité du redéploiement Render du frontend (retry de build).

## [1.0.0] - 2026-12-20

Première version de référence figée (**Phases 0 → 10**).

### Ajouté
- **Phase 1 — Couche sémantique bilingue FR/EN (`semantic/`)** : catalogue dérivé du schéma DuckDB réel (`dim_country`, `dim_indicator`, `dim_date`, `fact_indicators`, `projections`), alias curatés FR/EN pour les 124 indicateurs et 54 pays, résolution tolérante (accents, casse, ISO2/ISO3) avec détection explicite des ambiguïtés (`Congo`, `émissions CO2`).
- **Phase 2 — Fournisseur LLM Gemini officiel (`api/llm.py`)** : migration vers le SDK `google-genai`, interface `LLMProvider` (`GeminiProvider`, `GroqProvider`), `GEMINI_MODEL` / `GEMINI_FALLBACK_MODEL`, retries/backoff 429/5xx avec respect de `Retry-After`, timeouts, streaming, comptage tokens/latence structuré sans fuite de clé.
- **Phase 3 — Text-to-SQL durci (`api/sql_guard.py`)** : validation AST **SQLGlot** (dialecte DuckDB), liste blanche stricte de nœuds et fonctions, 5 tables autorisées + CTE, blocage S-01 (littéraux en position de table / fonctions de table / commentaires / multi-instructions / DDL-DML), `enable_external_access=false`, plafond 200 lignes, timeout par `conn.interrupt()`, budget de 2 corrections max et erreurs génériques côté client/LLM.
- **Phase 4 — Analytics Engine déterministe (`analytics/`)** : calculs consolidés (séries temporelles, comparaisons, classements, agrégats régionaux, croissance/CAGR, top movers, corrélation, outliers, couverture) avec unités obligatoires, taux d'imputation et distinction `observée` / `imputée` / `projetée`.
- **Phase 5 — Agent conversationnel bilingue (`agent/`)** : orchestration extraite hors HTTP (`run_agent`), détection de langue FR/EN, mémoire bornée par session avec TTL, sorties d'outils délimitées comme données non fiables, validation post-génération des nombres cités, clarification des ambiguïtés, streaming SSE (`delta`, `tool`, `chart`, `done`, `error`, heartbeat).
- **Phase 6 — Visualization Engine (`visualization/`)** : spécifications JSON Pydantic versionnées et sûres (12 types de graphiques), aucun JavaScript généré par LLM, export CSV de secours, mutations conversationnelles validées.
- **Phase 7 — Frontend indépendant (`frontend/`)** : application React 19 + TypeScript + Vite autonome, ECharts 6, thème clair/sombre, FR/EN, historique persistant, exports PNG/SVG/CSV, plein écran, accessibilité WCAG 2.2 AA vérifiée (`axe-core`) et suite E2E Playwright.
- **Phase 8 — Snapshots versionnés (`pipeline/snapshots.py`)** : manifeste avec `version`, `generated_at`, `sha256`, statut et métadonnées qualité, publication atomique, résolveur lecture seule côté API et rollback documenté.
- **Phase 9 — Sécurité, performance & observabilité** : scopes de clés API (`read`/`export`/`agent`), journal d'audit JSON (`api/audit.py`), budget quotidien de tokens (`api/budget.py`), cache LRU+TTL indexé par version de snapshot (`api/cache.py`), compression gzip sélective, logs structurés JSON corrélés `X-Request-ID`, métriques Prometheus (`/metrics`), sondes `/health/live` & `/health/ready`, test de charge (`scripts/loadtest.py`).
- **Phase 10 — Benchmark Text-to-SQL & recette finale** :
  - Corpus bilingue versionné `benchmarks/corpus.json` (122 questions FR/EN, 14 catégories).
  - Runner `scripts/benchmark.py` (mode `deterministic` bloquant + mode `llm` opt-in + comparaison `--baseline`).
  - Baseline figée `benchmarks/baseline_v1.0.0.json` (**122/122 — 100,00 %**, cible ≥ 95 %).
  - Tests automatisés `tests/test_benchmark.py` et rapport `docs/audit/PHASE10_BENCHMARK.md`.
  - Recette finale `docs/audit/PHASE10_RELEASE.md`.

### Modifié
- Suppression de l'origine CORS morte `https://opendataviz-dashboard.onrender.com`.
- Alignement complet de la documentation (`.env.example`, `README.md`, `SECURITY.md`, `DEPLOY.md`) vérifié par `tests/test_docs_sync.py`.

### Sécurité
- Fermeture vérifiée de la faille S-01 (replacement scan DuckDB `FROM '<file>'`).
- Aucun secret exposé dans les réponses, logs ou bundle frontend.
