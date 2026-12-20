# Audit de sécurité — OpenDataViz Agent (Phase 0)

- **Date :** 2026-12-19 — commit `34bc2c6`
- **Périmètre :** API FastAPI (`api/`), agent LLM, garde-fou SQL, exports, CORS/en-têtes, rate limiting, conteneur Docker, CI/CD, secrets du dépôt.
- **Méthode :** revue de code, lecture de l'audit antérieur `audit/SECURITY-AUDIT-2026-12.md` (à ne pas confondre avec le présent document), tests unitaires exécutés, sondes HTTP sur l'application locale (TestClient), sondes SQL contrôlées sur `data/warehouse.duckdb` en lecture seule.
- **Limites :** pas de test d'intrusion externe, pas de test de charge, pas de `pip-audit` exécuté localement (seulement défini en CI), pas d'accès à l'environnement Render réel, pas de test d'appels LLM réels (aucune clé).
- **Point d'attention :** l'audit antérieur `audit/SECURITY-AUDIT-2026-12.md` contient des chiffres qui ne correspondent plus au code (ex. `max_tokens=700` alors que `api/routes/agent.py` fixe `MAX_TOKENS = 2200`). Voir S-05.

---

## 1. Modèle de menace (rappel)

L'API sert des **données publiques en lecture seule**. Les actifs à protéger sont :

