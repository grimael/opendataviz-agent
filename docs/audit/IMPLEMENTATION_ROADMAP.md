# Feuille de route d'implémentation — OpenDataViz Agent

- **Date :** 2026-12-19 — base `34bc2c6`
- **Statut global :** **PROPOSITION — en attente de validation.** Aucune phase > 0 n'est engagée.
- **Documents liés :** `ARCHITECTURE_AUDIT.md`, `FEATURE_INVENTORY.md`, `SECURITY_AUDIT.md`, `DATA_CONTRACT.md`, `TECHNICAL_DEBT.md`, `OPEN_SOURCE_EVALUATION.md`.
- **Objectif produit :** faire d'OpenDataViz Agent une **application indépendante** d'intelligence économique africaine (frontend propre, backend propre, déploiement propre), qui réutilise le pipeline d'ingestion et le warehouse DuckDB **sans les casser** et **sans être intégrée au dashboard** existant.

---

## 0. Règles d'exécution (non négociables)

1. **Validation humaine avant chaque phase :** chaque phase démarre après accord explicite sur son périmètre ; aucun changement structurel n'est lancé sur la seule base de ce document.
2. **Pipeline intouchable par défaut :** `ingest/`, `pipeline/`, `transform/`, `orchestration/`, les connecteurs, dbt, l'imputation, les projections, la qualité, les exports JSON, le contrat DuckDB et les workflows ne sont pas modifiés. Toute modification nécessaire est documentée, justifiée, accompagnée d'une alternative non intrusive, et validée (seule la Phase 8 en a a priori besoin).
3. **Non-régression permanente :** baseline `pytest -q` → 228 passed, 1 skipped ; `ruff check .` → OK. Chaque phase ajoute ses tests et maintient la CI verte (jobs `backend`, `security`, `transform`, `orchestration`).
4. **Sécurité par défaut :** pas de clé exposée ; pas de SQL hors liste blanche ; pas de JS généré par LLM ; sorties d'outils traitées comme non fiables ; erreurs génériques côté client.
5. **Pas de push/déploiement sans autorisation ;** pas de vidéo committée ; pack LinkedIn non touché.
6. **Fini = démontré :** une phase n'est close que si ses critères d'acceptation sont vérifiés par tests/rapport et que le porteur valide le résultat.

---

## 1. Vue d'ensemble

| Phase | Titre | Taille indicative | Dépend de | Touche le pipeline ? |
|---|---|---|---|---|
| 0 | Audit, inventaire, cadrage, tests de référence | — | — | Non (**terminée**, en attente validation) |
| 1 | Couche sémantique dérivée du schéma réel (bilingue FR/EN) | M | 0 | Non (lecture seule du duplicate) |
| 2 | Fournisseur LLM Gemini officiel (`google-genai`) + résilience + tokens | M | 0 | Non |
| 3 | Text-to-SQL robuste : SQLGlot AST, liste blanche, timeouts, erreurs | L | 1, 2 | Non |
| 4 | Analytics Engine déterministe | M | 1 | Non |
| 5 | Agent bilingue FR/EN, outils combinés, mémoire bornée, streaming | L | 1, 2, 3, 4 | Non |
| 6 | Visualization Engine : specs JSON validées, types étendus, exports | M | 1, 5 (schémas) | Non |
| 7 | Frontend indépendant React + TS + Vite + design system premium | L | 5, 6 | Non |
| 8 | Snapshots versionnés, publication atomique, rollback | M | 1, 5 | **Oui pour publication** (export + workflow) → validation dédiée |
| 9 | Sécurité, performance/cache, observabilité, exploitation | M | 3, 5, 7 | Non (hors Redis/infra) |
| 10 | Benchmark Text-to-SQL ≥ 100 questions, évals LLM, recette, release | M | 1–9 | Non |

