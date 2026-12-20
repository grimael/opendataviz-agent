# Dette technique et anomalies — OpenDataViz Agent

- **Date :** 2026-12-19 — base `34bc2c6`
- **Périmètre :** code `api/`, `pipeline/`, `ingest/`, `transform/`, `orchestration/`, CI/Docker, documentation.
- **Méthode :** revue de code, exécution `pytest -q` (228 passed, 1 skipped), `ruff check .` (OK), sondes SQL et HTTP sur données locales (voir `SECURITY_AUDIT.md` § 4).
- **Règle de lecture :** chaque anomalie sépare la **cause vérifiée** de l'**hypothèse**. Aucune correction n'est appliquée en Phase 0.
- **Renvois :** les constats de sécurité sont détaillés dans `SECURITY_AUDIT.md` (S-xx) et les anomalies d'architecture dans `ARCHITECTURE_AUDIT.md` (A-xx).

---

## 1. Synthèse par gravité

| Gravité | Nombre | IDs |
|---|---|---|
| Élevée | 1 | TD-01 (= S-01) |
| Moyenne | 8 | TD-02, TD-03, TD-04, TD-05, TD-06, TD-07, TD-08, TD-09 |
| Basse | 8 | TD-10 à TD-17 |

Aucune anomalie « bloquante » n'empêche le fonctionnement actuel de l'API ou du pipeline sur données existantes ; les risques portent sur la **sécurité SQL**, la **qualité de service LLM**, l'**observabilité**, et l'**écart à la cible produit** (frontend, visualisation, snapshots).

---

## 2. Anomalies détaillées

### TD-01 — Garde-fou SQL contournable (scan de remplacement DuckDB)

- **Statut :** À AMÉLIORER (faille vérifiée)
- **Gravité :** Élevée — identique à **S-01** (`SECURITY_AUDIT.md`)
- **Description :** `run_readonly_sql(con, "SELECT * FROM '<fichier>'" )` lit un fichier local (CSV/Parquet/JSON) hors périmètre ; la regex de tables ne contrôle pas les références entre guillemets et aucun token interdit ne couvre les chemins. Vérifié par sonde : un CSV temporaire contenant `secret=hello` a été lu et renvoyé.
- **Fichier :** `api/sql_guard.py` (`validate_sql`, `_TABLE_REF`, `FORBIDDEN_TOKENS`, `run_readonly_sql`).
- **Cause vérifiée :** validation par regex + liste noire de mots-clés au lieu d'une analyse syntaxique (SQLGlot absent des dépendances).
- **Impact :** lecture de fichiers lisibles par l'utilisateur `app` dans le conteneur si le LLM (ou une injection de prompt) produit une telle requête. Écriture impossible (connexion `read_only=True`). Limité par le rate limit (6/min · 40/h) et la garde d'origine.
- **Correctif proposé :** validation AST SQLGlot (dialecte `duckdb`) avec liste blanche d'expressions, de fonctions et de tables (identifiants uniquement), refus des littéraux en position de table et des fonctions de table ; en défense en profondeur, restreindre l'accès externe DuckDB (ex. `enable_external_access=false`) ou refuser explicitement `FROM`/`JOIN` suivis d'un littéral.
- **Test de validation :** `run_readonly_sql(con, "SELECT * FROM '<tmp>.csv'")` → erreur sans lecture ; tests SQLGlot `FROM 'x'`, `JOIN 'x'`, `FROM read_csv(...)`, `FROM query(...)` ; non-régression sur les requêtes des 18 outils et les requêtes légitimes (sous-requêtes, alias, quoting `"dim_country"`, `main.dim_country`).
- **Dépendance :** Phase 3 de la roadmap ; ajout de `sqlglot` aux `requirements`.

### TD-02 — Faux positifs du garde-fou SQL et absence de limite d'exécution

