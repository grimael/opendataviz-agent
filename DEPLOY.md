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
| `ALLOWED_ORIGINS` | l'URL du frontend, ex. `https://opendataviz-agent-web.onrender.com` (origine morte `opendataviz-dashboard.onrender.com` retirée) |
| `ALLOWED_HOSTS` | nom d'hôte exact de l'API, ex. `opendataviz-agent-api.onrender.com` (avertissement au démarrage si vide avec `RENDER` ou `ENV=production`) |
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
curl https://opendataviz-agent-api.onrender.com/health
curl https://opendataviz-agent-api.onrender.com/v1/meta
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
curl -s https://opendataviz-agent-api.onrender.com/health | jq
curl -s "https://opendataviz-agent-api.onrender.com/indicators" | jq '.poles | keys'
curl -s -X POST https://opendataviz-agent-api.onrender.com/v1/copilot/ask \
  -H "Content-Type: application/json" \
  -d '{"question":"Quel est le PIB du Kenya en 2023 ?"}' | jq
```

Points d'attention :

- **Mise en veille et keep-alive** : un service web gratuit inactif 15 minutes
  s'endort ; la requête suivante le réveille en 30 à 60 secondes. Le workflow
  `.github/workflows/keep-alive.yml` pinge l'API toutes les 5 minutes
  (`/health/live`, 3 tentatives, `workflow_dispatch` manuel), mais le cron
  GitHub peut être retardé de plusieurs heures : un moniteur externe gratuit
  reste la solution fiable (voir la section dédiée ci-dessous).
- **Données figées entre deux déploiements** : c'est attendu, l'image embarque
  l'entrepôt. Le workflow quotidien est le mécanisme de rafraîchissement.
- **CORS** : `ALLOWED_ORIGINS` doit correspondre exactement à l'origine du
  frontend (schéma + domaine, sans slash final).
- **CSP / en-têtes** : gérés par le middleware de l'API, voir
  [SECURITY.md](SECURITY.md).

## Maintien éveillé Render (keep-alive)

Faits Render Free (vérifiés dans la documentation officielle) :

- un service web Free s'endort après **15 minutes sans trafic entrant** et se
  réveille en ~1 minute ;
- le workspace dispose de **750 h d'instance/mois, partagées entre tous les
  services web Free** ; si le quota est épuisé, **tous** les services web Free
  sont suspendus jusqu'au mois suivant ;
- un **site statique** Render est servi par le CDN global : gratuit, **sans
  spin-down et hors quota d'heures d'instance** (seuls bande passante et
  minutes de build comptent).

Architecture retenue dans `render.yaml` / `.github/workflows/keep-alive.yml` :

- **Frontend** (`opendataviz-agent`, `runtime: static`, URL
  `https://opendataviz-agent.onrender.com/`) : site statique exporté par Next.js
  (`NEXT_STATIC_EXPORT=1 npm run build` → `frontend/out/`). Il **ne s'endort
  jamais** et ne consomme aucune heure d'instance.
- **API** (`opendataviz-agent-api`, service web Docker Free) : seule
  consommatrice du quota (~730 h/mois sur 750 h). Elle doit recevoir une requête
  au moins toutes les 15 minutes. Trois couches de garde-veille :
  1. **auto-ping interne** (`api/keepalive.py`, actif par défaut sur Render) :
     au démarrage, l'API lit `RENDER_EXTERNAL_URL` (fourni par Render) et appelle
     sa propre URL publique `/health/live` toutes les 10 minutes
     (`KEEPALIVE_SELF_PING_SECONDS=600`, `0` pour désactiver) ; une erreur est
     journalisée (`keepalive_self_ping_failed`) sans interrompre la boucle ;
  2. **workflow GitHub** `.github/workflows/keep-alive.yml` toutes les
     5 minutes sur `/health/live` (3 tentatives, `workflow_dispatch` manuel) ;
  3. **moniteur externe** (recommandé en primaire, voir ci-dessous).

### Migration depuis l'ancien service web Docker