**Chemin critique :** 1 → 3 → 5 → 6 → 7 → 10. Les phases 2, 4, 8, 9 peuvent avancer en parallèle si les dépendances sont satisfaites. Les tailles (S/M/L) sont indicatives et seront converties en charge après validation du périmètre.

---

## 2. Décisions à trancher avant de démarrer

| # | Question | Proposition par défaut |
|---|---|---|
| Q1 | Emplacement du frontend de l'agent | Nouveau dossier `frontend/` dans `opendataviz-agent` (application indépendante), consommant l'API de l'agent ; **ne pas** intégrer au dashboard `opendataviz-pipeline` |
| Q2 | Modifications du pipeline pour la publication atomique et les snapshots (Phase 8) | Accepter le principe d'une écriture atomique + manifeste de snapshot (additif, schéma DuckDB inchangé) ; sinon, snapshots gérés uniquement côté API sans toucher au pipeline |
| Q3 | Identifiants de modèle Gemini | Supprimer `gemini-3.6-flash` par défaut ; rendre `GEMINI_MODEL` et `GEMINI_FALLBACK_MODEL` explicites, vérifiés avec une clé réelle hors CI |
| Q4 | Statut de Groq | Conserver comme second fournisseur (`openai` SDK) ou retirer plus tard — sans impact sur la cible Gemini |
| Q5 | Route `GET /indicators/{code}` documentée dans le README mais absente | Soit l'implémenter (petit ajout), soit la retirer de la doc |
| Q6 | Carte MapLibre / choroplèthe dans le périmètre minimal | Marquer « optionnel » (Phase 6/7) ; sources de tuiles ou GeoJSON local à décider |
| Q7 | Cible d'hébergement et multi-instances | Si plusieurs workers/instances : Redis pour rate limit/cache en Phase 9 ; sinon mono-instance documentée |
| Q8 | Observabilité `Langfuse` | Optionnel en Phase 9 après clarification de licence ; démarrer avec logs structurés + compteurs de tokens |

---

## 3. Phases détaillées

### Phase 0 — Audit, inventaire et cadrage (TERMINÉE, en attente de validation)

- **Objectif :** répondre aux 10 points du cahier des charges par des constats vérifiés, sans rien modifier.
- **Livrables (faits) :** 7 documents `docs/audit/*.md` + rapport de tests baseline (228 passed, 1 skipped ; ruff OK) + sondes SQL/HTTP.
- **Critères d'acceptation :** chaque constat cite un fichier/ligne ou une commande ; hypothèses séparées des faits ; roadmap proposée ; aucun fichier de code/pipeline modifié (`git status` = `docs/` non suivi uniquement).
- **Gate :** validation de ce document par le porteur.

### Phase 1 — Couche sémantique (FR/EN) dérivée du schéma réel

