# Déploiement de l'agent (Render, gratuit)

L'agent se déploie en **service web Docker**. L'entrepôt DuckDB et les JSON sont
construits dans l'image : il n'y a pas de disque persistant sur l'offre gratuite,
donc une nouvelle image est le seul moyen de rafraîchir les données.

Le dashboard est un projet distinct, déployé comme site statique depuis son
propre dépôt.

## Prérequis

- Un compte [Render](https://render.com) connecté à ton GitHub.
- Une clé LLM : `GROQ_API_KEY` et/ou `GEMINI_API_KEY`. Sans clé, tout l'API
  fonctionne sauf `/agent/chat`, qui répond `503` ; `/v1/copilot/ask` reste
  disponible.
- Le dépôt `grimael/opendataviz-agent` poussé sur GitHub.

## Étape 1 — Créer le service

Sur Render : **New +** → **Web Service** → connecte `grimael/opendataviz-agent`.

| Champ | Valeur |
|---|---|
| Environment | Docker |
| Branch | `main` |
| Dockerfile Path | `api/Dockerfile` |
| Docker Build Context Directory | `.` (racine) |
| Instance Type | Free |
| Health Check Path | `/health/ready` (ou `/health/live` pour liveness seule) |

Variables d'environnement :

| Clé | Valeur |
|---|---|
| `GROQ_API_KEY` | ta clé Groq (ou vide si Gemini seul) |
| `GEMINI_API_KEY` | ta clé Gemini (ou vide si Groq seul) |
| `LLM_PROVIDER` | `groq` ou `gemini` |
| `LLM_MODEL` | modèle Groq optionnel (défaut `openai/gpt-oss-120b`) |
| `GEMINI_MODEL` | **obligatoire** si `LLM_PROVIDER=gemini` (aucun défaut) |
| `GEMINI_FALLBACK_MODEL` | modèle Gemini de secours optionnel |
| `ALLOWED_ORIGINS` | l'URL du frontend, ex. `https://opendataviz.onrender.com` (origine morte `opendataviz-dashboard.onrender.com` retirée) |
| `ALLOWED_HOSTS` | nom d'hôte exact de l'API, ex. `opendataviz-api.onrender.com` (avertissement au démarrage si vide avec `RENDER` ou `ENV=production`) |
| `ENV` | `production` |
| `API_KEYS` | optionnel, clés ≥ 16 caractères avec scopes (`<clé>:read+export`, sans scope = tous) |
| `LOG_FORMAT` | `json` (recommandé en production, corrélé par `request_id`) |
| `LOG_LEVEL` | `INFO` |
| `METRICS_ENABLED` | `1` (expose `/metrics` au format texte Prometheus) |
| `METRICS_TOKEN` | jeton dédié recommandé pour protéger `/metrics` |
| `DAILY_TOKEN_BUDGET` | `1000000` (`0` = illimité) |
| `TOKEN_BUDGET_STORAGE_URI` | `redis://...` si multi-instances (défaut = `RATE_LIMIT_STORAGE_URI`) |
| `RATE_LIMIT_STORAGE_URI` | `memory://` en mono-instance, `redis://...` si multi-instances |
| `API_CACHE_TTL_SECONDS` | `60` (`0` désactive le cache par version de snapshot) |
| `API_CACHE_MAX_ENTRIES` | `128` |
| `GZIP_MINIMUM_SIZE` | `500` (`0` désactive gzip ; SSE/xlsx/parquet toujours exclus) |

Gemini passe par le SDK officiel `google-genai` ; Groq reste sur le SDK
`openai`. Les deux gèrent les retries 429/5xx avec `Retry-After`, les timeouts,
le fallback de modèle Gemini et le streaming. Réglages optionnels :
`LLM_TIMEOUT_SECONDS` (défaut 30), `LLM_STREAM_TIMEOUT_SECONDS` (défaut 60),
`LLM_MAX_RETRIES` (défaut 2). Les logs JSON `llm_call` contiennent fournisseur,
modèle, latence, tokens et `request_id`, jamais les clés.

L'outil SQL `run_sql` accepte aussi `SQL_TIMEOUT_SECONDS` (défaut 5),
`SQL_MEMORY_LIMIT` (défaut `256MB`) et `SQL_THREADS` (défaut 2). La dépendance
`sqlglot` est installée par `requirements.txt`.

Le build installe les dépendances puis exécute `python -m pipeline.main all` :
collecte des sources, imputation, projections, puis publication d'un snapshot
versionné (manifeste + `warehouse.duckdb` + six JSON + `current.json`) et
matérialisation atomique des JSON dans `DASHBOARD_DATA_DIR`. Compte plusieurs
minutes et une connexion réseau sortante pendant le build. L'API résout alors
le snapshot courant en lecture seule et l'expose via `snapshot` dans `/health`
et `/v1/meta`.

Le stockage des snapshots reste local à l'hôte/conteneur (`SNAPSHOT_DIR`,
défaut `data/snapshots`). Avec l'offre Render gratuite sans disque persistant,
le rollback s'effectue avant reconstruction de l'image ou sur un environnement
disposant d'un volume persistant (`python -m pipeline.main snapshots`, puis
`python -m pipeline.main rollback <version>`).

