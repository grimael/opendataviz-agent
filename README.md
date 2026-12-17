# OpenDataViz Agent

Plateforme de données, API REST et copilote IA pour les indicateurs de développement africains.

Ce dépôt est le **moteur** du projet OpenDataViz. Il collecte les séries officielles
chaque jour, construit un entrepôt DuckDB, publie les JSON consommés par le
[dashboard](https://github.com/grimael/opendataviz-pipeline) et expose une API
FastAPI avec un agent conversationnel capable d'interroger les données.

Le dashboard et l'agent lisent **la même base**, produite par le même pipeline,
avec les mêmes méthodes d'imputation. Séparer les deux applications ne change
rien à la collecte : seule la livraison des JSON diffère.

---

## Sommaire

- [Architecture](#architecture)
- [Le contrat de données](#le-contrat-de-données)
- [Démarrage rapide](#démarrage-rapide)
- [Pipeline](#pipeline)
- [API](#api)
- [Copilote](#copilote)
- [Variables d'environnement](#variables-denvironnement)
- [Tests](#tests)
- [Déploiement](#déploiement)
- [Licence](#licence)

---

## Architecture

```
ingest/          Connecteurs par source (World Bank, IMF WEO, FAO, ILOSTAT, UNESCO,
                 UNICEF, OMS, ITU, AfDB, UN Comtrade) + validation + stockage brut
pipeline/        Orchestration : extract → transform → imputation → projections →
                 qualité → export JSON
transform/       Modèles dbt (staging, intermediate, mart) sur DuckDB
orchestration/   Graphe d'assets Dagster
api/             FastAPI : routes v1, agent, outils, garde-fou SQL, RAG
api/routes/      agent.py (chat + SSE), copilot.py, countries.py, exports.py...
tests/           Suite complète (pipeline, API, agent, sécurité, RAG, SQL)
audit/           Rapport d'audit de sécurité
scripts/         Fixtures dbt pour la CI
```

### Flux quotidien

```
sources officielles
        │
        ▼
ingest/ ──► data/raw (brut, réversible) ──► transform/ (dbt) ──► data/warehouse.duckdb
                                                                      │
                                                        pipeline/imputation.py
                                                        pipeline/projection.py
                                                                      │
                                                        pipeline/export.py
                                                                      │
                                              DASHBOARD_DATA_DIR (JSON publiés)
                                                                      │
                                        ┌─────────────────────────────┴──────────────┐
                                        ▼                                            ▼
                              dashboard (statique)                        api/ (FastAPI + copilote)
```

`DASHBOARD_DATA_DIR` est configurable : en local on peut pointer vers
`../opendataviz-pipeline/dashboard/public/data`, et le workflow quotidien écrit
dans un dossier de staging avant de pousser vers le dépôt du dashboard.

---

## Le contrat de données

Schéma en étoile DuckDB :

| Table | Rôle |
|---|---|
| `dim_country` | 54 pays africains : ISO3, ISO2, nom, région, niveau de revenu, capitale, coordonnées |
| `dim_indicator` | Catalogue : code officiel, nom, pôle, unité, nom court |
| `dim_date` | Axe temporel |
| `fact_indicators` | Une ligne par (pays, indicateur, année) : valeur, source, statut d'imputation |
| `projections` | Prévisions par pays et indicateur, avec métadonnées de modèle |

Fichiers publiés dans `public/data/` côté dashboard :

| Fichier | Contenu |
|---|---|
| `indicators.json` | Catalogue groupé par pôle (96 indicateurs WDI + séries secondaires) |
| `country_profiles.json` | Profils pays : dernières valeurs, tendances, provenance |
| `rankings.json` | Classements continentaux par indicateur |
| `summary_stats.json` | Statistiques agrégées de la dernière coupe transversale |
| `projections.json` | Projections ML et intervalles |
| `quality_report.json` | Rapport de qualité (complétude, valeurs imputées, anomalies) |
| `map-data.json` | Séries par pays pour la carte 3D |

Les dix pôles publiés sont : Économie, Santé, Éducation, Infrastructure,
Agriculture, Travail & emploi, Environnement, Gouvernance, Démographie et
Commerce & industrie. L'ordre et les libellés vivent dans
`pipeline/config.py` (`POLES`) ; le dashboard dérive ses sélecteurs et ses
cartes directement de `indicators.json`, donc un nouveau pôle exporté par
l'agent apparaît sans modification du site.

### Méthodes

- **Imputation** : KNN par pôle (`KNNImputer`, k = 5, distance) entraînée sur les
  observations réelles, pour **tous les indicateurs chargés** (Banque mondiale et
  sources secondaires : FMI, UNICEF, OMS, ILOSTAT, UNESCO, FAOSTAT, UIT, BAD,
  Comtrade). Sont comblées les lignes `NULL` déclarées par la source et les années
  absentes entre la première observation d'un pays et la dernière année observée
  de l'indicateur ; si aucune variable du pôle n'est disponible, repli sur
  l'interpolation temporelle du pays (`*_time_interp`) puis sur la moyenne de
  colonne (`*_mean_fallback`). Chaque valeur imputée est marquée
  `is_imputed: true` avec sa méthode et reste distinguable d'une observation
  officielle dans l'API comme dans le dashboard.
- **Projections** : quatre modèles déterministes (naïve, dérive, linéaire, linéaire
  amortie) en compétition par backtest roulant sur 3 origines, pour tous les
  indicateurs observés (y compris secondaires). L'horizon de 5 ans démarre à
  l'année suivant la dernière observation de chaque série (`base_year + 1`), avec
  seuils de fiabilité (MASE ≤ 0,95, historique ≥ 10 ans, base ≤ 2 ans) et
  d'enveloppe de plausibilité ×3 exposés dans la table `projections`.
- **Qualité** : seuils de plausibilité par indicateur, détection d'aberrations et
  rapport de couverture publié avec chaque export.

---

## Démarrage rapide

Prérequis : Python 3.12+.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows : .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # puis renseigner les clés LLM si besoin

# 1. Construire l'entrepôt et publier les JSON
python -m pipeline.main all

# 2. Lancer l'API
uvicorn api.main:app --reload --port 8000
```

- Swagger : <http://localhost:8000/docs>
- OpenAPI : <http://localhost:8000/openapi.json>
- Santé : <http://localhost:8000/health>

Sur Windows, définir `PYTHONUTF8=1` et `PYTHONIOENCODING=utf-8` évite les erreurs
d'encodage pendant l'export.

---

## Pipeline

```bash
python -m pipeline.main all        # collecte, transforme, impute, projette, exporte
python -m pipeline.main pipeline   # collecte + transformation uniquement
python -m pipeline.main impute
python -m pipeline.main project
python -m pipeline.main quality
python -m pipeline.main export
```

L'ingestion peut aussi être pilotée séparément :

```bash
python -m ingest --sources worldbank,imf_weo --start-year 2000
```

Chaque exécution remplace les faits **par indicateur** : un incident réseau sur
une source ne peut pas effacer les séries des autres.

---

## API

Préfixe `/v1`, JSON, réponses paginées ou bornées.

| Méthode | Route | Description |
|---|---|---|
| `GET` | `/` | Identité du service et version |
| `GET` | `/health` | Santé, fraîcheur de l'entrepôt, qualité |
| `GET` | `/v1/meta` | Métadonnées : sources, pôles, couverture |
| `GET` | `/v1/countries` | Liste des pays |
| `GET` | `/v1/countries/{iso3}` | Fiche pays |
| `GET` | `/v1/countries/{iso3}/intelligence` | Digital twin : scores, rangs, séries, projections |
| `GET` | `/indicators` | Catalogue des indicateurs |
| `GET` | `/indicators/{code}` | Détail d'un indicateur |
| `GET` | `/v1/series/{indicator}` | Série historique |
| `GET` | `/projections/{indicator}` | Projections ML |
| `GET` | `/export/bundle` | Export CSV / Parquet / XLSX |
| `POST` | `/v1/copilot/ask` | Copilote déterministe (sans LLM) |
| `POST` | `/agent/chat` | Agent conversationnel (LLM + outils) |
| `POST` | `/agent/chat/stream` | Même agent, en streaming SSE |

Sécurité : CORS explicite, CSP, en-têtes de sécurité, clés API optionnelles
(`X-API-Key` ou `Authorization: Bearer`), quotas par IP via `slowapi`.
Voir [SECURITY.md](SECURITY.md).

---

## Copilote

L'agent expose **18 outils** au modèle, répartis en quatre familles :

| Famille | Outils |
|---|---|
| Exploration | `list_indicators`, `search_countries`, `get_country_profile`, `get_indicator_series`, `get_rankings`, `compare_countries`, `get_summary` |
| Analyse | `get_indicator_growth`, `get_regional_aggregate`, `get_correlation`, `get_outliers`, `get_top_movers`, `get_coverage`, `get_country_intelligence` |
| Production | `make_chart` (line / bar / scatter, spec portable) |
| Connaissance | `search_documentation` (BM25 sur la documentation), `run_sql` (SELECT/WITH en lecture seule) |

Garde-fous :

- `MAX_TOOL_ROUNDS = 6`, `MAX_HISTORY_MESSAGES = 16`, `MAX_TOKENS = 2200`.
- Streaming SSE : événements `delta`, `tool`, `done` (citations, journal, graphiques),
  `error`.
- `run_sql` : uniquement `SELECT`/`WITH`, une instruction, cinq tables autorisées,
  pas de commentaires ni de fonctions fichier, plafond de 200 lignes, connexion
  DuckDB en lecture seule.
- Chaque réponse factuelle renvoie des citations (indicateur, pays, année, source).

Sans clé LLM, `/agent/chat` répond `503` et `/v1/copilot/ask` reste disponible :
il s'agit du moteur déterministe, utilisable hors ligne.

---

## Variables d'environnement

| Clé | Défaut | Rôle |
|---|---|---|
| `GROQ_API_KEY` | — | Clé Groq |
| `GEMINI_API_KEY` | — | Clé Gemini |
| `LLM_PROVIDER` | `groq` | `groq` ou `gemini` |
| `LLM_MODEL` | selon le fournisseur | Modèle utilisé |
| `ALLOWED_ORIGINS` | dashboard + localhost | Liste CORS explicite |
| `API_KEYS` | — | Clés acceptées, séparées par des virgules |
| `REQUIRE_API_KEY` | `0` | Exige une clé sur toutes les routes |
| `AGENT_SITE_ONLY` | `1` | Réserve l'agent à l'origine du site |
| `DASHBOARD_DATA_DIR` | `data/export` | Dossier des JSON publiés |
| `WB_END_YEAR` | année courante − 1 | Fin de la fenêtre World Bank |
| `RATE_LIMIT_DEFAULT` | `120/minute` | Quota global |
| `TRUST_PROXY_HEADERS` | `1` | Derrière un proxy TLS (Render) |

Voir [.env.example](.env.example) pour la liste complète.

---

## Tests

```bash
pip install -r requirements-dev.txt
ruff check .
python -m pytest -q
```

La suite couvre le pipeline, l'imputation, les projections, l'export, l'API,
la sécurité, le RAG, le garde-fou SQL et les outils de l'agent.

---

## Déploiement

L'API se déploie en service web Docker (`api/Dockerfile`) : l'entrepôt et les
JSON sont construits dans l'image. Le workflow `Daily ETL Pipeline` tourne chaque
jour à 6 h UTC, met à jour l'image, puis pousse les JSON vers le dépôt du
dashboard. Détails : [DEPLOY.md](DEPLOY.md).

---

## Licence

MIT — voir [LICENSE](LICENSE).