- **Objectif :** donner à l'agent, aux outils et au copilote une compréhension fiable et unique du vocabulaire métier, construite depuis le schéma réel (`dim_country`, `dim_indicator`, `dim_date`, `fact_indicators`, `projections`).
- **Périmètre / modules :** nouveau module `semantic/` (ou `api/semantic/`) :
  - catalogue dérivé du warehouse : 124 indicateurs (code, `short_name`, libellé, pôle, unité, source, années disponibles, taux d'imputation), 54 pays (ISO3/ISO2, noms, alias FR/EN, région, coordonnées), notions de période ;
  - table d'alias indicateurs FR/EN vérifiée contre le catalogue (ex. PIB/GDP, croissance, inflation, chômage, dette, CO₂, électricité, Internet, eau, alphabétisation…) ;
  - résolution de pays tolérante (accents, casse, ISO2/ISO3, alias « Côte d'Ivoire / Ivory Coast / CIV », « Congo ») avec **retour des candidats en cas d'ambiguïté** au lieu du premier match ;
  - fonctions `resolve_indicator`, `resolve_country`, `resolve_poles`, `indicator_metadata` partagées.
- **Hors périmètre :** pas de base vectorielle, pas de modification des 18 schémas d'outils exposés au LLM (les noms/paramètres restent compatibles ; les outils utilisent la nouvelle résolution en interne), pas de changement du schéma DuckDB.
- **Risques :** faux positifs d'alias ; ambiguïtés (Congo, Guinée, Niger/Nigeria) ; sur-ingénierie. Mitigation : alias testés sur le catalogue réel uniquement (pas de synonymes inventés), liste d'ambigus explicite.
- **Tests / validation :** tests unitaires de résolution (≥ 2 langues), test d'ambiguïté, test `Niger`/`Nigeria`, test que chaque `short_name`/alias pointe vers un indicateur existant, test que les 18 outils rendent les mêmes résultats sur des requêtes existantes (non-régression). `pytest`, `ruff`.
- **Critères d'acceptation :** couverture documentée (liste exacte des alias vérifiés) ; 100 % des 124 indicateurs et 54 pays résolus par code/`short_name`/nom ; aucune régression des tests existants ; aucun appel LLM.

### Phase 2 — Fournisseur LLM Gemini officiel et résilience

- **Objectif :** remplacer l'accès Gemini via `openai.OpenAI` par le SDK officiel `google-genai`, avec configuration explicite, résilience et suivi d'usage.
- **Périmètre / modules :** refonte de `api/llm.py` autour d'une interface `LLMProvider` :
  - `GeminiProvider` (`google-genai`) lisant `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_FALLBACK_MODEL` ;
  - `GroqProvider` conservé sur le SDK `openai` (selon Q4) ;
  - retries/backoff sur 429/5xx, respect de `Retry-After`, timeouts par appel (normal et streaming), bascule sur le modèle de secours en cas d'échec du primaire ;
  - streaming et function calling via le SDK ;
  - comptage des tokens/usage par requête, journalisation structurée (provider, modèle, latence, tokens) sans jamais journaliser les clés ;
  - contrats d'erreur normalisés (`code`, `message`, `request_id`) ; `/health` continue de masquer les détails aux appelants anonymes.
- **Hors périmètre :** pas de changement des tools ni du prompt dans cette phase ; pas de changement de fournisseur par défaut imposé (Groq reste sélectionnable).
- **Risques :** identifiants de modèle indisponibles (Q3) ; compatibilité `google-genai` avec Python local 3.14 (vérifier ≥ 3.11) ; comportement de `Retry-After` ; coût des tests réels. Mitigation : tests mockés exhaustifs + un test d'intégration réel **hors CI** avec clé, documenté.
- **Tests / validation :** tests unitaires faux client/SDK (succès, 429 puis succès, 5xx, timeout, fallback modèle, streaming, usage tokens, sélection provider) ; test « aucune clé dans logs/réponses » ; `pytest`, `ruff` ; démonstration réelle avec clé fournie par le porteur (non engagée en Phase 0).
- **Critères d'acceptation :** `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_FALLBACK_MODEL` lues et documentées (`.env.example`, `DEPLOY.md`) ; plus aucun appel Gemini via `openai.OpenAI` ; fallback et retries testés ; usage tokens émis dans les logs ; suite existante verte.

### Phase 3 — Text-to-SQL robuste

- **Objectif :** supprimer la faille S-01 et durcir l'exécution SQL de l'agent (génération, validation, exécution, correction bornée, restitution).
- **Périmètre / modules :** refonte de `api/sql_guard.py` (et wrapper `run_sql_tool` dans `api/agent_tools.py`) :
  - parsing **SQLGlot** (dialecte `duckdb`) : une seule instruction `SELECT`/`WITH`, **liste blanche** d'expressions (colonnes, alias, jointures, filtres, agrégats, `CASE`, `CAST`, arithmétique/comparaisons, `ORDER/GROUP/LIMIT`) et **liste blanche de fonctions** ;
  - refus de tout littéral ou expression non identifiant en position de table (`FROM 'x'`, `JOIN 'x'`), des fonctions de table, des schémas/catalogues inconnus ; seules les 5 tables autorisées (+ CTE) ;
  - défense en profondeur : restriction de l'accès externe DuckDB (ex. `enable_external_access=false`) compatible avec l'ouverture `read_only=True`, en complément du read-only ;
  - limites d'exécution : timeout, plafond de lignes (≤ 200), garde mémoire/CPU, annulation ;
  - max **2 tentatives de correction** par question (compteur dédié) ; erreurs **jamais brutes** côté LLM (message générique + code), détail uniquement en logs serveur ;
  - validation métier des résultats (colonnes attendues, unités, avertissement séries incomplètes / imputées, refus d'agrégats incohérents) et sélection du contexte de schéma pertinent (via la couche sémantique) dans le prompt SQL.
- **Hors périmètre :** pas de changement du schéma ; pas de SQL d'écriture ; pas de cache durable (Phase 9).
- **Risques :** régressions sur requêtes légitimes (`WITH RECURSIVE`, quoting, sous-requêtes) ; contournements AST ; impact performance du parsing (négligeable). Mitigation : corpus de requêtes de non-régression, revue des règles AST, tests adversariaux.
- **Tests / validation :** tests SQLGlot (S-01, S-02, requêtes interdites/autorisées) ; test `FROM '<tmp>.csv'` → refus sans lecture ; test timeouts ; test max 2 retries ; test que la réponse d'erreur au LLM ne contient pas le message DuckDB ; non-régression des 18 outils et du benchmark déterministe (préfiguré en Phase 10).
- **Critères d'acceptation :** S-01 fermé et prouvé par test ; 100 % des requêtes de référence autorisées passent ; toute requête hors liste blanche rejetée avec erreur générique ; timeout effectif ; connexion toujours read-only ; `pytest`/`ruff` verts.

### Phase 4 — Analytics Engine déterministe

- **Objectif :** consolider les calculs analytiques dans un moteur déterministe testé, réutilisable par les outils et l'agent, sans dépendre du LLM.
- **Périmètre / modules :** extraction des calculs de `api/agent_tools.py` / `api/intelligence.py` vers un module `analytics/` :
  - séries temporelles (variations, CAGR, moyennes mobiles si utile), comparaisons pays, classements, agrégats régionaux (moyenne/médiane/somme/min/max), corrélation, outliers (z-score), top movers, couverture ;
  - **règles métier transverses** : signalement systématique des séries incomplètes et du taux d'imputation, unités obligatoires dans les résultats, distinction stricte `observée` / `imputée` / `projetée`, refus d'addition d'indicateurs d'unités incompatibles, avertissement « corrélation ≠ causalité », projection limitée aux lignes `is_reliable=true` ;
  - recours à NumPy/SciPy **seulement si justifié** (ex. régression de tendance, Spearman/Kendall, significativité) après validation de l'ajout de dépendances.
- **Hors périmètre :** pas de nouveau modèle ML, pas de modification de l'imputation/projection du pipeline.
- **Risques :** changement de valeurs numériques par rapport aux outils existants → tests de comparaison stricte sur données réelles locales (warehouse) avant/après refactoring.
- **Tests / validation :** tests unitaires par fonction (cas normaux, données manquantes, mono-pays, pays sans données), tests de non-régression comparant les sorties des outils avant/après sur le warehouse local ; `pytest`, `ruff`.
- **Critères d'acceptation :** résultats identiques aux outils actuels sur les scénarios de référence ; métadonnées de statut/unité présentes dans chaque résultat ; aucun appel LLM ; `pytest`/`ruff` verts.

### Phase 5 — Agent conversationnel bilingue FR/EN, outils combinés, mémoire bornée

- **Objectif :** un agent fiable, bilingue, multi-outils, avec mémoire maîtrisée et streaming robuste, testable hors HTTP.
- **Périmètre / modules :**
  - extraction de la boucle agent hors de `api/routes/agent.py` vers un service `agent/` (orchestration, prompt système FR/EN, appel LLM, exécution d'outils, citations) ; LangGraph si utile à l'orchestration ;
  - détection de langue et réponse dans la langue de la question ; combinaison d'outils (≤ budget de tours/outils), exécution bornée, sorties d'outils délimitées comme **données non fiables** ;
  - quelques outils synthétiques ou compositions (ex. tableau de bord pays, comparaison multi-indicateurs) **seulement si nécessaires** ; les 18 noms/arguments actuels restent compatibles ;
  - gestion des questions de suivi (résolution des références « le », « ce pays », « ajoute le Ghana » via l'état de session/dernier tour), demande de clarification en cas d'ambiguïté (couche sémantique) ;
  - mémoire bornée : soit session serveur avec TTL/taille max, soit persistance client explicitement documentée (Q à trancher à l'entrée de phase) ;
  - structured outputs pour les décisions internes (plan d'outils / spec de graphique) avec schéma validé ;
  - SSE : `delta`, `tool`, `done`, `error`, heartbeat, annulation client, contrat d'erreur normalisé, `chart` dédié ;
  - garde-fous : anti-injection dans les sorties d'outils/documents, validation post-génération des valeurs numériques citées par rapport aux résultats d'outils (ou réponse structurée validée serveur).
- **Hors périmètre :** pas de nouveau frontend ici ; pas de persistance durable obligatoire.
- **Risques :** qualité réelle dépendante du modèle choisi ; dépassement du budget tokens ; régressions des endpoints existants ; latence. Mitigation : tests mockés + tests réels hors CI ; plafonds de tours/tokens ; conservation de `/v1/copilot/ask`.
- **Tests / validation :** tests unitaires du service sans HTTP ; tests d'outils combinés ; tests de langue FR/EN ; tests de mémoire (bornes, TTL, rôle interdit) ; tests d'injection (directe, historique, document) ; tests SSE (delta/tool/done/error/heartbeat/annulation) ; tests de non-régression API ; `pytest`, `ruff`.
- **Critères d'acceptation :** réponses FR et EN testées ; appels d'outils multiples et enchaînés fonctionnels ; aucune fuite d'erreur brute ; mémoire bornée prouvée ; endpoints existants compatibles ; suite verte.

### Phase 6 — Visualization Engine (spécifications validées, prêtes pour le rendu)

- **Objectif :** transformer l'actuel `make_chart` (3 types) en véritable moteur de visualisation : spécifications JSON validées et sûres, types étendus, choix anti-trompeur, prêtes pour ECharts/MapLibre.
- **Périmètre / modules :**
  - schéma JSON versionné de spécification de graphique (Pydantic) : types `line`, `area`, `bar` (verticale/horizontale), `stacked_bar`, `scatter`, `bubble`, `heatmap`, `treemap`, `radar`, `choropleth` (carte), `kpi`, `table` ;
  - validation stricte côté serveur : données non vides, unités cohérentes, périodes, séries alignées, libellés bilingues, source, statut observé/imputé/projeté, pas de JS généré par LLM (le frontend construit l'option ECharts depuis la spec uniquement) ;
  - règles anti-trompeur : axes non tronqués par défaut (ou signalés), formats d'unités (milliards, %, tonnes), palettes accessibles clair/sombre, agrégations documentées ;
  - sérialisation de secours pour l'export : données CSV de la spec (PNG/SVG rendus côté frontend en Phase 7) ;
  - recommandation du type de graphique selon la nature des données (le LLM choisit ou accepte la proposition) ;
  - modification conversationnelle par **mutation validée de la spec** (« ajoute le Ghana », « en histogramme », « en milliards »).
- **Hors périmètre :** pas encore de composant frontend ni d'export image (Phase 7) ; pas de régénération des JSON du dashboard.
- **Risques :** schéma trop rigide ou trop large ; compatibilité avec l'outil `make_chart` actuel. Mitigation : conserver `line`/`bar`/`scatter` compatibles et tester les 5 tests `test_make_chart_*` existants.
- **Tests / validation :** tests de validation de schéma (cas valides/invalides par type), tests de non-régression des 3 types existants, tests des transformations conversationnelles de spec, tests anti-JS (aucun contenu exécutable accepté), tests d'unités/statuts ; `pytest`, `ruff`.
- **Critères d'acceptation :** les 12 types de spécifications validés/listés ; spec invalide rejetée avec message clair ; aucune spec ne contient de JS ; tests existants `make_chart` verts ; spec consommable directement par ECharts en Phase 7.

### Phase 7 — Frontend indépendant React + TypeScript + Vite et design system premium

- **Objectif :** livrer l'application Agent autonome avec interface complète, design system premium accessible, consommant l'API agent (REST + SSE) — **sans intégration au dashboard**.
- **Périmètre / modules :** nouveau `frontend/` (React + TypeScript + Vite ; Tailwind + shadcn/ui ou équivalent à confirmer ; ECharts ; MapLibre optionnel Q6) :
  - navigation : sidebar, conversation, zone de visualisation, panneau analytique ;
  - fonctionnalités : historique de conversations, gestion des graphiques (épingles, export PNG/SVG/CSV, plein écran, zoom/filtres/sélection de séries), gestion des sources/citations, paramètres (langue FR/EN, thème clair/sombre) ;
  - rendu : ECharts depuis les specs validées uniquement, MapLibre/choroplèthe si retenu, KPI cards et tableaux ;
  - états UI complets : chargement, vide, erreur, succès, partiel (séries incomplètes), rate limited ; streaming SSE progressif ;
  - design system : tokens (couleurs, typo, espacements, rayons), light/dark, responsive, micro-interactions, `prefers-reduced-motion`, contraste WCAG 2.2 AA vérifié ;
  - configuration par variables d'environnement de build (URL API, jamais de clé LLM dans le bundle) ;
  - build de production et conteneur/statique (à préciser au moment de la phase, sans toucher au dashboard).
- **Hors périmètre :** pas de refonte du dashboard `opendataviz-pipeline`, pas de partage de code avec lui, pas de clé LLM côté client.
- **Risques :** périmètre UI large ; performance de rendu de séries longues ; accessibilité ; CORS/origines à configurer pour la nouvelle origine ; déploiement à définir. Mitigation : découper en lots (socle + conversation, puis visualisation, puis gestion/historique/paramètres), tests axe automatisés, décisions Q1/Q6/Q7.
- **Tests / validation :** build TypeScript strict ; tests de composants (Vitest/Testing Library) ; tests E2E (Playwright ou équivalent) : question → SSE → réponse + graphique → export ; tests d'accessibilité automatisés (axe) + checklist manuelle clavier/lecteur d'écran/contrastes ; tests de non-exposition de secrets dans le bundle ; Lighthouse indicatif.
- **Critères d'acceptation :** parcours complet utilisable en FR et EN ; tous les états UI couverts ; exports PNG/SVG/CSV fonctionnels ; thème clair/sombre ; conformité WCAG 2.2 AA sur les écrans clés ; aucun secret dans le bundle ; build reproductible ; aucun fichier du dashboard modifié.

### Phase 8 — Snapshots versionnés, publication atomique et rollback

- **Objectif :** tracer et sécuriser la version de données servie par l'API, permettre le retour arrière, et rendre la publication des exports atomique. **Phase touche au pipeline → validation explicite requise (Q2).**
- **Périmètre / modules :**
  - manifeste de snapshot : `version`, `generated_at`, `sha256` (du fichier DuckDB et/ou des exports), `status` (`candidate`/`published`/`failed`), métadonnées qualité (score, dimensions, couverture), format de schéma versionné ;
  - stockage de snapshots (fichiers versionnés + pointeur « courant ») et résolveur côté API (`api/db.py`) ; lecture seule garantie ;
  - publication atomique : écriture dans un répertoire/zone temporaire puis bascule par renommage, pour DuckDB et pour les 6 JSON (`pipeline/export.py`) — **alternative non intrusive** si Q2 refusé : snapshots/manifeste gérés uniquement côté API et documentation, sans modifier `pipeline/`.
  - rollback vers un snapshot antérieur (commande/outil) et refus d'un snapshot incomplet ou corrompu ;
  - exposition de la version servie (`/health`/`/v1/meta` : version de snapshot, date, checksum court) et invalidation du cache par version.
- **Hors périmètre :** pas de changement du schéma DuckDB ni des 6 JSON ; pas de nouveau stockage objet obligatoire.
- **Risques :** régression du flux ETL quotidien (commit `api/BUILD_STAMP`, publication dashboard) ; verrous DuckDB ; espace disque (rétention à définir, ex. N derniers snapshots). Mitigation : tests sur copie du warehouse, run d'export sur répertoire temporaire, rétention paramétrable, `_ensure_catalog_complete` conservé.
- **Tests / validation :** création/validation de manifeste, checksum, bascule atomique (simulation de panne en milieu d'export → ancien jeu intact), rollback N→N-1, refus snapshot corrompu/incomplet/partiel, `/health` et `/v1/meta` exposent la version, non-régression `test_export.py`, `test_quality.py`, `test_load.py`, CI `transform`/`orchestration`.
- **Critères d'acceptation :** toute réponse API est rattachable à une version de snapshot (version, date, checksum) ; rollback démontré ; panne simulée sans jeu partiel publié ; 228+ tests existants verts ; pipeline inchangé hors ajouts validés.

### Phase 9 — Sécurité, performance, observabilité, exploitation

- **Objectif :** durcir et rendre exploitable en production l'ensemble agent + frontend.
- **Périmètre / modules :**
  - sécurité : revue complète post-Phases 1–8 ; scopes de clés API, journal d'audit des appels sensibles, en-têtes/CSP adaptés au frontend, `ALLOWED_HOSTS` en production, retrait de l'origine morte, `pip-audit` propre, secrets gérés hors dépôt ;
  - performance : cache de requêtes/métadonnées indexé par version de snapshot (mémoire ou Redis), pooling/coût des connexions DuckDB, taille des payloads, compression, pagination si nécessaire ;
  - rate limiting : stockage partagé Redis si multi-instances (sinon mono-instance documentée), quotas par route/clé, budget tokens/jour ;
  - observabilité : logs structurés JSON corrélés `X-Request-ID`, métriques (latence, taux d'erreur, tokens/coût, taux de succès SQL, latence outils), healthchecks, éventuel export OTLP/Prometheus et Langfuse optionnel (Q8) ;
  - exploitation : déploiement API + frontend indépendant, `DEPLOY.md`/`SECURITY.md`/`.env.example` à jour, sauvegarde/rotation des snapshots, procédure d'incident.
- **Hors périmètre :** pas de fonctionnalité produit nouvelle.
- **Risques :** complexité infra (Redis, déploiement) ; dépendance externe. Mitigation : chaque brique activable par configuration avec repli mémoire par défaut documenté.
- **Tests / validation :** tests de charge (scénarios README + agent mocké), tests de cache/invalidation, tests de scopes/audit/quotas, test d'en-têtes sécurité et CSP sur le frontend, `pip-audit`, vérification doc ↔ code automatisée (noms d'outils, routes, constantes), run CI complet.
- **Critères d'acceptation :** rapport de charge avec seuils convenus ; aucun constat de sécurité élevé ouvert ; logs/metrics disponibles ; documentation alignée sur le code ; déploiement documenté et testé hors production.

### Phase 10 — Benchmark Text-to-SQL, évaluations et recette finale

- **Objectif :** prouver objectivement la qualité (cible **≥ 95 % sur ≥ 100 questions**) et figer une version de référence.
- **Périmètre / modules :**
  - corpus versionné de **≥ 100 questions/réponses** bilingues FR/EN couvrant : indicateurs/synonymes, pays/alias, comparaisons, classements, agrégations régionales, croissance, corrélation, outliers, projections, qualité/couverture, ambiguïtés, requêtes SQL directes, questions hors périmètre ;
  - exécution en deux volets : (a) **déterministe** (outils/SQL sans LLM) exécutable en CI et bloquant ; (b) **avec LLM réel** (Gemini, hors CI ou job dédié avec clé) mesurant exactitude de réponse/SQL, taux d'exécution, retries, latence, tokens ;
  - rapport de benchmark (exactitude, échecs détaillés, régression vs version précédente), évaluations d'accessibilité/qualité frontend, tests E2E complets API + frontend ;
  - recette de la release : documentation finale, changelog, version, critères de sortie.
- **Hors périmètre :** pas de correction de code produit sans phase dédiée ; les échecs du benchmark font l'objet d'itérations ciblées validées.
- **Risques :** jeu de test trop accommodant ou biaisé vers le déterminisme ; modèle Gemini réel non disponible au moment voulu. Mitigation : rédaction des questions avant implémentation des réponses, revue croisée, jeu élargi > 100, tests réels planifiés avec le porteur.
- **Tests / validation :** exécution du benchmark avec rapport vérifiable ; seuil ≥ 95 % ; aucune régression vs baseline Phase 0 ; CI verte complète.
- **Critères d'acceptation :** rapport de benchmark ≥ 95 % sur ≥ 100 questions (volet LLM réel démontré et volet déterministe bloquant en CI) ; tous les critères des Phases 1–9 vérifiés ; release validée par le porteur.

---

## 4. Matrice des exigences cibles → phases

| Exigence | Phase(s) |
|---|---|
| Gemini via SDK officiel `google-genai`, env `GEMINI_API_KEY`/`GEMINI_MODEL`/`GEMINI_FALLBACK_MODEL`, retries/429/timeouts/tokens/streaming, jamais de clé exposée | 2 (tests 5, 9) |
| Agent bilingue FR/EN avec outils combinés | 1, 4, 5 |
| Mémoire bornée | 5 |
| Couche sémantique fondée sur le schéma réel | 1 |
| Text-to-SQL robuste (SQLGlot, whitelist, lecture seule, timeouts, max 2 retries, erreurs non brutes) | 3 |
| Analytics Engine déterministe | 4 |
| Visualization Engine (ECharts + MapLibre optionnel, spec JSON validée, jamais de JS LLM, graphiques listés, exports PNG/SVG/CSV, plein écran, light/dark) | 6, 7 |
| Design system premium WCAG 2.2 AA | 7 (vérifié 9) |
| Frontend React + TS + Vite | 7 |
| Réutilisation open source évaluée | 0 (fait), 2, 3, 7, 9 |
| Performance / cache | 9 |
| Sécurité | 3, 5, 9 |
| Tests + benchmark ≥ 100 questions, objectif ≥ 95 % | 3, 4, 10 |
| Snapshots DuckDB versionnés (version, date, checksum, statut, méta qualité, lecture seule, rollback, publication atomique) | 8 |
| Phases 0 → 10 avec validation | Toutes |

---

## 5. Prochaine étape

En attente de la **validation du porteur** sur :
1. ce diagnostic et les 7 documents `docs/audit/` ;
2. les décisions Q1–Q8 (§ 2) ;
3. l'ordre et le périmètre de la première phase à lancer (proposée : **Phase 1 — couche sémantique**, puis Phase 2 en parallèle si `google-genai` est validé et une clé de test est disponible).

Aucun code, aucune dépendance, aucun workflow et aucune publication ne seront modifiés avant cet accord.
