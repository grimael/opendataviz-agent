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
| Health Check Path | `/health` |

Variables d'environnement :

| Clé | Valeur |
|---|---|
| `GROQ_API_KEY` | ta clé Groq (ou vide si Gemini seul) |
| `GEMINI_API_KEY` | ta clé Gemini (ou vide si Groq seul) |
| `LLM_PROVIDER` | `groq` ou `gemini` |
| `ALLOWED_ORIGINS` | l'URL du dashboard, ex. `https://opendataviz.onrender.com` (site en ligne) |

Le build installe les dépendances puis exécute `python -m pipeline.main all` :
collecte des sources, imputation, projections, export. Compte plusieurs minutes
et une connexion réseau sortante pendant le build.

Vérifie ensuite :

```bash
curl https://opendataviz-api.onrender.com/health
curl https://opendataviz-api.onrender.com/v1/meta
```

## Étape 2 — Connecter la synchronisation quotidienne

Le workflow `.github/workflows/etl.yml` tourne chaque jour à 6 h UTC et :

1. reconstruit l'entrepôt et exporte les JSON dans un dossier de staging ;
2. commite `api/BUILD_STAMP` pour invalider le cache Docker ;
3. pousse les JSON vers le dépôt du dashboard ;
4. appelle le *Deploy Hook* Render pour reconstruire l'image de l'API.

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

## Développement local

```bash
python -m pipeline.main all
uvicorn api.main:app --reload --port 8000
```

Le dashboard, en développement, tourne sur `http://localhost:4321` et figure
déjà dans les origines par défaut.