1. le **quota LLM payant** derrière `/agent/chat` et `/agent/chat/stream` ;
2. les **CPU/mémoire** du processus DuckDB/pandas (routes de lecture, exports, exécution SQL de l'agent) ;
3. l'**intégrité** du service et de l'hôte (fichiers, secrets d'environnement, disponibilité) ;
4. l'**intégrité des réponses** (ne pas laisser un contenu non fiable détourner l'agent).

Tout ce qui est dans le conteneur et lisible par l'utilisateur `app` doit être considéré comme exposable si l'agent exécute du SQL arbitraire.

---

## 2. Contrôles existants — vérifiés

| Contrôle | Fichier | Preuve d'exécution |
|---|---|---|
| CORS explicite, `*` refusé par défaut, credentials désactivés | `api/security.py`, `api/main.py` | `test_wildcard_cors_is_refused_by_default` ; origines par défaut = dashboard live + localhost |
| En-têtes de sécurité : `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`, COOP, CORP, HSTS, CSP | `api/main.py` `_security_headers` | Lecture code ; non re-testé en ligne |
| `X-Request-ID` + `Cache-Control: no-store` sur `/agent/*` et `/v1/copilot/*` | `api/main.py` `_request_guard` | Lecture code |
| Limite de taille de corps 64 Kio | `api/main.py` `MAX_BODY_BYTES` ; `test_api.py` | Lecture code ; couvre les requêtes avec `Content-Length` |
| Rate limiting global 120/min + quotas par route (agent 6/min·40/h, copilote 20/min, export 20/min, bundle 6/min·40/h) | `api/limiter.py`, `api/routes/*.py` | `test_rate_limit_headers_are_exposed` ; bascule sur `GlobalRateLimitMiddleware` nécessaire avec FastAPI 0.141 |
| Identité de quota proxy-aware (entrée la plus à droite de `X-Forwarded-For`, validée par `ipaddress`) | `api/security.py` `client_ip` | `test_client_ip_uses_rightmost_forwarded_entry`, `test_client_ip_rejects_garbage_forwarded_header`, `test_client_ip_can_disable_proxy_trust` |
| Clés API optionnelles (`API_KEYS`, `REQUIRE_API_KEY`) avec comparaison à temps constant, clé invalide → bucket IP (pas de nouveau compteur) | `api/security.py` | 5 tests `test_security.py` |
| Garde d'origine sur `/agent/chat` et `/agent/chat/stream` (403 sans `Origin` autorisé ni clé valide) | `api/routes/agent.py` `require_site_origin` | Sonde TestClient : `POST /agent/chat` sans Origin → **403** ; 4 tests `test_security.py` |
| Validation Pydantic stricte des messages : rôles `user|assistant` uniquement, message ≤ 2 000 car., historique ≤ 16 msg | `api/routes/agent.py` `ChatRequest` | `test_agent_rejects_system_history_role_before_calling_llm` (422), `test_agent_accepts_user_and_assistant_history_without_network` |
| `/health` masque fournisseur/modèle LLM aux appelants anonymes | `api/routes/health.py` | `test_health_reports_llm_configuration_without_network` |
| Connexion DuckDB `read_only=True` par requête, fermée en fin de requête | `api/db.py` | Lecture code ; sondes SQL exécutées sur connexion read-only |
| Exports : neutralisation des formules CSV (`=`, `+`, `-`, `@`) | `api/routes/export.py` `_csv_safe` | `test_csv_formula_injection_is_neutralised` |
| Conteneur non-root (`app`), healthcheck, `--proxy-headers`, `--limit-concurrency 200`, `--no-server-header` | `api/Dockerfile` | Lecture fichier |
| CI sécurité : `pip-audit` avec 4 exceptions orjson, Dependabot pip + actions | `.github/workflows/ci.yml`, `.github/dependabot.yml` | Lecture fichiers ; **non exécuté localement** |
| Aucun secret dans le dépôt ; `.env` gitignoré | `.gitignore`, inventaire des fichiers | Inspection de l'arborescence ; seul `.env.example` (valeurs vides) |

---

## 3. Constats de sécurité

Chaque constat suit le format demandé : Description / Fichier / Cause / Impact / Gravité / Correction proposée / Test de validation.

### S-01 — Contournement du garde-fou SQL par lecture de fichier locale (scan de remplacement DuckDB)

- **Gravité :** Élevée
- **Description :** `run_readonly_sql` autorise `SELECT * FROM '<chemin>'`. DuckDB interprète un littéral de chaîne placé après `FROM` comme un *replacement scan* et lit le fichier (CSV/Parquet/JSON) présent sur le système de fichiers du conteneur. La regex `_TABLE_REF` ne matche que `from|join` suivi d'un identifiant `[a-z_][a-z0-9_.]*`, donc un chemin entre guillemets n'est jamais contrôlé ; les tokens interdits ne contiennent aucun chemin.
- **Fichier :** `api/sql_guard.py` (`validate_sql`, `_TABLE_REF`, `FORBIDDEN_TOKENS`).
- **Cause :** **vérifiée par sonde** le 2026-12-19 : `run_readonly_sql(con, "SELECT * FROM '<fichier temporaire>.csv'")` a renvoyé `columns=['secret']`, `rows=[['hello']]` (fichier hors du périmètre autorisé). `read_csv(...)`, `glob(...)`, `read_parquet(...)` sont pourtant bien bloqués par les tokens. Le contrôle repose sur une liste noire de mots-clés et une regex de tables, pas sur une analyse syntaxique.
- **Impact :** un appelant qui obtient une requête arbitraire de l'agent (ou qui parvient à faire exécuter `run_sql` à l'agent via prompt direct ou injection indirecte dans un document indexé) peut lire des fichiers lisibles par l'utilisateur `app` dans le conteneur (par ex. contenu de `/etc/passwd`, fichiers CSV/JSON déposés, fichiers de configuration non `.env`). La connexion `read_only` empêche la **modification** du warehouse, pas la **lecture** de fichiers externes. Le tout reste limité par le rate-limit (6/min·40/h), le garde d'origine (les navigateurs de l'origine autorisée passent) et le fait que la requête doit être produite par le LLM ou par un appel avec clé API.
- **Correction proposée :**
  1. Remplacer `validate_sql` par une validation AST via SQLGlot (dialecte `duckdb`) : une seule instruction `SELECT`/`WITH`, liste blanche d'expressions (`Column`, `Table`, `Alias`, `Join`, `Where`, `Group`, `Order`, `Limit`, `Case`, `Cast`, `Aggregate`, arithmétique/comparaisons), **liste blanche de fonctions**, refus de toute référence de table qui n'est pas un identifiant autorisé (refus des `Literal` en position de table, des `exp.Table` avec `catalog`/`db` non vides ou noms inconnus).
  2. Défense en profondeur au niveau de la connexion : configurer DuckDB avec `enable_external_access=false` (et vérifier la compatibilité avec l'ouverture `read_only=True` du warehouse) ou un `access_mode`/allowlist équivalent ; à défaut refuser explicitement `FROM`/`JOIN` suivis d'un littéral et toute fonction de table.
  3. Ajouter les tests de non-régression correspondants.
- **Test de validation :** test unitaire `run_readonly_sql(con, "SELECT * FROM '<tmp>.csv'")` → `{"error": ...}` sans lecture du fichier ; tests SQLGlot couvrant `FROM 'x'`, `FROM read_csv(...)`, `JOIN 'x'`, `SELECT * FROM query(...)` ; vérifier que les requêtes légitimes des 18 outils et les requêtes du README restent autorisées.

### S-02 — Garde-fou SQL : faux positifs/négatifs et absence de limites d'exécution

- **Gravité :** Moyenne
- **Description :** La validation par tokens produit des faux positifs (données contenant `drop`, `set`, `glob`… → rejet) et laisse passer des constructions non prévues (`current_setting(...)`, `WITH RECURSIVE`, fonctions scalaires non listées). Aucun timeout d'exécution, aucune limite mémoire/CPU par requête, aucune limite de coût ; les erreurs DuckDB sont renvoyées au modèle (300 caractères) au lieu d'un message générique.
- **Fichier :** `api/sql_guard.py` (`FORBIDDEN_TOKENS`, `validate_sql`, `_short_error`, `run_readonly_sql`).
- **Cause :** liste noire par regex au lieu d'une liste blanche AST ; pas de `SET statement_timeout`/interrupteur ; `_short_error` renvoie le message d'exception tronqué.
- **Impact :** une requête pathologique (produit cartésien, fonction coûteuse) peut bloquer un worker faute de timeout ; les faux positifs dégradent l'expérience agent ; les erreurs SQL exposent noms de tables/colonnes/chemins au LLM.
- **Correction proposée :** SQLGlot + whitelist (voir S-01) ; exécution via curseur avec timeout applicatif (thread/interrupt ou limite DuckDB `memory_limit`/`threads` positionnée sur la connexion) ; erreurs génériques côté LLM, détail uniquement dans les logs serveur ; budget d'échecs SQL (2) par question.
- **Test de validation :** test `SELECT 'DROP TABLE x' AS s` → autorisé ; `WITH RECURSIVE` selon décision ; requête lente/volumineuse interrompue au timeout ; vérifier que la réponse d'erreur au LLM ne contient pas le message DuckDB brut.

### S-03 — Injection de prompt et sorties d'outils non fiables

- **Gravité :** Moyenne
- **Description :** le contenu utilisateur, l'historique, les extraits documentaires (`search_documentation`) et les résultats d'outils (`run_sql`, séries) sont concaténés dans les messages envoyés au LLM. Aucun filtrage côté code n'empêche un contenu de document ou une valeur de déclencher des appels d'outils non désirés (par ex. `run_sql`). Le prompt système n'est pas une barrière de sécurité (déjà reconnu dans `SECURITY.md`).
- **Fichier :** `api/routes/agent.py` (`SYSTEM_PROMPT`, boucle `messages`), `api/agent_tools.py`, `api/knowledge.py`.
- **Cause :** conception « LLM orchestre les outils » sans séparation de privilèges entre outils de lecture et outil SQL ; la seule protection de `run_sql` est S-01/S-02.
- **Impact :** combiné à S-01, une injection indirecte peut conduire à une lecture de fichier locale ; sans S-01, l'impact reste limité aux données publiques et au coût LLM. Les sorties d'outils peuvent aussi être utilisées pour manipuler la réponse (désinformation de l'utilisateur).
- **Correction proposée :** traiter les sorties d'outils comme données non exécutables (délimiteurs, instructions système explicites), restreindre `run_sql` à des cas revus ou exiger une confirmation, borner la taille des sorties, ne jamais renvoyer d'erreur brute, journaliser les appels d'outils sensibles, ajouter des tests de prompt injection (document contaminé, question utilisateur malveillante). À terme, isoler l'exécution SQL dans un processus/worker sans accès aux fichiers sensibles.
- **Test de validation :** jeu de prompts adversariaux (directs, via `history`, via document) vérifiant qu'aucun fichier n'est lu et que le comportement reste dans les outils autorisés ; revue des sorties.

### S-04 — Coût LLM : plafonds perfectibles et compteurs en mémoire

- **Gravité :** Moyenne
- **Description :** le coût par requête agent est borné par 6 tours × `MAX_TOKENS=2200` (soit jusqu'à ~13 200 tokens de sortie + prompts + sorties d'outils), les quotas sont 6/min·40/h par IP/clé, mais les compteurs sont en mémoire (`memory://`) donc multipliés par worker/instance, il n'y a pas de budget global de tokens/coût, pas de plafond de concurrence côté LLM, et la documentation de sécurité indique encore `max_tokens=700`.
- **Fichier :** `api/routes/agent.py`, `api/llm.py`, `api/limiter.py`, `.env.example`, `SECURITY.md`, `audit/SECURITY-AUDIT-2026-12.md`.
- **Cause :** évolution du code sans mise à jour des compteurs/docs ; absence de suivi d'usage (`completion.usage` ignoré).
- **Impact :** risque d'épuisement du quota gratuit voire de coût si le service est exposé publiquement ; dérive documentaire.
- **Correction proposée :** compteurs Redis en production, suivi et journalisation des tokens par requête/clé, budget quotidien par clé et plafond global, `max_tokens` aligné sur le prompt (ou documenté), cap de sorties d'outils en taille, `Retry-After` respecté, plafond de dépense côté fournisseur.
- **Test de validation :** test de dépassement de budget (retour 429), test des compteurs avec stockage partagé simulé, vérification doc/code (`max_tokens`).

### S-05 — Dérive documentaire de sécurité et modèle Gemini par défaut non vérifié

- **Gravité :** Basse
- **Description :** `SECURITY.md` et `audit/SECURITY-AUDIT-2026-12.md` décrivent des contrôles et valeurs qui ne correspondent plus exactement au code : `max_tokens=700` vs 2200 ; noms d'outils/README obsolètes (`search_countries`, `get_indicator_series`, `get_rankings`, `get_summary` au lieu de `list_countries`, `get_indicator_timeseries`, `get_indicator_ranking`, `get_data_quality`) ; README annonce `/indicators/{code}` qui renvoie 404 (vérifié par sonde). `api/llm.py` définit `gemini-3.6-flash` comme modèle Gemini par défaut, identifiant non vérifié et probablement indisponible.
- **Fichier :** `README.md`, `SECURITY.md`, `audit/SECURITY-AUDIT-2026-12.md`, `api/llm.py`, `api/routes/indicators.py`.
- **Cause :** modifications successives du code sans mise à jour de la documentation ; identifiant de modèle écrit en dur sans test.
- **Impact :** mauvaise configuration Gemini (toute requête agent en Gemini échouerait), attentes de sécurité erronées pour un relecteur, routes annoncées inexistantes.
- **Correction proposée :** corriger la doc, supprimer le modèle en dur au profit de `GEMINI_MODEL` obligatoire ou vérifié au démarrage, ajouter un test qui échoue si un modèle par défaut non validé est utilisé, mettre à jour l'audit antérieur ou le marquer comme historique.
- **Test de validation :** test de configuration vérifiant la présence de `GEMINI_MODEL`/valeurs par défaut validées ; test de cohérence `TOOL_SCHEMAS` ↔ README ; test HTTP `/indicators/{code}` (implémenter ou retirer de la doc).

### S-06 — Barrière d'origine non authentifiante et absence de scopes/audit (limites connues)

- **Gravité :** Basse (information)
- **Description :** `require_site_origin` accepte les navigateurs de l'origine autorisée sans clé (comportement voulu pour une UI publique) ; `Origin` est falsifiable par un script. Les clés API n'ont ni scopes (`read`, `export`, `agent`) ni journal d'audit. `ALLOWED_HOSTS` est vide par défaut (TrustedHost désactivé).
- **Fichier :** `api/security.py`, `api/main.py`, `.env.example`.
- **Cause :** choix assumés et documentés dans `SECURITY.md` (barrière anti-abus, pas authentification).
- **Impact :** un script avec clé valide ou usurpant `Origin` peut consommer le quota LLM dans la limite des quotas ; pas de révocation ciblée par scope ; en-tête Host non filtré si le déploiement ne le fait pas en amont.
- **Correction proposée :** scopes par clé, journal d'audit structuré des appels agent/export, `ALLOWED_HOSTS` renseigné en production, WAF/Cloudflare devant l'API, plafond de dépense fournisseur. Retirer l'origine morte `opendataviz-dashboard.onrender.com` de `DEFAULT_ALLOWED_ORIGINS` (hygiène).
- **Test de validation :** tests d'intégration des scopes et du journal d'audit ; test de rejet Host.

### S-07 — Absence de contrôle des sorties de l'agent (fidélité aux données)

- **Gravité :** Moyenne
- **Description :** rien côté code ne vérifie que les chiffres de la réponse finale du LLM proviennent des résultats d'outils ; un modèle peut citer un chiffre erroné ou mal étiqueté (« projeté » vs « observé ») sans être détecté. Le prompt système l'interdit mais n'est pas une garantie technique.
- **Fichier :** `api/routes/agent.py`, `api/agent_tools.py`.
- **Cause :** architecture actuelle : sortie texte libre du LLM, pas de post-validation.
- **Impact :** risque de réponse financière fausse présentée avec assurance, malgré des outils fiables.
- **Correction proposée :** journaliser les résultats d'outils structurés et vérifier les valeurs numériques citées (au minimum les valeurs clés), ou faire produire au modèle une réponse structurée (chiffres + référence outil) validée côté serveur ; ajouter des tests d'évaluation.
- **Test de validation :** tests d'évaluation du benchmark (Phase 10) vérifiant l'exactitude des chiffres et des statuts observée/imputée/projetée.

### S-08 — Écriture non atomique des exports et qualité de sortie JSON

- **Gravité :** Basse
- **Description :** `export_all` écrit les 5 JSON séquentiellement puis `export_quality_report` écrit le 6e ; une interruption laisse un ensemble partiel dans `DASHBOARD_DATA_DIR`. `export_quality_report` utilise `open(path, "w")` sans `encoding` explicite (les accents dépendent de la locale Windows) ; `json.dump` par défaut échappe en ASCII, donc l'impact est limité aux plateformes où l'écriture par défaut diffère.
- **Fichier :** `pipeline/export.py` (`export_all`, `export_quality_report`), `etl.yml`.
- **Cause :** écritures directes dans le dossier final ; pas de fichier temporaire ni de renommage atomique.
- **Impact :** un dashboard ou une API lisant le dossier pendant un export interrompu peut voir un jeu incomplet ; la CI copie ensuite `export/` vers le dépôt dashboard.
- **Correction proposée (hors Phase 0, à valider car touche au pipeline) :** écrire dans un répertoire temporaire du même volume puis basculer par renommage atomique ; spécifier `encoding="utf-8"`. En attendant, ne pas modifier le pipeline sans validation.
- **Test de validation :** test simulant une erreur au milieu de l'export et vérifiant que le dossier publié reste intact.

---

## 4. Tests et sondes exécutés pendant cet audit

| Vérification | Résultat |
|---|---|
| `python -m pytest -q` | **228 passed, 1 skipped** (25,88 s) ; skip = test Dagster (module absent localement) |
| `ruff check .` | **All checks passed** |
| Sonde `POST /agent/chat` sans `Origin` (TestClient) | 403 — le garde d'origine s'applique |
| Sonde `POST /agent/chat/stream` sans `Origin` | 403 |
| Sonde `GET /` `/health` `/indicators` `/countries` `/data/gdp` `/projections/gdp` `/v1/meta` `/v1/countries/GHA/intelligence` `/export/gdp` | 200 |
| Sonde `POST /v1/copilot/ask` | 200 (réponse déterministe sourcée) |
| Sonde `GET /indicators/gdp` | 404 (route documentée mais absente) |
| Sonde `GET /export/bundle` sans paramètre `indicators` | 422 (validation attendue) |
| Sondes `run_readonly_sql` (17 requêtes) | `SELECT * FROM '<fichier>'` **autorisé et exécuté** (S-01) ; `read_csv`, `glob`, `pragma`, `duckdb_settings()`, `drop` bloqués ; faux positifs `'DROP TABLE...'`, `';'`, `WITH RECURSIVE` |

Non exécutés : `pip-audit`, tests de charge, test sur l'API Render déployée, appels LLM réels.

---

## 5. Ce qui reste ouvert (au-delà de la Phase 0)

- ACL réseau/WAF devant l'API, plafonds de dépense chez le fournisseur LLM.
- Stockage partagé des compteurs de rate limiting (Redis) dès plus d'un worker/instance.
- Scopes de clés API, journal d'audit, rotation des clés.
- Isolation d'exécution SQL (processus/conteneur sans fichiers sensibles) si `run_sql` reste exposé.
- Mise à jour continue de la documentation de sécurité et des tests de non-régression.
- Vérification de la licence et de l'auto-hébergement si Langfuse est retenu (voir `OPEN_SOURCE_EVALUATION.md`).
