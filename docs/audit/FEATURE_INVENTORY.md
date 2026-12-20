# Inventaire des fonctionnalités — OpenDataViz Agent

- **Date :** 2026-12-19 — base `34bc2c6`
- **Légende :**
  - **EXISTANTE ET VALIDÉE** : présente et vérifiée par lecture + test exécuté (ou requête sur données réelles) pendant l'audit.
  - **EXISTANTE MAIS À AMÉLIORER** : présente et globalement fonctionnelle, mais lacunaire par rapport à la cible.
  - **PARTIELLEMENT IMPLÉMENTÉE** : une partie seulement de la fonctionnalité existe.
  - **ABSENTE** : aucune implémentation dans le dépôt.
  - **NON VÉRIFIABLE** : code présent mais non testable sans clé, accès externe ou environnement indisponible.

Aucune ligne « EXISTANTE ET VALIDÉE » ne repose sur la seule documentation ou sur la seule présence d'un fichier : la preuve est indiquée.

---

## 1. Fournisseur LLM et intégration Gemini

| # | Fonctionnalité | Statut | Preuve / fichier | Écart / commentaire |
|---|---|---|---|---|
| 1.1 | Appels LLM réels vers un fournisseur | **NON VÉRIFIABLE** | `api/llm.py` ; aucune clé `GROQ_API_KEY`/`GEMINI_API_KEY` locale | Tests limités à un faux client OpenAI ; jamais appelé en réel dans cet audit |
| 1.2 | Fournisseur Groq (OpenAI-compatible) | **EXISTANTE MAIS À AMÉLIORER** | `api/llm.py` `_PROVIDERS["groq"]`, `GROQ_API_KEY` | Simple client OpenAI ; pas de SDK dédié, pas de suivi de tokens |
| 1.3 | Fournisseur Gemini | **EXISTANTE MAIS À AMÉLIORER** | `api/llm.py` `_PROVIDERS["gemini"]` via `https://generativelanguage.googleapis.com/v1beta/openai/` | **N'utilise pas le SDK officiel `google-genai`** ; modèle par défaut `gemini-3.6-flash` non vérifié ; pas de `GEMINI_MODEL` / `GEMINI_FALLBACK_MODEL` |
| 1.4 | Variables d'environnement demandées (`GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_FALLBACK_MODEL`) | **PARTIELLEMENT IMPLÉMENTÉE** | `.env.example`, `api/llm.py` | Seule `GEMINI_API_KEY` + `LLM_MODEL` générique ; fallback absent |
| 1.5 | Function calling (outils) | **EXISTANTE ET VALIDÉE** | `api/routes/agent.py` boucle `tool_calls` ; `api/agent_tools.py` `TOOL_SCHEMAS`, `_DISPATCH`, `execute_tool` ; 19 tests `test_agent_tools.py` + tests API avec faux client | 18 outils déclarés, dispatch complet |
| 1.6 | Structured outputs | **ABSENTE** | — | Aucun `response_format`/schéma de sortie structurée ; sortie texte libre |
| 1.7 | Streaming LLM | **EXISTANTE ET VALIDÉE** (faux client) | `api/routes/agent.py` `chat_stream` ; `test_agent_stream_emits_delta_and_done_events` | Vrai streaming fournisseur non testé (pas de clé) |
| 1.8 | Gestion des erreurs fournisseur | **EXISTANTE ET VALIDÉE** (testée sur types d'exceptions) | `_friendly_llm_error` : 429, 401, 504, 502, 503 sans clé | Messages français ; pas de champ d'erreur structuré par code fournisseur |
| 1.9 | Retry avec backoff exponentiel LLM | **PARTIELLEMENT IMPLÉMENTÉE** | `OpenAI(..., timeout=30.0, max_retries=1)` | Pas de backoff explicite, pas de respect documenté de `Retry-After` ; retry max 1 |
| 1.10 | Suivi des tokens / coût | **ABSENTE** | Aucun usage de `completion.usage` | Budget et télémétrie absents |
| 1.11 | Timeouts LLM | **EXISTANTE** | `get_llm()` : `timeout=30.0` | Pas de timeout spécifique par phase (streaming) au-delà du client |
| 1.12 | Journalisation des appels LLM | **PARTIELLEMENT IMPLÉMENTÉE** | `logger.exception` dans `routes/agent.py` | Pas de log structuré provider/modèle/tokens/latence |
| 1.13 | Clé jamais exposée au frontend | **EXISTANTE ET VALIDÉE** | `/health` masque provider/modèle sans clé valide (`test_health_reports_llm_configuration_without_network`) ; `.env` gitignoré | Aucun secret trouvé dans le dépôt |
| 1.14 | Interface de fournisseur remplaçable | **PARTIELLEMENT IMPLÉMENTÉE** | Dictionnaire `_PROVIDERS` dans `api/llm.py` | Pas d'interface/classe abstraite `LLMProvider` ; couplage direct à `openai.OpenAI` |

## 2. Agent conversationnel

| # | Fonctionnalité | Statut | Preuve / fichier | Écart / commentaire |
|---|---|---|---|---|
| 2.1 | Compréhension de questions économiques FR/EN | **EXISTANTE MAIS À AMÉLIORER** | Prompt système (`routes/agent.py`) ; copilote déterministe `api/copilot.py` (mots-clés FR) | Compréhension réelle dépend du LLM non testé ; le mode déterministe ne couvre qu'un vocabulaire FR/EN limité |
| 2.2 | Identification des pays | **EXISTANTE ET VALIDÉE** | `_resolve_country` par nom/ISO3 (agent tools) ; `_match_countries` (copilote) ; `test_country_matching_does_not_confuse_niger_and_nigeria` ; `test_copilot_*` | Noms/ISO3 exacts uniquement ; alias (« Côte d'Ivoire », « Ivory Coast », « CIV ») partiellement couverts par les noms officiels ; pas de résolution floue (accents/typos) dans les outils |
| 2.3 | Identification des indicateurs | **PARTIELLEMENT IMPLÉMENTÉE** | `_resolve_indicator` : code exact ou `short_name` exact uniquement ; `copilot.py` : 11 groupes de mots-clés | Pas de synonymes complets (« PIB » → `gdp`, « croissance » → `gdp_growth` seulement dans le copilote) ; l'agent LLM doit deviner le `short_name`/code |
| 2.4 | Identification des périodes | **EXISTANTE ET VALIDÉE** | paramètres `year`, `year_from`, `year_to` des outils ; requêtes SQL paramétrées | Pas de langage temporel (« depuis 2015 », « cinq dernières années ») résolu en code ; laissé au LLM |
| 2.5 | Comparaisons entre pays | **EXISTANTE ET VALIDÉE** | `compare_countries`, `make_chart(kind="line")`, `get_regional_aggregate` ; `test_eval_regional_comparison` ; `test_copilot_compare_answer` | Maximum 6–8 pays selon l'outil |
| 2.6 | Classements | **EXISTANTE ET VALIDÉE** | `get_indicator_ranking` (top 54), `test_make_chart_bar_uses_ranking` | — |
| 2.7 | Questions de suivi | **PARTIELLEMENT IMPLÉMENTÉE** | `history` client transmis au LLM (16 messages max) | Aucune résolution structurée des références (« le », « ce pays », « ajoute le Ghana ») côté code ; dépend entièrement du LLM ; pas de mémoire serveur |
| 2.8 | Détection d'ambiguïtés | **PARTIELLEMENT IMPLÉMENTÉE** | `_resolve_country` prend la première correspondance ; copilote renvoie une aide si aucun pays/indicateur | Pas de demande de clarification structurée quand plusieurs pays/indicateurs matchent (ex. « Congo ») ; comportement dépend du prompt |
| 2.9 | Sélection et combinaison d'outils | **EXISTANTE ET VALIDÉE** (boucle) | Boucle max 6 tours, plusieurs `tool_calls` par tour exécutés séquentiellement ; tests faux client | Pas d'exécution parallèle des outils ; pas de budget de tokens par tour |
| 2.10 | Réponses argumentées avec citations | **EXISTANTE MAIS À AMÉLIORER** | `_build_citations`, `_citation_keys_from_result`, `CITATIONS` ; `test_agent_accepts_user_and_assistant_history_without_network` | Citations agrégées par source (pas par valeur) ; la qualité argumentative dépend du LLM non testé |
| 2.11 | Distinction observation / imputation / projection | **EXISTANTE ET VALIDÉE** (outils) | Champs `nature: "observée"/"imputée"`, `is_imputed` ; projections filtrées `is_reliable = TRUE` ; `test_agent_tool_returns_only_reliable_projections` | La garantie s'arrête aux données retournées : rien côté code n'empêche le LLM de mal formuler (prompt seul) ; `get_country_profile` n'expose pas les projections |
| 2.12 | Ne jamais fabriquer de données | **PARTIELLEMENT IMPLÉMENTÉE** | Outils ancrés sur DuckDB ; prompt « Ne réponds JAMAIS un chiffre de mémoire » | Le LLM peut toujours répondre sans outil ; pas de validation post-génération des chiffres de la réponse contre les résultats d'outils |
| 2.13 | Mémoire conversationnelle bornée et sécurisée | **PARTIELLEMENT IMPLÉMENTÉE** | `ChatRequest.history` max 16 msg × 2 000 car. ; `role` limité à `user|assistant` (`test_agent_rejects_system_history_role_before_calling_llm`) | Client-fournie, non persistée, pas d'expiration, pas de session ; pas de troncature intelligente |
| 2.14 | Copilote déterministe sans LLM (`/v1/copilot/ask`) | **EXISTANTE ET VALIDÉE** | `api/copilot.py` (LangGraph), 6 tests `test_copilot.py` | Couvre profil/intelligence, indicateur, comparaison, projections, aide ; pas de graphiques |
| 2.15 | Mode dégradé sans clé LLM | **EXISTANTE ET VALIDÉE** | `/agent/chat` → 503 (`get_llm`) ; `/v1/copilot/ask` répond ; documenté README/DEPLOY | — |
| 2.16 | SSE (delta, tool, done, error) | **EXISTANTE ET VALIDÉE** (faux client) | `routes/agent.py` `events()` ; test API dédié ; en-têtes `no-cache`, `X-Accel-Buffering: no` | `charts` livrés seulement dans `done` ; pas d'événement `chart` dédié ; pas de heartbeat ; erreur en HTTP 200 avec événement `error` |

## 3. Couche sémantique

| # | Fonctionnalité | Statut | Preuve / fichier | Écart / commentaire |
|---|---|---|---|---|
| 3.1 | Catalogue tables/colonnes/types dérivé du schéma réel | **ABSENTE** | — | Le schéma existe dans `pipeline/load.py` et DuckDB, mais aucun module ne l'expose comme couche sémantique |
| 3.2 | Catalogue indicateurs (unités, sources, pôles, années disponibles) | **PARTIELLEMENT IMPLÉMENTÉE** | `list_indicators`, `dim_indicator`, `api/knowledge.py` | `list_indicators` liste tout `dim_indicator` sans années disponibles ni statut ; pas de service de métadonnées sémantiques |
| 3.3 | Synonymes indicateurs (PIB/GDP, croissance/GDP growth…) | **PARTIELLEMENT IMPLÉMENTÉE** | `copilot.py` `INDICATOR_KEYWORDS` (11 groupes) | Non partagé avec les outils agent ni avec une couche sémantique ; non vérifié contre le catalogue réel de façon générique |
| 3.4 | Synonymes pays (Côte d'Ivoire / Ivory Coast / CIV) | **PARTIELLEMENT IMPLÉMENTÉE** | `dim_country` contient `country_name` (anglais) et `iso3_code`/`iso2_code` | Pas de table d'alias multilingues ; `_resolve_country` cherche `LOWER(country_name)`/`iso3`/`iso2` (`api/agent_tools.py` lignes 39–51) ; « Côte d'Ivoire » avec accent non présent si `country_name` = « Cote d'Ivoire » |
| 3.5 | Sélection du contexte de schéma pertinent avant SQL | **ABSENTE** | — | Le prompt système envoie les 18 outils ; `run_sql` ne reçoit pas de sous-schéma ciblé |
| 3.6 | Règles d'agrégation, unités, statuts d'imputation documentés dans une couche | **PARTIELLEMENT IMPLÉMENTÉE** | `_indicator_unit`, `indicator_source` ; `README.md` | Documentation dispersée, pas de registre sémantique unique |

## 4. Text-to-SQL

| # | Fonctionnalité | Statut | Preuve / fichier | Écart / commentaire |
|---|---|---|---|---|
| 4.1 | Outil `run_sql` appelable par l'agent | **EXISTANTE ET VALIDÉE** | `api/agent_tools.py` `run_sql_tool`, `TOOL_SCHEMAS` ; `test_agent_tools.py` | — |
| 4.2 | Validation syntaxique par AST (SQLGlot) | **ABSENTE** | `api/sql_guard.py` = regex + tokens | SQLGlot non installé ; pas de vrai parseur |
| 4.3 | Liste blanche stricte (tables, fonctions, expressions) | **PARTIELLEMENT IMPLÉMENTÉE** | `ALLOWED_TABLES` (5 tables) + `FORBIDDEN_TOKENS` (liste noire) | **Contournement vérifié** : `SELECT * FROM '<fichier>'` autorisé (scan de remplacement DuckDB) → lecture de fichiers locaux ; voir `SECURITY_AUDIT.md` S-01 |
| 4.4 | Blocage des écritures / DDL / COPY / ATTACH / PRAGMA / LOAD / SET / CALL | **EXISTANTE ET VALIDÉE** (défense en profondeur) | Tokens interdits + `duckdb.connect(..., read_only=True)` | Testé par sondes : `pragma`, `drop`, `glob`, `read_csv` bloqués ; la connexion read-only empêche toute écriture même en cas de bypass du filtre |
| 4.5 | Requêtes multiples interdites | **EXISTANTE** | Refus de `;` interne ; faux positif sur `';'` littéral | Regex simple |
| 4.6 | Timeout d'exécution SQL | **ABSENTE** | Aucun réglage de timeout/timeout de requête | Une requête coûteuse peut bloquer un worker |
| 4.7 | Limite de lignes / ressources | **PARTIELLEMENT IMPLÉMENTÉE** | Cap 200 lignes par enrobage `LIMIT` ; `max_rows` borné ; pas de limite mémoire/CPU | Pas de `memory_limit`/`threads` par requête |
| 4.8 | Correction SQL contrôlée (max 2 tentatives) | **ABSENTE** | Erreur retournée au LLM qui peut réessayer librement dans la boucle (max 6 tours) | Pas de compteur dédié aux échecs SQL, pas de réécriture encadrée |
| 4.9 | Ne jamais exposer une erreur SQL brute au modèle | **ABSENTE** | `_short_error(error)` renvoie `str(error)` tronqué à 300 caractères | Peut révéler noms de tables/colonnes/chemins |
| 4.10 | Validation des résultats métier | **ABSENTE** | Aucun contrôle après exécution | Requête exécutable ≠ résultat correct (unités, doublons, colonnes nulles) |
| 4.11 | Connexion en lecture seule | **EXISTANTE ET VALIDÉE** | `api/db.py`, `read_only=True` | — |
| 4.12 | Compatibilité DuckDB | **EXISTANTE** | dialecte DuckDB utilisé (fenêtrages `QUALIFY`, `ROW_NUMBER`, `FILTER`, etc.) | SQLGlot devra être configuré en dialecte `duckdb` |

## 5. Analytics Engine

| # | Fonctionnalité | Statut | Preuve / fichier | Écart / commentaire |
|---|---|---|---|---|
| 5.1 | Analyse temporelle / séries | **EXISTANTE ET VALIDÉE** | `get_indicator_timeseries` (max 6 pays), `get_projections`, `test_growth_*`, `test_make_chart_line_*` | Retourne séries brutes ; pas d'agrégats temporels (moyennes mobiles, CAGR déjà via growth) |
| 5.2 | Comparaison entre pays | **EXISTANTE ET VALIDÉE** | `compare_countries`, `get_country_profile` | — |
| 5.3 | Classements | **EXISTANTE ET VALIDÉE** | `get_indicator_ranking` | — |
| 5.4 | Taux de croissance / CAGR | **EXISTANTE ET VALIDÉE** | `get_indicator_growth` ; `test_growth_returns_cagr_and_total_change` | Calcul Python déterministe |
| 5.5 | Variations absolues / relatives | **EXISTANTE ET VALIDÉE** | `get_indicator_growth`, `get_top_movers` (absolu/relatif) ; `test_top_movers_*` | — |
| 5.6 | Moyennes, médianes | **EXISTANTE ET VALIDÉE** | `get_regional_aggregate` (mean/median/sum/min/max) ; `test_regional_aggregate_*` | Au niveau régional ; pas d'agrégat multi-pays arbitraire paramétrable |
| 5.7 | Corrélations | **EXISTANTE ET VALIDÉE** | `get_correlation` (Pearson, p-value ? non) ; `test_correlation_returns_r_and_points` | Pearson seulement, pas de Spearman/Kendall, pas de test de significativité ; pas de garde causalité au-delà du rapport |
| 5.8 | Valeurs atypiques (outliers) | **EXISTANTE ET VALIDÉE** | `get_outliers` (z-score) ; `test_outliers_flags_extreme_country` | Seuil z-score simple |
| 5.9 | Agrégations régionales | **EXISTANTE ET VALIDÉE** | `get_regional_aggregate` | — |
| 5.10 | Comparaisons sectorielles | **PARTIELLEMENT IMPLÉMENTÉE** | Via pôles/indicateurs (`list_indicators(pole)`, comparaison d'indicateurs) | Pas d'outil dédié |
| 5.11 | Analyse des tendances | **PARTIELLEMENT IMPLÉMENTÉE** | `get_top_movers`, `get_indicator_growth`, profils pays (`trends`) | Pas de régression de tendance, pas de saisonnalité, pas de détection de rupture |
| 5.12 | Utilisation de NumPy/SciPy/Pandas si justifié | **ABSENTE** | Aucun import de numpy/scipy dans `api/` ; pandas uniquement dans ingest/validation | Les calculs sont en SQL/Python stdlib |
| 5.13 | Signalement des séries incomplètes | **PARTIELLEMENT IMPLÉMENTÉE** | `get_coverage`, `nature` par point, `get_data_quality` | Pas d'avertissement systématique dans chaque réponse analytique |
| 5.14 | Respect des unités / pas d'addition d'indicateurs incompatibles | **PARTIELLEMENT IMPLÉMENTÉE** | Unités exposées par les outils ; `get_regional_aggregate` somme une même unité | Pas de contrôle automatique côté moteur ; dépend du LLM |
| 5.15 | Prévisions distinctes des observations | **EXISTANTE ET VALIDÉE** | Table `projections` séparée, `is_reliable`, outil `get_projections` | — |
| 5.16 | Intelligence pays (digital twin) | **EXISTANTE ET VALIDÉE** | `api/intelligence.py` ; `test_intelligence.py`, `/v1/countries/{iso3}/intelligence` | Scores percentiles coverage-aware documentés |

## 6. Visualisation

| # | Fonctionnalité | Statut | Preuve / fichier | Écart / commentaire |
|---|---|---|---|---|
| 6.1 | Spécification JSON de graphique générée par le LLM via outil | **EXISTANTE ET VALIDÉE** | `make_chart` (`line`, `bar`, `scatter`) ; 5 tests | — |
| 6.2 | Choix du graphique adapté à la donnée | **PARTIELLEMENT IMPLÉMENTÉE** | Le LLM choisit `kind` ; validation limitée à 3 types | Pas de recommandation automatique ni de règle anti-trompeur |
| 6.3 | Validation de la spécification avant rendu | **PARTIELLEMENT IMPLÉMENTÉE** | Vérifications dans `make_chart` (kind, indicateurs, données non vides) | Pas de schéma JSON formel, pas de validation côté rendu (le rendu n'existe pas ici) |
| 6.4 | Types line/area/bar/horizontal/stacked/scatter/bubble/heatmap/treemap/choropleth/radar/KPI/table | **PARTIELLEMENT IMPLÉMENTÉE** | Seuls `line`, `bar`, `scatter` | Les 11 autres types sont **ABSENTS** |
| 6.5 | Rendu ECharts | **ABSENTE** | Aucun code frontend dans le dépôt | — |
| 6.6 | Cartographie MapLibre / choroplèthe | **ABSENTE** | — | — |
| 6.7 | Titre, sous-titre, unités, source, période, légende, tooltips, formatage | **PARTIELLEMENT IMPLÉMENTÉE** | Champs `title`, `subtitle`, `unit`, `source` dans la spec ; pas de période explicite ni formatage | Rendu et tooltips à faire côté frontend |
| 6.8 | Zoom, filtres, sélection de séries, plein écran | **ABSENTE** | — | — |
| 6.9 | Export PNG/SVG/CSV | **ABSENTE** | — | CSV de données existe via `/export/*` côté API, pas depuis le graphique |
| 6.10 | Modification conversationnelle du graphique (« ajoute le Ghana », « en histogramme », « en milliards ») | **ABSENTE** | — | Dépend de la mémoire et du moteur de rendu |
| 6.11 | États loading / empty / error / success / partial / rate limited | **ABSENTE** | — | UI inexistante |
| 6.12 | Mode clair/sombre, responsive, accessibilité | **ABSENTE** | — | UI inexistante |

## 7. Frontend et design system

| # | Fonctionnalité | Statut | Preuve / fichier | Écart / commentaire |
|---|---|---|---|---|
| 7.1 | Frontend existant dans le dépôt agent | **ABSENTE** | Aucun fichier `.tsx/.ts/.astro/.vue/.css` applicatif ; seuls tests Python et docs | Le dashboard historique est dans `grimael/opendataviz-pipeline` |
| 7.2 | Sidebar de navigation | **ABSENTE** | — | — |
| 7.3 | Espace conversationnel | **ABSENTE** | — | — |
| 7.4 | Zone de visualisation | **ABSENTE** | — | — |
| 7.5 | Panneau analytique | **ABSENTE** | — | — |
| 7.6 | Historique | **ABSENTE** | — | — |
| 7.7 | Gestion des graphiques | **ABSENTE** | — | — |
| 7.8 | Gestion des sources | **ABSENTE** | — | — |
| 7.9 | Paramètres | **ABSENTE** | — | — |
| 7.10 | Design system premium (dark/light, typo, bento, micro-interactions, WCAG 2.2 AA, `prefers-reduced-motion`) | **ABSENTE** | — | — |
| 7.11 | React + TypeScript + Vite, Tailwind, shadcn/ui, ECharts, MapLibre | **ABSENTE** | — | Choix à valider en Phase 7 |

## 8. API, sécurité, performance, observabilité

| # | Fonctionnalité | Statut | Preuve / fichier | Écart / commentaire |
|---|---|---|---|---|
| 8.1 | Routes REST de lecture | **EXISTANTE ET VALIDÉE** | `/`, `/health`, `/indicators`, `/indicators/{?}`, `/countries`, `/data/{code}`, `/projections/{code}`, `/export/{code}`, `/export/bundle`, `/v1/meta`, `/v1/countries/{iso3}/intelligence`, `/v1/copilot/ask`, `/agent/chat`, `/agent/chat/stream` ; 29 tests `test_api.py` | `/indicators/{code}` est documenté README mais non implémenté (seul `/indicators` existe) |
| 8.2 | CORS explicite | **EXISTANTE ET VALIDÉE** | `api/security.py` `allowed_origins` ; `test_wildcard_cors_is_refused_by_default` ; origines live + localhost | Contient une origine morte `opendataviz-dashboard.onrender.com` (héritage) |
| 8.3 | En-têtes de sécurité / CSP / HSTS | **EXISTANTE** | `api/main.py` `_security_headers` | Non re-testé ici sur le déployé |
| 8.4 | Rate limiting global + par route | **EXISTANTE ET VALIDÉE** | `api/limiter.py` `GlobalRateLimitMiddleware` ; quotas 6/min·40/h agent, 20/min exports, 6/min bundle ; `test_rate_limit_headers_are_exposed` | Compteurs `memory://` par processus si multi-workers ; pas de Redis configuré |
| 8.5 | Clés API optionnelles / mode obligatoire | **EXISTANTE ET VALIDÉE** | `require_api_key`, `configured_api_keys`, `hmac.compare_digest` ; 13 tests `test_security.py` | Pas de scopes ni d'audit log par clé |
| 8.6 | Garde d'origine sur `/agent/chat` | **EXISTANTE ET VALIDÉE** | `require_site_origin` ; tests `test_site_origin_guard*` | Barrière anti-abus, pas une authentification (documenté) |
| 8.7 | Limite de taille de corps | **EXISTANTE** | `MAX_BODY_BYTES` 65 536 ; contrôle `Content-Length` | Ne couvre pas un corps sans `Content-Length` (chunked) ; non testé dans cet audit |
| 8.8 | Neutralisation d'injection de formules CSV | **EXISTANTE ET VALIDÉE** | `api/routes/export.py` `_csv_safe` ; `test_csv_formula_injection_is_neutralised` | — |
| 8.9 | Journalisation des requêtes / request ID | **PARTIELLEMENT IMPLÉMENTÉE** | `X-Request-ID` généré et renvoyé ; logs Python standards | Pas de log d'accès structuré, pas de corrélation logs/request ID |
| 8.10 | Métriques / tracing / observabilité | **ABSENTE** | — | Pas de Prometheus/OpenTelemetry/Langfuse |
| 8.11 | Cache de métadonnées / requêtes | **PARTIELLEMENT IMPLÉMENTÉE** | `lru_cache` sur `get_llm`, `allowed_origins`, `configured_api_keys` ; `indicator_source`? (à vérifier) | Aucun cache de résultats de requêtes ou de métadonnées sémantiques ; pas d'invalidation par version de données |
| 8.12 | Cache tenant compte de la version des données | **ABSENTE** | — | Pas de version d'entrepôt |
| 8.13 | Streaming SSE | **EXISTANTE ET VALIDÉE** (faux client) | voir 2.16 | — |
| 8.14 | Pagination / lazy loading | **PARTIELLEMENT IMPLÉMENTÉE** | Exports et series bornés ; `top_n` borné à 54 | Pas de pagination réelle sur les listes (petites tailles) |
| 8.15 | Contrôle CSP du dashboard | **NON VÉRIFIABLE** dans ce dépôt | `SECURITY.md` décrit le dashboard séparé | Hors dépôt agent |

## 9. Pipeline de données, publication et exploitation

| # | Fonctionnalité | Statut | Preuve / fichier | Écart / commentaire |
|---|---|---|---|---|
| 9.1 | Extraction World Bank 96 indicateurs WDI, 54 pays | **EXISTANTE ET VALIDÉE** sur données locales ; appel réseau dépend de la disponibilité World Bank | `pipeline/extract.py` ; `test_extract.py`, `test_config.py` | Dernier run quotidien en échec à cause des 502 de l'API World Bank (hors code) |
| 9.2 | 9 sources secondaires (28 indicateurs) | **EXISTANTE ET VALIDÉE** | `pipeline/multi_source.py`, `ingest/sources/*`, `PUBLISHED_SECONDARY_INDICATORS` ; 28 indicateurs présents dans DuckDB | Certaines séries très courtes (Comtrade 132 faits/indicateur) |
| 9.3 | Validation / raw store dlt (vintages + sha256 + manifest) | **EXISTANTE ET VALIDÉE** par tests d'ingestion | `ingest/raw_store.py`, `ingest/validation.py`, `tests/test_ingest_raw_store.py`, `test_ingest_pipeline.py` | Non utilisé par le workflow quotidien actuel (voir `ARCHITECTURE_AUDIT.md` A-02) |
| 9.4 | Imputation KNN par pôle + replis | **EXISTANTE ET VALIDÉE** | `pipeline/imputation.py` ; 8 tests `test_imputation.py` ; 36 720 imputés (21,74 %) | Fort taux d'imputation sur certaines sources secondaires ; les prévisions IMF sont marquées `is_imputed=True` (méthode `imf`, 317 lignes) |
| 9.5 | Projections (4 modèles, backtest, fiabilité, plausibilité) | **EXISTANTE ET VALIDÉE** | `pipeline/projection.py` ; 13 tests `test_projection.py` + 11 `test_plausibility.py` ; 23 485 lignes, 11 960 fiables (100 indicateurs, 54 pays) | — |
| 9.6 | Qualité (complétude/validité/fraîcheur) | **EXISTANTE ET VALIDÉE** | `pipeline/quality.py` ; 4 tests `test_quality.py` ; score 87,0 (77,9 / 100 / 82,4) | Seuils de validité couvrent les 96 indicateurs WDI ; les 28 secondaires ne sont pas dans `DQ_THRESHOLDS` |
| 9.7 | Export 6 JSON publiés | **EXISTANTE ET VALIDÉE** | `data/export/*.json` ; `test_export.py` ; `_ensure_catalog_complete` | Écriture séquentielle non atomique ; `export_quality_report` sans `encoding` explicite |
| 9.8 | Garde anti-publication d'un jeu incomplet | **EXISTANTE ET VALIDÉE** | `_ensure_catalog_complete` ; `test_export_guard_refuses_missing_expected_indicators` | — |
| 9.9 | Publication vers le dépôt dashboard | **EXISTANTE** (workflow) mais **NON VÉRIFIABLE** sans exécution réelle | `.github/workflows/etl.yml` ; nécessite `DASHBOARD_REPO_TOKEN` | Non exécuté dans cet audit ; le workflow prévoit un warning si secret absent |
| 9.10 | Redéploiement API via Render hook | **NON VÉRIFIABLE** | `etl.yml` étape finale conditionnée à `RENDER_DEPLOY_HOOK_URL` | Secret absent d'après l'audit précédent ; API Render non déployée (404) |
| 9.11 | Snapshots versionnés (version, date, checksum, statut, métadonnées qualité) | **ABSENTE** | — | L'image Docker embarque le warehouse ; pas de manifeste de snapshot |
| 9.12 | Chargement atomique d'instantané / rollback | **ABSENTE** | — | Pas de mécanisme |
| 9.13 | Workflow quotidien GitHub Actions | **EXISTANTE** | `.github/workflows/etl.yml` ; run récent en échec uniquement à cause des 502 World Bank | Voir `IMPLEMENTATION_ROADMAP.md` pour la reprise |
| 9.14 | dbt + Dagster | **EXISTANTE MAIS DÉCONNECTÉE** | `transform/`, `orchestration/`, job CI `orchestration` (skippé localement car dagster absent) | Ne participe pas au flux quotidien |

## 10. Tests, CI/CD, déploiement

| # | Fonctionnalité | Statut | Preuve / fichier | Écart / commentaire |
|---|---|---|---|---|
| 10.1 | Suite pytest | **EXISTANTE ET VALIDÉE** | `py -m pytest -q` exécuté le 2026-12-19 : **228 passed, 1 skipped** (25,88 s) | 1 skip = `tests/test_orchestration.py` (dagster non installé localement) |
| 10.2 | Lint ruff | **EXISTANTE ET VALIDÉE** | `py -m ruff check .` : « All checks passed! » | — |
| 10.3 | Tests pipeline de non-régression | **EXISTANTE** | 20+ fichiers de tests pipeline/ingestion (load, imputation, projection, plausibilité, export, quality, extract, config, multi_source, sources) | Pas de test end-to-end réseau (normal) ; pas de test de non-régression du contrat JSON versionné |
| 10.4 | Tests API/sécurité/SQL/copilote/outils | **EXISTANTE** | `test_api.py` (29), `test_security.py` (13), `test_sql_guard.py` (7), `test_copilot.py` (6), `test_agent_tools.py` (19), `test_knowledge.py` (5), `test_intelligence.py` (2) | `test_sql_guard.py` ne teste pas le scan de remplacement (faille S-01) |
| 10.5 | Tests Gemini provider / tool calling réel / streaming réel | **ABSENTE** (réel) / partielle (faux client) | aucun test n'instancie `google-genai` ni un vrai fournisseur | À écrire en Phase 2 avec mocks HTTP/VCR |
| 10.6 | Benchmark Text-to-SQL ≥ 100 questions | **ABSENTE** | 5 tests d'évaluation dans `test_agent_tools.py` (`test_eval_*`) | Aucune mesure exactitude SQL/résultats, latence, tokens |
| 10.7 | Tests visualisation (specs, rendu, exports) | **ABSENTE** (hors 5 tests make_chart) | — | À écrire en Phase 6 |
| 10.8 | Tests mémoire conversationnelle | **PARTIELLEMENT IMPLÉMENTÉE** | tests validation `ChatRequest.history` (rôle système rejeté, max longueur) | Pas de test de persistance/expiration (fonction absente) |
| 10.9 | CI backend (ruff+pytest) | **EXISTANTE** | `.github/workflows/ci.yml` job `backend` | Vert sur le dernier push d'après le suivi précédent |
| 10.10 | CI sécurité (`pip-audit`) | **EXISTANTE** (workflow) ; **NON EXÉCUTÉE** localement | `ci.yml` job `security` avec 4 avis orjson ignorés | Pas de `pip-audit` lancé dans cet audit |
| 10.11 | CI dbt / orchestration | **EXISTANTE** | jobs `transform`, `orchestration` | — |
| 10.12 | Dependabot | **EXISTANTE** | `.github/dependabot.yml` (pip + actions, hebdo) | Pas de lockfile |
| 10.13 | Docker API non-root + healthcheck | **EXISTANTE** | `api/Dockerfile` (user `app`, healthcheck, `--proxy-headers`, `--limit-concurrency 200`) | Build exécute `pipeline.main all` (dépend du réseau World Bank au build) |
| 10.14 | Documentation de déploiement | **EXISTANTE MAIS À AMÉLIORER** | `DEPLOY.md`, `.env.example` | Décrit un déploiement Render; pas d'état vérifié de l'API en ligne ; variables Gemini manquantes |
| 10.15 | `.env.example` à jour | **PARTIELLEMENT IMPLÉMENTÉE** | `.env.example` | Couvre clés, CORS, quotas, data ; manque variables Gemini dédiées et éventuels réglages de snapshot/observabilité |

---

## Synthèse quantitative

- **Existant et validé :** pipeline data local (extraction sur données existantes, imputation, projections, qualité, export, garde de complétude), API REST et sécurité de base, copilote déterministe, 18 outils, boucle d'outils LLM (avec faux client), SSE, tests/lint.
- **Existant mais à améliorer :** fournisseur LLM, résolution pays/indicateurs, citations, agent conversationnel, analytics, sécurité SQL.
- **Partiellement implémenté :** Gemini officiel, mémoire, structured outputs, retries LLM, couche sémantique, Text-to-SQL, visualisation (specs seulement), observabilité/cache.
- **Absent :** frontend et design system, moteur ECharts, mémoire serveur, snapshots versionnés, SQLGlot/AST, timeout SQL, benchmark 100 questions, métriques/tracing.
- **Non vérifiable sans environnement :** appels LLM réels, Render/API déployée, publication dashboard réelle.
