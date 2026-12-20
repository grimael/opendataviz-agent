# Phase 9 — Sécurité, performance, observabilité et exploitation

Date : 2026-12-20
Périmètre : durcissement de l'API `opendataviz-agent`, du service `agent/` et de la documentation d'exploitation, sans nouvelle fonctionnalité produit ni modification du pipeline (`ingest/`, `pipeline/`, `transform/`, `orchestration/`, contrat DuckDB, 6 JSON, workflows `etl.yml`/`ci.yml`, dashboard `opendataviz-pipeline`).

## Livrables réalisés

### Sécurité
- **Scopes de clés API** (`api/security.py`) : `API_KEYS` accepte `<key>` (tous scopes, rétrocompatible) ou `<key>:scope+scope` (`read`, `export`, `agent`). Une clé valide sans le scope requis reçoit `403` avec `WWW-Authenticate: Bearer error="insufficient_scope", scope="..."`, même en mode ouvert (`REQUIRE_API_KEY=0`). Les clés invalides en mode ouvert retombent sur le bucket IP anonyme ; en mode `REQUIRE_API_KEY=1`, toute requête sans clé valide reçoit `401`.
- **Journal d'audit** (`api/audit.py`, logger `api.audit`) : enregistre en JSON chaque appel sensible (`/agent/*`, `/export/*`, `/v1/copilot/*`) et tout refus `401/403/429` (`event="audit"`, `action`, `route`, `status_code`, `outcome`, `auth`, `key_fingerprint` SHA-256 12 hex, `scopes`, `client_ip`, `request_id`). Jamais de clé brute, de prompt ni de corps de requête.
- **Budget quotidien de tokens LLM** (`api/budget.py`) : `DAILY_TOKEN_BUDGET` (défaut `1000000`, `0` = illimité). Chaque appel LLM réussi crédite ses tokens ; une fois le plafond atteint, `/agent/chat` et `/agent/chat/stream` répondent `429` (`code: "token_budget_exhausted"`, `Retry-After` jusqu'à minuit UTC) sans appeler le fournisseur. `/v1/copilot/ask` reste utilisable. Stockage Redis optionnel (`TOKEN_BUDGET_STORAGE_URI` ou `RATE_LIMIT_STORAGE_URI`), sinon mémoire par processus.
- **Origine morte retirée** : `https://opendataviz-dashboard.onrender.com` supprimée de `DEFAULT_ALLOWED_ORIGINS` (`api/security.py`), `.env.example`, `README.md`, `SECURITY.md`, `DEPLOY.md` et des tests.
- **`ALLOWED_HOSTS`** : `TrustedHostMiddleware` actif quand renseigné ; avertissement journalisé au démarrage si vide avec `RENDER` défini ou `ENV=production`.
- **CSP / en-têtes frontend** : `frontend/nginx.conf` documenté dans `SECURITY.md` (`script-src 'self'`, sans `unsafe-eval`, `frame-ancestors 'none'`, `object-src 'none'`, `nosniff`, `DENY`).

### Performance
- **Cache de réponses versionné** (`api/cache.py`) : LRU + TTL (`API_CACHE_TTL_SECONDS` défaut `60`, `API_CACHE_MAX_ENTRIES` défaut `128`) sur les routes GET de lecture (`/indicators`, `/countries`, `/data/*`, `/projections/*`, `/v1/meta`, `/v1/countries/*/intelligence`), indexé par `snapshot:<version>:<checksum12>` (ou `legacy:<mtime_ns>:<size>`). Tout changement de snapshot ou de fichier invalide l'ensemble du cache.
- **Connexion DuckDB paresseuse** (`api/db.py`, `LazyConnection`) : sur un hit de cache, DuckDB n'est pas ouvert. Aucun pool de connexions persistantes n'est conservé : les fichiers des anciens snapshots restent supprimables par la rétention (y compris sous Windows).
- **Compression gzip sélective** (`api/main.py`) : `GZIP_MINIMUM_SIZE` (défaut `500`, `0` désactive), avec exclusion de `text/event-stream` (SSE), xlsx et `application/octet-stream`.
- **Pagination optionnelle** : `limit` (1..10000) et `offset` (≥ 0) ajoutés sur `/data/{indicator_code}` et `/projections/{indicator_code}`. Sans `limit`, la réponse historique complète est inchangée (note : `offset` seul sans `limit` n'est pas appliqué).

### Observabilité
- **Logs JSON structurés** (`api/observability.py`) : `LOG_FORMAT=json` et `LOG_LEVEL`, avec `JsonLogFormatter` et `RequestIdFilter` corrélés par `request_id` (`X-Request-ID` validé/assaini ou généré en 32 hex). Événements `http_request`, `llm_call`, `llm_retry`, `llm_fallback`, `agent_turn`, `audit`.
- **Métriques Prometheus** (`GET /metrics`, `METRICS_ENABLED=1`, `METRICS_TOKEN` optionnel) : requêtes HTTP et latence (histogramme cumulatif), appels LLM/tokens/latence par fournisseur-modèle, SQL par outcome et latence, outils par nom/outcome et latence, hits/misses/entrées du cache, budget tokens utilisé/bloqué, jauges `snapshot_info` et `api_info`.
- **Sondes de santé** (`api/routes/health.py`) : `/health/live` et `/health/ready` publiques (hors `REQUIRE_API_KEY`), `/health` protégé par le scope `read`.

### Documentation et tests
- **Docs mises à jour** : `.env.example`, `README.md`, `SECURITY.md`, `DEPLOY.md` (env prod, Redis, `/metrics`, sauvegarde/rotation snapshots, procédure d'incident).
- **Tests ajoutés** : `tests/test_phase9.py` (28 tests), `tests/test_docs_sync.py` (4 tests automatisant l'alignement `.env.example` ↔ code, routes FastAPI ↔ `README.md`, outils `TOOL_SCHEMAS` ↔ `README.md`, absence de l'origine morte).
- **Test de charge** : `scripts/loadtest.py` + `docs/audit/PHASE9_LOADTEST.md`.

## Limites connues et points à noter

- **`pip-audit` non installé localement** (`py -m pip_audit` absent) : la vérification des dépendances Python reste assurée par le job CI `security` (`pip-audit -r requirements.txt` avec les ignores transitoires existants).
- **Redis absent localement** : le chemin Redis de `api/budget.py` et `slowapi` n'est pas exercé dans la suite locale ; en mono-instance (défaut), les compteurs et le cache restent en mémoire par processus.
- **Test de charge agent en concurrence 8** : p95 ~1,2 s (> seuil indicatif de 500 ms) à cause du travail synchrone par requête (`sql_schema_context`/ouverture DuckDB). 0 % d'erreur ; conforme à concurrence 1 (p95 ~210 ms).
- **Langfuse** : non activé (hors périmètre immédiat ; logs JSON + métriques Prometheus en place).
- **Pas de clé LLM locale** : `tests/test_llm_live.py` reste ignoré ; aucun appel réel Gemini/Groq n'a été effectué.
- **Pas de pool DuckDB** : choix délibéré pour préserver la suppression/rotation des snapshots (verrouillage de fichiers Windows).
