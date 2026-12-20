# Changelog

Toutes les modifications notables de **OpenDataViz Agent** sont documentées dans ce fichier.
Le format suit [Keep a Changelog](https://keepachangelog.com/fr/1.1.0/) et le projet adhère au [Semantic Versioning](https://semver.org/).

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