Vérifie ensuite :

```bash
curl https://opendataviz-api.onrender.com/health
curl https://opendataviz-api.onrender.com/v1/meta
```

## Étape 2 — Connecter la synchronisation quotidienne

Le workflow `.github/workflows/etl.yml` tourne chaque jour à 6 h UTC et :

1. reconstruit l'entrepôt et publie un snapshot versionné (manifeste,
   `warehouse.duckdb`, six JSON, pointeur `current.json`) puis matérialise
   atomiquement les six JSON dans le dossier de staging `export/` ;
2. commite `api/BUILD_STAMP` pour invalider le cache Docker ;
3. pousse les JSON vers le dépôt du dashboard ;
4. appelle le *Deploy Hook* Render pour reconstruire l'image de l'API (le
   snapshot publié est alors embarqué dans la nouvelle image).

Réglages optionnels : `SNAPSHOT_DIR` (défaut `data/snapshots`) et
`SNAPSHOT_RETENTION` (défaut `5`, `0` = illimité).

Secrets GitHub à créer dans **Settings → Secrets and variables → Actions** :

| Secret | Rôle |
|---|---|
| `RENDER_DEPLOY_HOOK_URL` | URL du *Deploy Hook* du service Render |
| `DASHBOARD_REPO_TOKEN` | PAT *fine-grained* avec `Contents: read & write` sur le dépôt du dashboard |

Sans `DASHBOARD_REPO_TOKEN`, l'étape de publication est ignorée avec un
avertissement : l'API reste à jour, le dashboard non.

Déclenchement manuel : **Actions** → **Daily ETL Pipeline** → **Run workflow**.

## Étape 3 — Vérifier après déploiement

```bash
curl -s https://opendataviz-api.onrender.com/health | jq
curl -s "https://opendataviz-api.onrender.com/indicators" | jq '.poles | keys'
curl -s -X POST https://opendataviz-api.onrender.com/v1/copilot/ask \
  -H "Content-Type: application/json" \
  -d '{"question":"Quel est le PIB du Kenya en 2023 ?"}' | jq
```

Points d'attention :

- **Mise en veille** : un service gratuit inactif 15 minutes s'endort ; la
  requête suivante le réveille en 30 à 60 secondes.
- **Données figées entre deux déploiements** : c'est attendu, l'image embarque
  l'entrepôt. Le workflow quotidien est le mécanisme de rafraîchissement.
- **CORS** : `ALLOWED_ORIGINS` doit correspondre exactement à l'origine du
  dashboard (schéma + domaine, sans slash final).
- **CSP / en-têtes** : gérés par le middleware de l'API, voir
  [SECURITY.md](SECURITY.md).

## Frontend (service statique séparé)

Le frontend `frontend/` est indépendant du dashboard et se déploie comme son
propre conteneur statique (nginx, port 8080, repli SPA, en-têtes de sécurité et
CSP intégrés dans `frontend/nginx.conf`).

```bash
cd frontend
docker build --build-arg VITE_API_BASE_URL=https://opendataviz-api.onrender.com \
  -t opendataviz-agent-frontend .
docker run --rm -p 8080:8080 opendataviz-agent-frontend
# http://localhost:8080  (santé : /healthz)
```