- **Statut :** À AMÉLIORER
- **Gravité :** Moyenne — identique à **S-02**
- **Description :** la liste noire de tokens rejette des requêtes légitimes (`SELECT 'DROP TABLE ...'`, `SELECT ';'`, `WITH RECURSIVE`) et laisse passer des fonctions scalaires arbitraires (`current_setting('threads')` vérifié). Aucun timeout d'exécution, aucune limite mémoire/CPU par requête ; `_short_error` renvoie l'erreur DuckDB tronquée à 300 caractères au modèle.
- **Fichier :** `api/sql_guard.py`.
- **Cause vérifiée :** contrôle lexical (regex/tokens) ; pas de `SET statement_timeout` / limite DuckDB ; pas de compteur d'échecs SQL.
- **Impact :** requête coûteuse bloquant un worker ; mauvaise expérience agent sur requêtes correctes ; fuite d'informations de schéma dans les erreurs.
- **Correctif proposé :** voir TD-01 + liste blanche de fonctions + timeout d'exécution (interruption/limite DuckDB) + erreurs génériques côté LLM (détail en logs serveur) + max 2 tentatives de correction SQL.
- **Test de validation :** `SELECT 'DROP TABLE x' AS s` autorisé ; requête lente interrompue ; réponse d'erreur sans message DuckDB brut ; compteur de tentatives respecté.

### TD-03 — Couche sémantique absente et résolution ad hoc des entités

- **Statut :** ABSENTE (couche sémantique) / PARTIELLEMENT IMPLÉMENTÉE (résolution)
- **Gravité :** Moyenne
- **Description :** aucune couche sémantique dérivée du schéma réel. La résolution d'indicateur se limite à un match exact code ou `short_name` (`_resolve_indicator`), la résolution pays à un match exact nom/ISO (`_resolve_country`, lignes 39–51), et le copilote possède ses propres 11 groupes de mots-clés (`api/copilot.py`). Il n'y a ni synonymes partagés, ni unités/périodes disponibles par indicateur dans `list_indicators`, ni règles métier centralisées.
- **Fichier :** `api/agent_tools.py`, `api/copilot.py`, absence de module `semantic/`.
- **Cause vérifiée :** fonctions de résolution locales aux outils (`_resolve_indicator`, `_resolve_country`) et mots-clés propres au copilote ; pas de module dédié ; catalogue = `dim_indicator` sans table de synonymes.
- **Impact :** l'agent doit deviner les `short_name`/codes ; réponses erronées ou demandes de clarification ; incohérence entre copilote déterministe et outils agent ; ambiguïtés pays non signalées (`_resolve_country` prend la première correspondance).
- **Correctif proposé :** module `semantic/` construit au démarrage depuis `dim_indicator`, `dim_country`, `dim_date`, `fact_indicators`, `projections` : alias FR/EN d'indicateurs et de pays (Côte d'Ivoire/Ivory Coast/CIV, Congo-Brazzaville vs Congo-Kinshasa), unités, années disponibles, statut d'imputation, mapping des 10 pôles ; fonctions `resolve_indicator`, `resolve_country`, `resolve_indicator_set` partagées par les outils et le copilote ; gestion d'ambiguïté retournant des candidats. La table d'alias devrait être testée contre le catalogue réel (124 indicateurs, 54 pays).
- **Test de validation :** tests unitaires de résolution (« PIB » → `gdp`, « croissance » → `gdp_growth` selon le catalogue réel, accents/typos, ISO2/ISO3, noms FR/EN) ; test de non-régression `Niger`/`Nigeria` ; test ambiguïté ; test que tout `short_name` déclaré existe dans `dim_indicator`.

### TD-04 — Fournisseur Gemini non officiel, configuration incomplète et modèle par défaut non vérifié