1. Dans le dashboard Render, synchroniser le Blueprint (`render.yaml`) : Render
   crée le site statique `opendataviz-agent` et met à jour `ALLOWED_ORIGINS` de
   l'API. Un service existant ne peut pas changer de runtime vers `static` :
   c'est un nouveau service.
2. Vérifier que `https://opendataviz-agent.onrender.com/` charge l'application
   et qu'un message à l'agent fonctionne (CORS).
3. Supprimer l'ancien service web `opendataviz-agent-web` dans le dashboard :
   tant qu'il existe, il peut consommer des heures d'instance et réduire la
   marge disponible pour l'API.

### Fiabilité du ping (important)

Le cron GitHub Actions s'est révélé **peu fiable sur ce dépôt** : l'ETL planifié
à 06:00 UTC s'exécute entre 11:40 et 14:40 UTC, et le workflow keep-alive n'a
tourné qu'une fois en plus de deux heures malgré un cron `*/5`. Pour garantir
que l'API ne s'endorme jamais :

1. **Primaire** : créer un moniteur gratuit toutes les 5 minutes (ou 10 min)
   sur `https://opendataviz-agent-api.onrender.com/health/live` — par exemple
   [cron-job.org](https://cron-job.org) ou
   [UptimeRobot](https://uptimerobot.com) (compte gratuit, méthode GET,
   succès si HTTP 200). C'est indépendant de GitHub et immédiat.
2. **Secours** : conserver le workflow `.github/workflows/keep-alive.yml`
   (5 minutes, 3 tentatives, `workflow_dispatch` manuel).
3. **Vérifier le quota** : dans le dashboard Render → *Billing → Included
   usage*, contrôler la consommation d'heures d'instance. Avec un seul service
   web Free actif 24/7 (~730–744 h), la marge est de quelques heures par mois ;
   tout autre service web Free du workspace entamerait cette marge. Les sites
   statiques (dashboard `opendataviz` et frontend `opendataviz-agent`) ne
   comptent pas.
4. Les workflows planifiés GitHub peuvent aussi être désactivés après 60 jours
   sans activité du dépôt : le moniteur externe reste alors la seule garantie.

## Frontend (site statique + Docker local)

Le frontend `frontend/` est indépendant du dashboard. En production, il est
déployé comme **site statique Render** (CDN, sans spin-down) : le build
`NEXT_STATIC_EXPORT=1 npm run build` active `output: "export"` dans
`next.config.mjs` et produit `frontend/out/`, publié par
`staticPublishPath: ./out` (avec `rootDir: ./frontend`). La variable de build
publique `NEXT_PUBLIC_API_BASE_URL` pointe vers l'API.

Le même dossier reste utilisable en local ou en conteneur Next.js classique
(`frontend/Dockerfile`, `next start`, port 3000) sans `NEXT_STATIC_EXPORT` :

```bash
cd frontend
npm ci
npm run typecheck
npm run build                              # serveur Next.js (Docker / local)
NEXT_STATIC_EXPORT=1 npm run build         # site statique -> out/
docker build --build-arg NEXT_PUBLIC_API_BASE_URL=https://opendataviz-agent-api.onrender.com \
  -t opendataviz-agent-frontend .
docker run --rm -p 3000:3000 opendataviz-agent-frontend
```

- **Origine croisée** : `ALLOWED_ORIGINS` de l'API contient les origines
  publiques `https://opendataviz-agent.onrender.com` (site statique) et
  `https://opendataviz-agent-web.onrender.com` (ancien service, conservé par
  prudence), plus `https://opendataviz.onrender.com` (dashboard). Les origines
  de développement `http://localhost:5173` et `http://127.0.0.1:5173` sont déjà
  dans les valeurs par défaut.
- **Aucune clé LLM dans le build** : seule la variable publique
  `NEXT_PUBLIC_API_BASE_URL` est acceptée. Les clés restent uniquement côté
  service API.
- Sur Render, `render.yaml` déclare l'API (`opendataviz-agent-api`, Docker) et
  le site statique (`opendataviz-agent`). L'ancien service web Docker
  `opendataviz-agent-web` est à supprimer après la migration.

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
