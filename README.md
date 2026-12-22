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
- [Snapshots versionnés](#snapshots-versionnés)
- [API](#api)
- [Copilote](#copilote)
- [Frontend](#frontend)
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
                 qualité → snapshot versionné (DuckDB + manifest + 6 JSON)
transform/       Modèles dbt (staging, intermediate, mart) sur DuckDB
orchestration/   Graphe d'assets Dagster
agent/           Service conversationnel : orchestration, langue FR/EN, mémoire
                 bornée, suivi, clarification, validation des chiffres/outils
semantic/        Couche sémantique (alias, catalogue, résolution pays/indicateurs)
analytics/       Analytics Engine déterministe (formules, scores, métadonnées)
visualization/   Visualization Engine : specs JSON validées (15 types), palettes
                 accessibles, formats, export CSV, recommandation, mutations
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
                                          data/snapshots/<version>/ (DuckDB + manifest + 6 JSON)
                                                                       | current.json
                                                       +---------------+---------------+
                                                       v                               v
                                      DASHBOARD_DATA_DIR (JSON publiés)      api/ (FastAPI, lecture seule du snapshot courant)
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
python -m pipeline.main all        # collecte, transforme, impute, projette, publie un snapshot
python -m pipeline.main pipeline   # collecte + transformation uniquement
python -m pipeline.main impute
python -m pipeline.main project
python -m pipeline.main quality
python -m pipeline.main export     # exporte et publie un nouveau snapshot versionné
python -m pipeline.main snapshots  # liste les snapshots et le courant
python -m pipeline.main rollback <version>
```

L'ingestion peut aussi être pilotée séparément :

```bash
python -m ingest --sources worldbank,imf_weo --start-year 2000
```

Chaque exécution remplace les faits **par indicateur** : un incident réseau sur
une source ne peut pas effacer les séries des autres.

### Snapshots versionnés

Chaque `export` (et `all`) construit un snapshot immuable sous
`SNAPSHOT_DIR` (défaut `data/snapshots/`), puis le publie de façon atomique :

```
data/snapshots/
  current.json                  # pointeur atomique : version + sha256 DuckDB
  <version>/                    # ex. 20261220T015346747990Z
    manifest.json               # schema_version, version, generated_at, status,
                                # sha256 (DuckDB + 6 exports), métadonnées qualité
    warehouse.duckdb            # entrepôt exact utilisé pour les exports
    exports/                    # indicators, country_profiles, rankings,
                                # summary_stats, projections, quality_report
```

- **Manifeste** (`schema_version: "1"`) : `status` vaut `candidate`, `published`
  ou `failed` ; `sha256` porte le condensat du fichier DuckDB et de chacun des
  six JSON ; `quality` reprend score global, scores par dimension et couverture
  (observations, non-nuls, pays, indicateurs, observés/imputés).
- **Publication atomique** : les cinq exports et le rapport qualité sont écrits
  dans un répertoire de staging caché avec le fichier DuckDB, puis checksumés et
  renommés en `candidate`. La bascule copie les six JSON dans
  `DASHBOARD_DATA_DIR` (remplacements fichier par fichier avec sauvegarde et
  restauration en cas d'échec), passe le manifeste à `published` et remplace
  `current.json` — seul point de commit. Une panne pendant l'export ou la
  bascule laisse l'ancien jeu intact et enregistre un manifeste `failed` ou
  `candidate` non courant.
- **Résolution API** (`api/db.py`) : si `current.json` existe, chaque connexion
  ouvre en lecture seule le `warehouse.duckdb` du snapshot après validation du
  manifeste et des checksums ; la résolution est mise en cache par version et
  invalidée dès que le pointeur change. Un pointeur corrompu, un snapshot
  incomplet ou un checksum erroné est refusé en `503`, jamais servi. Sans
  pointeur (entrepôt local historique), l'API ouvre `data/warehouse.duckdb`.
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

Le schéma DuckDB et le contenu des six JSON ne changent pas ; le workflow
quotidien continue d'écrire dans `DASHBOARD_DATA_DIR` puis de synchroniser le
dashboard et `api/BUILD_STAMP`.

---

## API

Préfixe `/v1`, JSON, réponses paginées ou bornées.

| Méthode | Route | Scope clé | Description |
|---|---|---|---|
| `GET` | `/` | — | Identité du service et version |
| `GET` | `/health` | `read` | Santé, compteurs, qualité et snapshot servi (`version`, date, checksum court) |
| `GET` | `/health/live` | — | Sonde de liveness (processus vivant), publique |
| `GET` | `/health/ready` | — | Sonde de readiness (snapshot résolu + DuckDB répond), publique |
| `GET` | `/metrics` | jeton dédié | Métriques texte Prometheus (`METRICS_ENABLED`, `METRICS_TOKEN`) |
| `GET` | `/v1/meta` | `read` | Métadonnées : sources, pôles, couverture et snapshot servi |
| `GET` | `/v1/countries/{iso3}/intelligence` | `read` | Digital twin : scores, rangs, séries, projections |
| `GET` | `/indicators` | `read` | Catalogue des indicateurs groupés par pôle (`?pole=`) |
| `GET` | `/countries` | `read` | Les 54 pays (`?region=`) |
| `GET` | `/data/{indicator_code}` | `read` | Série historique (`?country=`, `?year_from=`, `?year_to=`, `?include_imputed=`, pagination optionnelle `?limit=&offset=`) |
| `GET` | `/projections/{indicator_code}` | `read` | Projections (`?country=`, `?reliable_only=`, pagination optionnelle `?limit=&offset=`) |
| `GET` | `/export/{indicator_code}` | `export` | Export CSV / XLSX / DTA / SAV / Parquet |
| `GET` | `/export/bundle` | `export` | Export multi-indicateurs CSV / XLSX / Parquet |
| `POST` | `/v1/copilot/ask` | `agent` | Copilote déterministe (sans LLM) |
| `POST` | `/agent/chat` | `agent` | Agent conversationnel (LLM + outils) |
| `POST` | `/agent/chat/stream` | `agent` | Même agent, en streaming SSE |

Les routes `/docs`, `/redoc`, `/openapi.json` restent publiques (CSP dédiée).
Sécurité : CORS explicite, CSP, en-têtes de sécurité, clés API optionnelles
avec scopes (`X-API-Key` ou `Authorization: Bearer`), quotas par IP et par clé
via `slowapi`, budget quotidien de tokens LLM, journal d'audit structuré.
Voir [SECURITY.md](SECURITY.md) et [docs/audit/PHASE9_SECURITY_PERF_OPS.md](docs/audit/PHASE9_SECURITY_PERF_OPS.md).

### Performance, observabilité et exploitation (Phase 9)

- **Cache de réponses indexé par version** (`api/cache.py`) : les GET de lecture
  (`/indicators`, `/countries`, `/data/*`, `/projections/*`, `/v1/meta`,
  `/v1/countries/*/intelligence`) sont mémorisés en mémoire (LRU bornée,
  `API_CACHE_TTL_SECONDS` défaut 60, `API_CACHE_MAX_ENTRIES` défaut 128) sous une
  clé `(version de snapshot, checksum, endpoint, paramètres)`. Tout changement de
  pointeur (nouvelle publication ou rollback) ou de fichier en mode historique
  invalide l'ensemble du cache ; un hit n'ouvre aucune connexion DuckDB.
- **Connexions DuckDB** : ouvertes paresseusement à la première requête de la
  route et refermées en fin de requête (aucun pool persistant : les fichiers des
  anciens snapshots restent supprimables par la rétention, y compris sous
  Windows). La résolution du snapshot reste mise en cache par version.
- **Compression** : gzip sélectif (`GZIP_MINIMUM_SIZE` défaut 500 octets) sur
  les réponses assez grandes ; SSE (`text/event-stream`) et formats déjà
  compressés (xlsx, parquet, octet-stream) exclus.
- **Pagination optionnelle** : `limit` (1..10000) et `offset` sur `/data/*` et
  `/projections/*` ; sans `limit`, la réponse complète est inchangée.
- **Budget tokens/jour** (`api/budget.py`) : `DAILY_TOKEN_BUDGET` (défaut 1 000 000,
  `0` illimité). Chaque appel LLM réussi ajoute ses tokens ; une fois le budget
  atteint, `/agent/chat` et `/agent/chat/stream` répondent `429`
  (`code: token_budget_exhausted`, `Retry-After` jusqu'à minuit UTC) sans appeler
  le fournisseur. Compteur en mémoire par processus, ou Redis partagé si
  `TOKEN_BUDGET_STORAGE_URI`/`RATE_LIMIT_STORAGE_URI` vaut `redis://...`.
- **Logs structurés** (`LOG_FORMAT=json`) : une ligne JSON par événement, corrélée
  par `request_id` (valeur échoée de `X-Request-ID`, bornée et assainie).
  Événements : `http_request` (méthode, route, statut, durée), `llm_call`,
  `llm_retry`, `llm_fallback`, `agent_turn`, `audit`.
- **Audit** (`api/audit.py`, logger `api.audit`) : chaque appel `/agent/*`,
  `/export/*`, `/v1/copilot/*` et chaque refus `401/403/429` produit un
  enregistrement JSON (action, route, statut, auth `anonymous`/`key`/`invalid_key`,
  empreinte SHA-256 courte de la clé, scopes, IP, `request_id`) — jamais la clé,
  le message ni le corps de la requête.
- **Métriques Prometheus** (`GET /metrics`, `METRICS_ENABLED=1`, protection
  optionnelle par `METRICS_TOKEN`) : requêtes HTTP et latence (histogramme),
  appels LLM et tokens par fournisseur-modèle, exécutions SQL et latence,
  appels d'outils et latence, hits/misses/entrées du cache, budget tokens,
  informations snapshot et build.
- **Sondes** : `/health/live` (toujours `200`) et `/health/ready` (`200` si le
  snapshot servi est valide et DuckDB répond, `503` sinon).

---

## Copilote

L'agent expose **19 outils** au modèle, répartis en quatre familles :

| Famille | Outils |
|---|---|
| Exploration | `list_indicators`, `list_countries`, `get_country_profile`, `get_indicator_timeseries`, `get_indicator_ranking`, `compare_countries`, `get_projections` |
| Analyse | `get_indicator_growth`, `get_regional_aggregate`, `get_correlation`, `get_outliers`, `get_top_movers`, `get_coverage`, `get_country_intelligence`, `get_data_quality` |
| Production | `make_chart` (15 types validés : line, area, bar verticale/horizontale, stacked_bar, scatter, bubble, heatmap, treemap, radar, choropleth, pie, histogram, box, kpi, table ; `auto` pour recommandation ; `base_chart` + `modification` pour muter une spec) |
| Connaissance | `search_documentation` (BM25 sur la documentation), `search_reference` (contexte encyclopédique externe Wikipédia FR/EN, sans clé, cache TTL/LRU, timeout court), `run_sql` (SELECT/WITH en lecture seule) |

Garde-fous :

- Boucle agent extraite dans `agent/` (service sans dépendance HTTP) : outils
  enchaînés dans une même question, réponse en **français ou en anglais** selon
  la langue de la question, suivi de conversation via `conversation_id`
  optionnel ou `history` borné.
- `MAX_TOOL_ROUNDS = 6`, `MAX_TOOL_CALLS = 12`, `MAX_HISTORY_MESSAGES = 16`,
  `MAX_TOKENS = 2200`, sorties d'outils tronquées (`AGENT_*` pour ajuster).
- **Mémoire bornée** : sessions en RAM côté serveur (TTL 30 min, 500 sessions
  max en éviction LRU, 16 messages max par session, contenus tronqués),
  enregistrées uniquement après un tour réussi. Mono-instance par défaut ; une
  architecture multi-instances nécessitera un stockage partagé (Redis).
  La clé est le couple `(session_token, conversation_id)` : le jeton opaque
  optionnel `session_token` (corps de requête, motif `[A-Za-z0-9_-]{8,64}`,
  accepté aussi en en-tête `X-Session-Token` ou en paramètre de requête
  `session_token`) isole la mémoire entre sessions navigateur, même si un
  `conversation_id` est réutilisé ou deviné ; sans jeton, le scope vide conserve
  la compatibilité. Le jeton sert aussi de clé de quota par session (le quota
  global par IP reste appliqué). `conversation_id` est
  fourni par le client (motif `[A-Za-z0-9_-]{1,64}`) et simplement réémis dans
  la réponse lorsqu'il est présent.
- **Ambiguïté** : une mention ambiguë (ex. « Congo », « CO2 ») déclenche une
  demande de clarification déterministe via la couche sémantique, sans appel
  LLM.
- **Sorties d'outils non fiables** : encadrées par un marqueur
  `__untrusted_data__` et tronquées avant d'être renvoyées au modèle ; les
  arguments d'outils et les specs de graphique sont validés côté serveur.
- **Validation des chiffres** : les nombres de la réponse sont comparés aux
  résultats d'outils ; en cas d'écart, une tentative de correction structurée
  (JSON schema) est demandée, sinon la réponse est remplacée par un message
  prudent sans chiffre non vérifié (`warnings`). Les réponses s'appuient sur
  l'entrepôt OpenDataViz pour les indicateurs et peuvent mobiliser
  `search_reference` pour les questions générales hors entrepôt (concepts,
  institutions, histoire) ; le prompt impose de distinguer les deux et de citer
  la source externe (titre + URL), sans jamais présenter un chiffre non vérifié.
  Les sources externes sont exposées en citations dynamiques
  `web::<label>::<url>` (kind `web`). En cas d'échec réseau, l'outil renvoie
  `reference_unavailable` et l'agent indique honnêtement qu'il ne peut pas
  vérifier le point.
- **Visualization Engine** (`visualization/`) : 15 types de graphiques
  (`line`, `area`, `bar`, `stacked_bar`, `scatter`, `bubble`, `heatmap`,
  `treemap`, `radar`, `choropleth`, `pie`, `histogram`, `box`, `kpi`, `table`) décrits par une spec JSON
  versionnée (`schema_version: "1"`) validée strictement côté serveur (champs
  inconnus refusés, données non vides et séries alignées, unités portées par la
  spec, statut `observed`/`imputed`/`mixed`/`projected_reliable`, aucune chaîne
  JavaScript ni attribut `on*=`, axes non tronqués par défaut ou
  `truncate_axes: true` explicite). Les couleurs viennent de palettes
  accessibles clair/sombre (`light`/`dark`), jamais du modèle. Export de secours
  CSV/tableau pour tous les types (formules tableur neutralisées).
  Le frontend Phase 7 (`frontend/`) consomme ces specs validées telles quelles :
  ECharts pour les graphiques, cartes choroplèthes sur un GeoJSON Afrique
  embarqué (pas de MapLibre en Phase 7), composants React pour `kpi`/`table`,
  aucun code évalué.
  Recommandation déterministe (`kind="auto"`), mutations conversationnelles
  validées (`ajoute le Ghana`, `en histogramme`, `en barres horizontales`,
  `en milliards`, `tri croissant`) qui re-valident toujours la spec résultante.
- Streaming SSE (`/agent/chat/stream`) : événements `delta`, `tool`, `chart`,
  `heartbeat` (keep-alive), `done` (réponse, citations, journal, graphiques,
  `warnings`/`conversation_id` si présents) et `error` normalisé
  (`code`, `message`, `request_id`, aucune erreur brute ni clé). Avec
  `progressive: true`, les phrases complètes déjà vérifiées numériquement sont
  émises en `delta` pendant que le modèle écrit ; en cas de correction
  numérique un événement `replace` remplace le texte affiché et `done.reply`
  reste la réponse finale autoritaire. La déconnexion client annule le tour en
  cours.
- Salutations, remerciements, au revoir et questions de présentation
  (« que sais-tu faire ? ») : réponse instantanée bilingue sans appel LLM ni
  outil, avec les mêmes contrôles d'origine, de quota et de mémoire de session.
- `run_sql` : validation AST **SQLGlot** (dialecte DuckDB) en liste blanche
  (une seule instruction `SELECT`/`WITH`, nœuds et fonctions autorisés,
  cinq tables autorisées + CTE, aucun commentaire, aucune fonction de table ni
  accès fichier/schéma externe). Défense en profondeur :
  `enable_external_access=false`, mémoire et threads bornés sur la connexion,
  timeout d'exécution (défaut 5 s via `SQL_TIMEOUT_SECONDS`), plafond de
  200 lignes / 100 colonnes. Erreurs génériques avec `code` pour le LLM, détail
  dans les logs serveur. Budget par question : 1 tentative + 2 corrections SQL
  max. Le prompt système inclut le schéma des tables et les indicateurs/pays
  probables résolus par la couche sémantique. Les résultats signalent les
  valeurs imputées (`is_imputed`) et projections non fiables (`is_reliable`).
- Chaque réponse factuelle renvoie des citations (indicateur, pays, année, source).

Sans clé LLM, `/agent/chat` répond `503` et `/v1/copilot/ask` reste disponible :
il s'agit du moteur déterministe, utilisable hors ligne.

---

## Frontend

Le frontend est une application **indépendante** dans `frontend/` (Next.js 15
App Router + React 19 + TypeScript strict + ECharts 6). Il vit dans ce dépôt
sans modifier ni partager de code avec le dashboard `opendataviz-pipeline` ;
seule l'API est appelée (`/health`, `/agent/chat/stream` en SSE).

- **Parcours** : question → streaming SSE progressif (réponse, outils,
  graphiques), réponse markdown sûre, citations sources cliquables (y compris
  les sources externes `web`), état d'erreur, bouton Arrêter, Studio latéral
  (graphiques et sources), bascule FR/EN.
- **Mémoire isolée par session** : l'historique des conversations est stocké
  en `sessionStorage` (plus en `localStorage`) et purgé à la fermeture de
  l'onglet/navigateur ; l'ancienne clé locale `odv-agent-terminal-v2` est
  supprimée au démarrage. Un jeton aléatoire par session (`sess_…`, généré via
  `crypto`) est envoyé dans le corps (`session_token`) et en paramètre d'URL
  (`?session_token=…`) pour le quota par session, sans en-tête personnalisé qui
  déclencherait un préflight CORS ; l'API accepte aussi `X-Session-Token`. Le
  serveur scope sa mémoire par ce jeton et applique le quota par session. Un
  nouvel onglet/navigateur ne voit donc pas le travail précédent, même avec un
  `conversation_id` identique.
- **Copie et téléchargement** : petite icône de copie (façon ChatGPT/Claude/
  Copilot, sans libellé visible) sur chaque message utilisateur, chaque réponse
  de l'agent et sur l'analyse complète (avec sources) ; export de l'analyse et
  de chaque réponse en `.txt`. Presse-papiers avec repli `execCommand` et
  passage temporaire de l'icône en coche. Les graphiques s'exportent en
  **CSV, PNG et SVG** (les types `kpi` et `table`, rendus en composants React,
  n'exportent qu'en CSV) ; le PNG/SVG est rendu hors écran depuis la spec
  validée avec titre et fond blanc.
- **Interface** : mise en page souple inspirée des copilotes modernes (bulles
  utilisateur arrondies, réponses sans cadre, cartes de suggestion et de
  graphiques arrondies avec ombres douces, composer flottant, transitions
  discrètes), identité OpenDataViz conservée (bleu cobalt, Space Grotesk, IBM
  Plex Mono).
- **Zone d'écriture dynamique** : la zone de saisie s'agrandit automatiquement
  avec le texte (jusqu'à 144 px, puis défilement interne) et revient à sa
  taille initiale après envoi.
- **Visualisation** : rendu des 15 types de la spec validée v1 (`line`, `area`,
  `bar` verticale/horizontale, `stacked_bar`, `scatter`, `bubble`, `heatmap`,
  `treemap`, `radar`, `choropleth`, `pie`, `histogram`, `box`, `kpi`, `table`) à partir du seul JSON
  validé, sans évaluer de code. `choropleth` utilise ECharts + GeoJSON Afrique
  embarqué. Plein écran, badges de statut des données
  (observé/imputé/projeté, axe tronqué assumé, séries incomplètes).
- **Configuration** : seule la variable de build publique
  `NEXT_PUBLIC_API_BASE_URL` est utilisée (défaut local
  `http://127.0.0.1:8000`). Aucune clé LLM n'est jamais présente dans le
  bundle.

```bash
cd frontend
npm ci
npm run dev          # http://127.0.0.1:5173
npm run typecheck    # TypeScript strict
npm run build        # build Next.js de production
npm run start        # sert le build Next.js (serveur Node)
```

Le déploiement Render actuel utilise `frontend/Dockerfile` (image Next.js,
`next start`) ; une migration vers un site statique Render est décrite dans
[DEPLOY.md](DEPLOY.md). La validation frontend de cette version s'appuie sur
`npm run typecheck` et `npm run build` (les dépendances Vitest/Playwright des
anciens tests ne sont pas installées dans le `package.json` Next actuel).

---

## Variables d'environnement

| Clé | Défaut | Rôle |
|---|---|---|
| `GROQ_API_KEY` | — | Clé Groq |
| `GEMINI_API_KEY` | — | Clé Gemini (SDK officiel `google-genai`) |
| `LLM_PROVIDER` | `groq` | `groq` ou `gemini` |
| `LLM_MODEL` | `openai/gpt-oss-120b` | Modèle Groq (n'affecte pas Gemini) |
| `GEMINI_MODEL` | — | Modèle Gemini, obligatoire si `LLM_PROVIDER=gemini` |
| `GEMINI_FALLBACK_MODEL` | - | Modèle Gemini de secours optionnel |
| `GEMINI_THINKING_LEVEL` | `low` | Niveau de réflexion Gemini 3 (`minimal`, `low`, `medium`, `high`, ou `off` pour le défaut fournisseur) ; plus bas = premier token plus rapide |
| `LLM_TIMEOUT_SECONDS` | `30` | Timeout d'un appel LLM |
| `LLM_STREAM_TIMEOUT_SECONDS` | `60` | Timeout d'un appel LLM en streaming |
| `LLM_MAX_RETRIES` | `2` | Retries par modèle sur 429/5xx/timeout |
| `SQL_TIMEOUT_SECONDS` | `5` | Timeout d'exécution de `run_sql` |
| `SQL_MEMORY_LIMIT` | `256MB` | Plafond mémoire DuckDB appliqué par `run_sql` |
| `SQL_THREADS` | `2` | Plafond de threads DuckDB appliqué par `run_sql` |
| `ALLOWED_ORIGINS` | `https://opendataviz-agent-web.onrender.com` + `localhost:4321` + `localhost:5173` | Liste CORS explicite (origine morte retirée) |
| `API_KEYS` | — | Clés acceptées, séparées par des virgules ; scopes optionnels `<clé>:read+export` (sans scope = tous) |
| `REQUIRE_API_KEY` | `0` | Exige une clé sur toutes les routes |
| `ALLOWED_HOSTS` | vide | Liste blanche d'hôtes (`TrustedHostMiddleware`) ; à renseigner en production |
| `ALLOW_WILDCARD_CORS` | `0` | Autorise `*` dans `ALLOWED_ORIGINS` (déconseillé) |
| `RATE_LIMIT_STORAGE_URI` | `memory://` | Compteurs de quotas (Redis si multi-instances) |
| `MAX_REQUEST_BODY_BYTES` | `65536` | Taille maximale du corps de requête |
| `DAILY_TOKEN_BUDGET` | `1000000` | Budget quotidien de tokens LLM (`0` = illimité) |
| `TOKEN_BUDGET_STORAGE_URI` | = `RATE_LIMIT_STORAGE_URI` | Stockage Redis optionnel du compteur de tokens |
| `API_CACHE_TTL_SECONDS` | `60` | TTL du cache de réponses GET (`0` = désactivé) |
| `API_CACHE_MAX_ENTRIES` | `128` | Entrées max du cache (LRU) |
| `GZIP_MINIMUM_SIZE` | `500` | Taille minimale avant compression gzip (`0` = désactivé) |
| `LOG_FORMAT` | `text` | `json` pour des logs structurés sur stderr |
| `LOG_LEVEL` | `INFO` | Niveau racine quand `LOG_FORMAT=json` |
| `METRICS_ENABLED` | `1` | Expose `GET /metrics` (`0` = 404) |
| `METRICS_TOKEN` | vide | Jeton `Bearer`/`X-API-Key` exigé sur `/metrics` s'il est défini |
| `ENV` | vide | `production` active l'avertissement `ALLOWED_HOSTS` vide |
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
| `DASHBOARD_DATA_DIR` | `data/export` | Dossier des JSON publiés (bascule atomique depuis le snapshot) |
| `SNAPSHOT_DIR` | `data/snapshots` | Stockage des snapshots versionnés et de `current.json` |
| `SNAPSHOT_RETENTION` | `5` | Nombre de snapshots publiés conservés (`0` = illimité) |
| `WB_END_YEAR` | année courante − 1 | Fin de la fenêtre World Bank |
| `RATE_LIMIT_DEFAULT` | `120/minute` | Quota global |
| `TRUST_PROXY_HEADERS` | `1` | Derrière un proxy TLS (Render) |
| `NEXT_PUBLIC_API_BASE_URL` | `http://127.0.0.1:8000` (local) / URL API Render (prod) | *Frontend (build)* : URL de base de l'API, sans clé |

Voir [.env.example](.env.example) et [frontend/.env.example](frontend/.env.example)
pour la liste complète. Aucune clé LLM ne doit être exposée via des variables `NEXT_PUBLIC_*`.

---

## Tests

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
conversationnel (`agent/`, langue FR/EN, mémoire bornée et isolée par jeton de
session, validation des chiffres, clarification, streaming SSE, références
externes Wikipédia avec transport mocké et citations `web`), l'accès concurrent
à la mémoire et le Visualization Engine (`visualization/`, 12 specs,
validations, palettes, exports, mutations).

Phase 9 (`tests/test_phase9.py`, `tests/test_docs_sync.py`) : scopes de clés,
journal d'audit, budget tokens, cache par version de snapshot et invalidation,
compression gzip/SSE, métriques Prometheus, logs JSON corrélés, sondes,
pagination, alignement documentation ↔ code. Script de charge local :
`python scripts/loadtest.py` (seuils en tête de script, rapport dans
`docs/audit/PHASE9_LOADTEST.md`).

Frontend (dans `frontend/`) : `npm run typecheck` et `npm run build` valident
l'application Next.js (cartes ECharts, exports CSV/PNG/SVG, sessionStorage et
jeton de session, copie des messages, zone de saisie auto-extensible). Les
anciens tests Vitest/Playwright sont conservés dans `frontend/tests/` mais leurs
dépendances ne sont plus installées dans le `package.json` actuel.

---

## Déploiement

L'API se déploie en service web Docker (`api/Dockerfile`) sur Render Free :
l'entrepôt, le snapshot publié (manifeste + DuckDB + six JSON) et le pointeur
`current.json` sont construits dans l'image. Le frontend se déploie séparément
comme second service web Docker (`frontend/Dockerfile`, Next.js). Le workflow
`Daily ETL Pipeline` tourne chaque jour à 6 h UTC, met à jour l'image, puis
pousse les JSON vers le dépôt du dashboard.

**Maintien éveillé Render** : un service web Free s'endort après ~15 min sans
trafic et le quota de **750 h d'instance/mois par workspace est partagé** entre
tous les services web Free (deux services 24/7 ≈ 1460 h épuiseraient le quota
et suspendraient les services). Le workflow `.github/workflows/keep-alive.yml`
pinge donc uniquement l'API (`/health/live`) toutes les 5 minutes (≈ 730 h/mois,
marge incluse), avec 3 tentatives et `workflow_dispatch` manuel. Le frontend
reste ainsi éveillé à la demande, ou peut être migré en site statique Render
(gratuit, sans spin-down et hors quota d'heures) selon [DEPLOY.md](DEPLOY.md).
Les workflows planifiés GitHub peuvent être désactivés après 60 jours sans
activité du dépôt : prévoir un cron externe (UptimeRobot, cron-job.org) en
secours. Détails : [DEPLOY.md](DEPLOY.md).

---

## Licence

MIT — voir [LICENSE](LICENSE).