- **Statut :** PARTIELLEMENT IMPLÉMENTÉE
- **Gravité :** Moyenne (risque de panne totale en mode Gemini)
- **Description :** `api/llm.py` appelle Gemini via l'endpoint OpenAI-compatible avec `openai.OpenAI`, pas via le SDK officiel `google-genai`. Les variables `GEMINI_MODEL` et `GEMINI_FALLBACK_MODEL` n'existent pas (`LLM_MODEL` unique). Le modèle par défaut `gemini-3.6-flash` n'a pas été vérifié auprès de l'API (aucune clé en local). Pas de retry/backoff structuré (`max_retries=1` côté SDK), pas de suivi de tokens (`completion.usage` ignoré), pas de fallback de modèle, pas d'interface fournisseur abstraite.
- **Fichier :** `api/llm.py` (lignes 22–65), `.env.example`, `api/routes/agent.py`.
- **Cause vérifiée :** code écrit pour deux fournisseurs compatibles OpenAI ; configuration limitée à `LLM_PROVIDER`, `LLM_MODEL`, `GROQ_API_KEY`, `GEMINI_API_KEY` ; `max_retries=1`, `timeout=30.0`.
- **Impact :** toute requête agent avec `LLM_PROVIDER=gemini` risque un 404 modèle ; pas de visibilité coût/tokens ; pas de résilience 429/réseau au-delà d'un unique retry SDK.
- **Correctif proposé :** interface `LLMProvider` + adaptateurs `GeminiProvider` (SDK `google-genai`, variables `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_FALLBACK_MODEL`, retries/backoff sur 429/5xx avec respect `Retry-After`, timeouts, streaming, comptage tokens/usage) et `GroqProvider` (OpenAI-compatible). Valider les identifiants de modèle au démarrage ou via test de configuration ; pas de modèle en dur non vérifié.
- **Test de validation :** tests avec client mocké (succès, 429 puis succès, 5xx, timeout, fallback modèle, streaming, usage tokens) ; test de configuration env ; test que la clé n'apparaît jamais dans les logs/réponses. Test réel hors CI avec clé (documenté).

### TD-05 — Export JSON non atomique et sans encodage explicite

- **Statut :** À AMÉLIORER
- **Gravité :** Moyenne (publication)
- **Description :** `export_all` écrit 5 JSON puis `export_quality_report` écrit le 6e ; chaque `open(path, "w")` n'a pas d'`encoding` explicite et écrit directement dans le dossier final (`json.dump(..., indent=2)` ou `separators=(",", ":")`). Une interruption ou une exception au milieu laisse un dossier partiellement mis à jour.
- **Fichier :** `pipeline/export.py` (lignes 91–92, 116–117, 185–189, 260–261, 394–395, 468–469).
- **Cause vérifiée :** lecture du code ; écritures séquentielles dans `DASHBOARD_DATA_DIR`.
- **Impact :** un consommateur (dashboard, CI copiant `export/`) peut lire un jeu mixte ancien/nouveau ou tronqué. Le `json.dump` par défaut `ensure_ascii=True` limite l'impact d'encodage sur Windows, mais l'absence d'`encoding="utf-8"` reste une fragilité.
- **Correctif proposé (nécessite validation car touche au pipeline) :** écrire dans un répertoire temporaire du même volume puis basculer par renommage atomique ; `encoding="utf-8"` explicite ; invariant « tout ou rien ».
- **Test de validation :** simuler une exception entre le 3e et le 4e fichier et vérifier que le dossier publié reste la version précédente complète ; vérifier le contenu UTF-8.

### TD-06 — Absence de snapshots versionnés du warehouse et de rollback

- **Statut :** ABSENTE
- **Gravité :** Moyenne (traçabilité/réversibilité)
- **Description :** `data/warehouse.duckdb` est un fichier unique écrasé par le pipeline ; l'image Docker le construit au build (`RUN python -m pipeline.main all` dans `api/Dockerfile`) ; ni l'API ni le pipeline n'exposent version, date, checksum, statut qualité ou rollback.
- **Fichier :** `api/db.py`, `api/Dockerfile`, `pipeline/load.py`, `pipeline/main.py`, `.github/workflows/etl.yml`.
- **Cause vérifiée :** pas de module de snapshot ; `get_connection` ouvre directement `DB_PATH`.
- **Impact :** impossible d'identifier la version de données servie par une instance ; pas de retour arrière ; redéploiement dépendant d'un rebuild.
- **Correctif proposé :** manifeste de snapshot (`version`, `generated_at`, `sha256`, `status`, métadonnées qualité) + publication atomique (fichier versionné + pointeur/renommage) + résolveur de snapshot dans `api/db.py` + option rollback ; schéma DuckDB inchangé.
- **Test de validation :** tests de sélection du snapshot courant, intégrité checksum, refus d'un snapshot incomplet/corrompu, rollback vers N-1, lecture API de la version servie.

### TD-07 — Mémoire conversationnelle non persistée et dépendante du client