- **Origine croisée** : ajouter l'URL publique du frontend à `ALLOWED_ORIGINS`
  de l'API (séparée par des virgules, sans slash final), par exemple
  `https://opendataviz.onrender.com`. Les origines de développement
  `http://localhost:5173` et `http://127.0.0.1:5173` sont déjà dans les
  valeurs par défaut.
- **Même origine** : laisser `VITE_API_BASE_URL` vide et placer un proxy
  inverse devant le conteneur frontend et l'API (`/agent`, `/health`, `/v1`,
  `/indicators`, `/countries` → API).
- **CSP** : `script-src 'self'` sans `unsafe-eval` ; `connect-src` autorise
  `'self'` et `https:` pour permettre une API sur une autre origine. Restreindre
  à l'origine exacte de l'API si le frontend est déployé seul.
- Aucune clé LLM dans le build : seul l'argument public `VITE_API_BASE_URL`
  est accepté. Les clés restent uniquement côté service API.

Sur Render : **New +** → **Web Service** → Dockerfile Path `frontend/Dockerfile`,
Docker Build Context Directory `frontend`, Health Check Path `/healthz`.

## Exploitation : sauvegarde, rotation et procédure d'incident

### Sauvegarde et rotation des snapshots

- Chaque publication crée `data/snapshots/<version>/` (`manifest.json`,
  `warehouse.duckdb`, `exports/` avec les 6 JSON) et met à jour `current.json`
  atomiquement.
- `SNAPSHOT_RETENTION` (défaut `5`, `0` = illimité) supprime les anciens
  snapshots publiés après bascule ; `current.json` n'est jamais supprimé.
- Pour une sauvegarde externe (environnement avec volume persistant), copier
  `data/snapshots/current.json` et le dossier `data/snapshots/<version>/`
  correspondant vers un stockage objet versionné.
- Vérification d'intégrité : `python -m pipeline.snapshots validate`.
- Retour arrière : `python -m pipeline.main snapshots`, puis
  `python -m pipeline.main rollback <version>`.

### Procédure d'incident (API / agent / données)

1. **Triage** : vérifier `/health/live` (processus) et `/health/ready`
   (snapshot + DuckDB). Si `/health/ready` renvoie `503`, consulter les logs
   JSON (`event="http_request"`, `request_id`).
2. **Données corrompues / régression** : valider le snapshot courant
   (`python -m pipeline.snapshots validate`), puis exécuter un rollback vers la
   dernière version saine. Sur Render sans volume persistant, redéployer le
   commit précédent de l'image Docker.
3. **Explosion de coût ou quota LLM** : abaisser ou mettre en pause via
   `DAILY_TOKEN_BUDGET` ou révoquer la clé compromise dans `API_KEYS`. Les
   logs `api.audit` (`event="audit"`, `key_fingerprint`) permettent d'identifier
   la clé sans exposer son secret. `/v1/copilot/ask` reste utilisable sans LLM.
4. **Latence / saturation** : inspecter `/metrics`
   (`http_request_duration_seconds`, `cache_hits_total`/`cache_misses_total`,
   `sql_query_duration_seconds`, `llm_request_duration_seconds`). Si plus d'un
   worker est nécessaire, activer Redis (`RATE_LIMIT_STORAGE_URI` et
   `TOKEN_BUDGET_STORAGE_URI`).
5. **Post-mortem** : conserver les extraits `request_id`, la version du
   snapshot (`snapshot_info`), et les métriques du créneau concerné.

## Développement local

```bash
python -m pipeline.main all
uvicorn api.main:app --reload --port 8000
cd frontend && npm ci && npm run dev   # http://localhost:5173, proxy vers 127.0.0.1:8000
```

Après un export local, `python -m pipeline.main snapshots` liste les versions
publiées et `python -m pipeline.main rollback <version>` rebascule le pointeur
`current.json` et les six JSON de `DASHBOARD_DATA_DIR`.

Le dashboard, en développement, tourne sur `http://localhost:4321` et figure
déjà dans les origines par défaut. Le frontend de l'agent tourne sur
`http://localhost:5173`, également autorisé par défaut.