- **Statut :** PARTIELLEMENT IMPLÉMENTÉE
- **Gravité :** Moyenne (produit)
- **Description :** l'agent reçoit `history` du client (max 16 messages × 2 000 caractères, rôles `user|assistant`), sans session serveur, sans expiration, sans résumé. Les questions de suivi (« ajoute le Ghana », « et en 2020 ? ») reposent entièrement sur le LLM et l'historique envoyé.
- **Fichier :** `api/routes/agent.py` (`ChatRequest`, `MAX_HISTORY_MESSAGES`).
- **Cause vérifiée :** conception stateless ; aucune table/session ; aucun store.
- **Impact :** perte de contexte au rechargement, pas de mémoire multi-tours fiable, pas de contrôle serveur de la fenêtre, duplication dans l'historique client.
- **Correctif proposé :** mémoire serveur bornée (TTL, taille max, troncature/résumé) ou choix explicite documenté de rester client-only ; résolution structurée des références (« le », « ce pays ») à partir de l'état du dernier tour (pays/indicateurs) ; tests d'expiration et de bornes.
- **Test de validation :** test session multi-tours bornée, expiration, rôle interdit, tentative d'injection via historique.

### TD-08 — Aucun frontend ni moteur de visualisation dans le dépôt agent

- **Statut :** ABSENTE
- **Gravité :** Moyenne (écart à la cible produit)
- **Description :** le dépôt ne contient aucun code frontend (pas de `.tsx/.ts/.astro/.vue/.css` applicatif). Le dashboard vit dans un autre dépôt (`opendataviz-pipeline`). `make_chart` ne produit que des specs JSON `line`, `bar`, `scatter` ; aucun rendu ECharts/MapLibre, aucun export PNG/SVG/CSV depuis un graphique, pas de types area/stacked/bubble/heatmap/treemap/choropleth/radar/KPI/table, pas de plein écran ni clair/sombre.
- **Fichier :** absence de `frontend/` ; `api/agent_tools.py` (`make_chart`).
- **Cause vérifiée :** audit de l'arborescence (voir `ARCHITECTURE_AUDIT.md` A-04).
- **Impact :** l'exigence d'application Agent indépendante avec son propre frontend n'est pas satisfaite ; la moitié « rendu » de la visualisation n'existe pas dans ce dépôt.
- **Correctif proposé :** Phase 6 (schéma de spec validé + moteur de visualisation côté frontend) et Phase 7 (frontend React + TypeScript + Vite + ECharts + MapLibre + design system WCAG 2.2 AA), consommant les contrats API existants sans intégration au dashboard.
- **Test de validation :** build frontend, tests composants, validation de schéma de spec, tests E2E SSE → graphique, export PNG/SVG/CSV, accessibilité automatisée (axe) + vérifications manuelles clavier/contraste.

### TD-09 — Absence d'observabilité, de suivi des tokens et de cache par version

- **Statut :** ABSENTE / PARTIELLEMENT IMPLÉMENTÉE
- **Gravité :** Moyenne
- **Description :** logs texte, `X-Request-ID`, `lru_cache` (client LLM, clés API, origines) ; pas de métriques, pas de tracing, pas de logs structurés par requête (provider, modèle, latence, tokens, coût, outils, résultat SQL), pas de budget de tokens, pas de cache de résultats/métadonnées indexé par version de données.
- **Fichier :** `api/main.py`, `api/llm.py`, `api/routes/agent.py`, `api/db.py`.
- **Cause vérifiée :** `completion.usage` jamais lu ; aucun middleware de métriques ; connexion DuckDB par requête sans cache.
- **Impact :** impossibilité de diagnostiquer latence/coût/qualité en production, pas de maîtrise de la dépense LLM, pas de gain de performance sur requêtes répétées.
- **Correctif proposé :** logs structurés JSON (request_id, route, durée, provider/modèle, tokens in/out, outils, statut), compteurs métriques, export OTLP/Prometheus optionnel, éventuellement Langfuse (licence à clarifier) ; budget tokens par clé/jour ; cache en mémoire ou Redis indexé par `snapshot_version` avec invalidation au changement de version.
- **Test de validation :** test qu'un appel agent émet un log structuré avec tokens (client mocké fournissant `usage`) ; test de dépassement de budget → 429 ; test d'invalidation du cache après changement de snapshot.

### TD-10 — Documentation désynchronisée du code

- **Statut :** À AMÉLIORER
- **Gravité :** Basse — identique à **A-01 / S-05**
- **Description :** `SECURITY.md` et `audit/SECURITY-AUDIT-2026-12.md` citent `max_tokens=700` (code : `MAX_TOKENS=2200`) et d'anciens noms d'outils (`search_countries`, `get_indicator_series`, `get_rankings`, `get_summary`) au lieu des 18 noms actuels ; `README.md` documente `GET /indicators/{code}` qui renvoie 404 (vérifié par sonde). `.env.example` ne mentionne pas de variables Gemini dédiées (`GEMINI_MODEL`, `GEMINI_FALLBACK_MODEL`).
- **Fichier :** `README.md`, `SECURITY.md`, `DEPLOY.md`, `audit/SECURITY-AUDIT-2026-12.md`, `.env.example`, `api/routes/indicators.py`.
- **Cause vérifiée :** évolutions du code sans mise à jour documentaire ; comparaison directe doc ↔ code.
- **Impact :** maintenance et revues de sécurité faussées ; attentes erronées sur l'API ; audit antérieur non marqué comme historique.
- **Correctif proposé :** marquer l'audit de décembre comme historique, corriger les chiffres, générer un test qui compare les noms d'outils de `TOOL_SCHEMAS` à la doc, décider d'implémenter ou retirer `/indicators/{code}`, compléter `.env.example`.
- **Test de validation :** test de cohérence doc/`TOOL_SCHEMAS` ; test HTTP des routes documentées dans le README.

### TD-11 — Deux chemins d'ingestion et chaîne dbt/Dagster déconnectée

- **Statut :** EXISTANTE MAIS À AMÉLIORER (dette d'architecture)
- **Gravité :** Basse (fonctionnel) / Moyenne (maintenance)
- **Description :** le flux quotidien utilise `pipeline/extract.py` + `pipeline/multi_source.py` (appels directs aux fonctions `*_resource` des sources) ; le chemin `ingest/pipeline.py` (dlt, validation Pandera, `RawStore` vintages + sha256) n'est pas exécuté en production. `transform/` (dbt) construit `data/analytics.duckdb` depuis `data/raw/**` (fixtures en CI) et n'est pas lu par l'API ni par le warehouse ; Dagster n'est pas exécuté par `etl.yml`.
- **Fichier :** `pipeline/extract.py`, `pipeline/multi_source.py`, `ingest/pipeline.py`, `transform/`, `orchestration/`, `.github/workflows/etl.yml`.
- **Cause vérifiée :** absence d'appel au chemin `ingest` dans `pipeline/main.py` ; `dbt` et `orchestration` cantonnés à la CI.
- **Impact :** duplication de logique de parsing/normalisation, deux sources de vérité potentielles, valeur non exploitée des vintages/manifests sha256 pour la traçabilité.
- **Correctif proposé :** ne **pas** toucher au pipeline en Phase 1 ; documenter le chemin de production comme source de vérité ; convergence ultérieure (hors périmètre) après validation explicite du porteur, en branchant les sources via le raw store ou en supprimant le chemin redondant avec tests de non-régression comparant les sorties des deux parseurs.
- **Test de validation :** tests de parité des sorties (worldbank, imf) entre les deux chemins ; test end-to-end sur fixtures.

### TD-12 — Dépendances partiellement non épinglées, pas de lockfile, écart Python local/CI

- **Statut :** PARTIELLEMENT IMPLÉMENTÉE
- **Gravité :** Basse
- **Description :** `requirements.txt` utilise des `>=` pour la plupart des paquets (seuls `langgraph==1.2.24`, `dlt[duckdb,parquet]==1.32.0`, `slowapi<0.2`, etc. sont contraints) ; pas de lockfile (pip-tools/uv/poetry). L'environnement local audité est Python 3.14.7 (fastapi 0.141.1, duckdb 2.0.1, openai 3.14.1, langgraph 1.2.24, dlt 1.32.0) alors que la CI et le Docker utilisent Python 3.12 ; `pyproject.toml` déclare `requires-python >=3.12`. Dependabot surveille pip + actions.
- **Fichier :** `requirements*.txt`, `pyproject.toml`, `.github/workflows/ci.yml`, `api/Dockerfile`, `.github/dependabot.yml`.
- **Cause vérifiée :** lecture des fichiers de dépendances ; versions locales collectées.
- **Impact :** dérive possible entre environnements ; reproduction des builds moins déterministe ; risque de régression silencieuse à chaque installation.
- **Correctif proposé :** générer un lockfile (hashes) ou épingler les versions critiques ; ajouter `google-genai`, `sqlglot` avec bornes ; aligner la version Python de développement sur la CI (3.12) ou tester aussi en 3.14.
- **Test de validation :** installation reproductible depuis le lockfile en CI ; matrice de versions si souhaité.

### TD-13 — Corpus RAG figé, limité à 4 fichiers et non rechargé

- **Statut :** PARTIELLEMENT IMPLÉMENTÉE
- **Gravité :** Basse
- **Description :** `api/knowledge.py` fait un BM25 lexical sur `README.md`, `SECURITY.md`, `DEPLOY.md`, `audit/SECURITY-AUDIT-2026-12.md`, chargé à l'import du module. Les nouveaux documents (`docs/audit/*.md`, documentation produit) ne sont pas indexés ; le screening lexical plafonne les recherches sémantiques. Aucun embedding.
- **Fichier :** `api/knowledge.py`.
- **Cause vérifiée :** lecture du module ; liste de fichiers en dur ; chargement module-level.
- **Impact :** réponses documentaires limitées et dépendantes d'un corpus possiblement obsolète (voir TD-10).
- **Correctif proposé :** corpus explicitement géré et rechargement à chaud ou au déploiement ; ajouter les documents pertinents (sémantique, méthodologie, dataset) ; évaluation du besoin d'embeddings ultérieurement. Ne pas indexer des documents contenant des instructions opérationnelles non destinées au modèle.
- **Test de validation :** test qu'un document ajouté est retrouvé après rechargement ; test de non-régression des questions documentaires existantes.

### TD-14 — Rate limiting en mémoire (`memory://`) et absence de scopes/clés

- **Statut :** PARTIELLEMENT IMPLÉMENTÉE
- **Gravité :** Basse (élevée si montée en charge multi-workers)
- **Description :** limiteurs slowapi + `GlobalRateLimitMiddleware` sur stockage `memory://`, compteurs locaux au processus ; `API_KEYS` sans scopes ni journal d'audit ; `ALLOWED_HOSTS` vide par défaut (TrustedHost désactivé) ; une origine morte `opendataviz-dashboard.onrender.com` demeure dans les origines par défaut.
- **Fichier :** `api/limiter.py`, `api/security.py`, `api/main.py`, `.env.example`.
- **Cause vérifiée :** configuration par défaut ; lecture du code.
- **Impact :** quotas multipliés par worker/instance ; pas de révocation par usage ; pas d'audit des appels.
- **Correctif proposé :** stockage Redis partagé (ou coller à une instance unique documentée) ; scopes de clés (`read`, `export`, `agent`) ; journal d'audit ; renseigner `ALLOWED_HOSTS` en production ; retirer l'origine morte.
- **Test de validation :** test avec deux instances/workers simulés partageant les compteurs ; test de rejet Host ; test de scope.

### TD-15 — Absence de benchmark Text-to-SQL et d'évaluations de régression LLM

- **Statut :** ABSENTE
- **Gravité :** Moyenne (qualité produit)
- **Description :** 5 tests `test_eval_*` dans `test_agent_tools.py` vérifient des scénarios isolés ; aucun corpus ≥ 100 questions/réponses de référence, aucune mesure d'exactitude SQL/résultat, latence, tokens, taux de correction, régression par prompt. `test_sql_guard.py` ne couvre pas S-01. Pas de tests du SDK Gemini réel ni de vrai fournisseur.
- **Fichier :** `tests/`, absence de répertoire `benchmarks/`.
- **Cause vérifiée :** inventaire des tests (214 fonctions `test_` AST ; 228 passed, 1 skipped).
- **Impact :** impossible de démontrer objectivement la cible ≥ 95 % sur ≥ 100 questions ou de prévenir une régression.
- **Correctif proposé :** corpus versionné de ≥ 100 questions bilingues (FR/EN) avec SQL/ambiguïté/réponse de référence, exécuté en mode déterministe (sans LLM) pour la partie outils/SQL et avec LLM réel hors CI pour la génération ; seuil d'acceptation 95 %, rapport de métriques (exactitude résultat, exécution, retries, latence, tokens) ; tests de non-régression SQLGlot.
- **Test de validation :** rapport de benchmark reproductible ; seuil bloquant en CI (partie déterministe) + job périodique pour le LLM.

### TD-16 — Séparation incomplète API ↔ pipeline et absence de couche de service

- **Statut :** PARTIELLEMENT IMPLÉMENTÉE
- **Gravité :** Basse
- **Description :** `api/` importe directement `pipeline/config.py` (`DB_PATH`, `POLES`) et `pipeline/export.py` (`indicator_source`) ; la boucle agent, les outils et les prompts résident dans `api/routes/agent.py` (route + orchestration + prompt + erreurs), peu testable sans passer par HTTP. `api/agent_tools.py` concentre 18 outils, schémas et dispatch dans ~1 480 lignes.
- **Fichier :** `api/routes/agent.py`, `api/agent_tools.py`, `api/db.py`, `api/intelligence.py`, `api/copilot.py`.
- **Cause vérifiée :** évolution incrémentale ; imports directs vérifiés.
- **Impact :** couplage API/configuration pipeline ; tests unitaires plus difficiles ; taille de fichier ; pas de frontière claire pour brancher la couche sémantique et le nouveau SQL engine.
- **Correctif proposé :** extraire la boucle agent dans un service `agent/` (orchestration, prompts, mémoire), déplacer les paramètres de données dans un module de configuration partagé ou un accès via `api/db.py`, découper `agent_tools.py` par domaine (sans changer les noms/args d'outils exposés au LLM).
- **Test de validation :** tests unitaires du service sans HTTP ; non-régression des 18 schémas d'outils et des tests API existants.

### TD-17 — Captures/limites de requêtes et gestion d'erreurs HTTP agent incomplète

- **Statut :** PARTIELLEMENT IMPLÉMENTÉE
- **Gravité :** Basse
- **Description :** `/agent/chat/stream` renvoie HTTP 200 même en cas d'erreur applicative (événement `error` dans le flux) ; pas de heartbeat SSE ; les erreurs LLM sont traduites en messages français par code (`429`, `401`, `504`, `502`, `503`) sans corps d'erreur structuré ni code fournisseur ; un seul timeout client de 30 s ; pas de gestion de déconnexion client documentée dans la boucle d'outils.
- **Fichier :** `api/routes/agent.py`, `api/llm.py` (`_friendly_llm_error`).
- **Cause vérifiée :** lecture du code ; tests faux client.
- **Impact :** difficulté côté frontend à distinguer les erreurs avant le flux ; flux bloqués sans heartbeat derrière proxy ; diagnostic fournisseur limité.
- **Correctif proposé :** contrats d'erreur normalisés (`code`, `message`, `request_id`), heartbeat SSE, annulation coopérative, journalisation structurée, à intégrer en Phase 2/7.
- **Test de validation :** tests SSE (erreur, annulation, heartbeat), tests des codes d'erreur.

---

## 3. Priorisation proposée

| Ordre | IDs | Raison |
|---|---|---|
| 1 | TD-01, TD-02 | Faille vérifiée + fiabilité SQL |
| 2 | TD-04, TD-17 | Fiabilité LLM et contrat d'erreur |
| 3 | TD-03 | Qualité de compréhension et cohérence agent/copilote |
| 4 | TD-06, TD-05 | Traçabilité et publication atomique (touche pipeline → validation requise) |
| 5 | TD-08 | Écart produit visible (frontend/visualisation) |
| 6 | TD-09, TD-14 | Exploitation, coût, montée en charge |
| 7 | TD-10, TD-12, TD-13, TD-15, TD-16 | Hygiène, documentation, benchmark, structure |
| 8 | TD-07, TD-11 | Décisions produit/architecture, convergence ultérieure |

Ce séquencement est détaillé dans `IMPLEMENTATION_ROADMAP.md`. **Aucune de ces corrections n'est engagée sans validation.**
