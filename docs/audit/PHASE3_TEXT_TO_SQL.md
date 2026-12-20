# Phase 3 — Text-to-SQL robuste (SQLGlot)

## Ce qui a changé

- `api/sql_guard.py` est refondu autour de **SQLGlot** (dialecte `duckdb`) :
  validation AST en liste blanche, durcissement de la connexion, exécution
  bornée, erreurs génériques, budget de correction par question, validation
  métier des résultats et contexte de schéma.
- `api/agent_tools.py` : `run_sql_tool` accepte un budget optionnel
  (`sql_budget`) ; `execute_tool` le transmet sans changer les 18 outils ni
  leurs signatures publiques. Les appels directs sans budget restent valides.
- `api/routes/agent.py` : chaque question (`/agent/chat` et
  `/agent/chat/stream`) crée son propre `SQLAttemptBudget` et l'injecte dans
  `execute_tool`. Le prompt système est complété par le contexte de schéma
  (`sql_schema_context(conn, question)`).
- Dépendance `sqlglot>=30.0.0,<31.0.0` ajoutée à `requirements.txt` et
  `pyproject.toml` (testé avec 30.35.0).
- `.env.example`, `README.md`, `DEPLOY.md` documentent
  `SQL_TIMEOUT_SECONDS` (5 s), `SQL_MEMORY_LIMIT` (`256MB`) et `SQL_THREADS`
  (2).
- Aucun changement de schéma DuckDB, aucun SQL d'écriture, aucun cache durable,
  aucun changement du pipeline d'ingestion.

## Validation SQL (liste blanche par défaut)

1. **Analyse** : longueur ≤ 4000 caractères, tokenisation puis parsing SQLGlot.
   Une seule instruction, racine `SELECT` (ou `WITH … SELECT`, `UNION`,
   `INTERSECT`, `EXCEPT`). Tout nœud portant un commentaire (`--`, `/* */`) est
   refusé.
2. **Nœuds autorisés** : uniquement les clauses et expressions listées dans
   `ALLOWED_NODE_TYPES` (projection, `FROM`/`JOIN`, filtres, `GROUP BY`,
   `HAVING`, `QUALIFY`, `ORDER BY`, `LIMIT`/`OFFSET`, alias, sous-requêtes,
   CTE, `CASE`, `CAST`/`TRY_CAST`, opérateurs arithmétiques et de comparaison,
   `IN`, `BETWEEN`, `LIKE`, `IS`…). Tout le reste est refusé, notamment
   `PIVOT`, `TABLESAMPLE`, `FOR UPDATE`, `AT (VERSION …)`, `INTO`, `Lambda`,
   `Bracket`/`Slice`, `Placeholder`/`Parameter`.
3. **Fonctions** : liste blanche explicite `ALLOWED_FUNCTIONS` (agrégats,
   fenêtrage, mathématiques, chaînes, dates/heure, conditionnelles).
   `exp.Anonymous` n'est accepté que si son nom figure dans la liste. Sont donc
   refusés `read_csv*`, `read_parquet`, `glob`, `query`, `duckdb_*`,
   `pragma_*`, `sqlite_*`, `range`, `unnest` en table, `current_setting`,
   `getenv`, `version`, `current_database`, etc.
4. **Tables** : une référence de table doit être un `Identifier` (jamais un
   littéral ni une fonction de table), sans `catalog`, avec schéma vide ou
   `main`, et son nom doit appartenir aux cinq tables autorisées
   (`dim_country`, `dim_indicator`, `dim_date`, `fact_indicators`,
   `projections`) ou aux CTE définies dans la requête. Les jointures `CROSS
   JOIN` sont refusées.

### Fermeture S-01 (replacement scan)

`SELECT * FROM '/tmp/x.csv'` se parse en `Table(this=Identifier('/tmp/x.csv'))` :
le nom n'est pas dans la liste blanche et la requête est refusée **avant**
DuckDB. Le test `test_replacement_scan_csv_is_refused_without_reading_file`
vérifie qu'un fichier contenant une valeur secrète n'apparaît ni dans le
résultat ni dans le message générique, et que le détail n'est présent que dans
les logs serveur. En défense en profondeur, `enable_external_access=false`
est appliqué sur la connexion : le test
`test_connection_hardening_blocks_direct_file_access` montre qu'une requête
qui contournerait l'AST (exécutée directement) échoue sur l'accès fichier.

### S-02 / durcissement

- Schémas/catalogues externes (`information_schema`, `system`, `memory`,
  schéma autre que `main`) refusés.
- Écritures/DDL (`DELETE`, `UPDATE`, `INSERT`, `DROP`, `CREATE`, `COPY`,
  `ATTACH`, `PRAGMA`, `EXPLAIN`) refusées par la racine ou les nœuds.
- Multi-instructions (`SELECT 1; SELECT 2`, `SELECT 1;;`,
  `SELECT 1; DROP …`) refusées.
- `FROM '…'`, `JOIN '…'`, fonctions de table et commentaires refusés.
- La connexion reste ouverte en `read_only=True` par `api/db.py` ; les tests
  `test_dangerous_sql_is_rejected_by_run` vérifient en plus que la table n'est
  pas modifiée.

## Exécution bornée et défense en profondeur

- Avant exécution, `_harden_connection` applique
  `SET memory_limit`, `SET threads` et `SET enable_external_access = false`
  sur la connexion existante (compatible avec `read_only=True` et les
  connexions déjà ouvertes). Un échec de réglage est journalisé en debug ;
  la validation AST reste le garde-fou principal.
- Chaque requête est encapsulée dans
  `SELECT * FROM (<sql validé>) AS guarded_query LIMIT <cap>`, avec
  `cap = min(max_rows, 200)`. Un résultat de plus de 100 colonnes est refusé
  avec le code `sql_result_too_wide`.
- Timeout : la requête s'exécute dans un thread worker ; à l'échéance
  (`SQL_TIMEOUT_SECONDS`, défaut 5 s), le thread appelant invoque
  `conn.interrupt()` et attend la fin du worker. Le test chronométré
  `test_timeout_interrupts_slow_query_and_keeps_connection_usable` vérifie
  qu'une CTE récursive quasi infinie renvoie `sql_timeout` et que la connexion
  reste utilisable (`SELECT 42`).

## Erreurs renvoyées au LLM

Le LLM ne reçoit qu'un message générique stable et un `code` ; le détail
DuckDB/trace reste dans les logs serveur (`logger.warning`).

| Code | Message générique |
|---|---|
| `sql_rejected` | requête refusée (lecture seule, tables autorisées, etc.) |
| `sql_execution_failed` | requête non exécutable (colonnes, syntaxe…) |
| `sql_timeout` | délai d'exécution dépassé |
| `sql_budget_exhausted` | budget de corrections SQL épuisé pour la question |
| `sql_result_too_wide` | trop de colonnes renvoyées |

Les tests vérifient que le nom de colonne/table inconnue et « Binder Error »
n'apparaissent pas dans le résultat outil, mais apparaissent dans les logs
(`test_raw_duckdb_error_is_not_returned_but_logged`,
`test_dangerous_sql_is_rejected_by_run`,
`test_agent_chat_enforces_per_question_sql_correction_budget`).

## Budget de correction par question

`SQLAttemptBudget(max_corrections=2)` autorise **1 tentative initiale + 2
corrections**, soit 3 échecs max par question. Chaque échec (refus, erreur
d'exécution, timeout, résultat trop large) incrémente `failed_attempts` ; un
succès ne consomme rien. Une fois les 3 échecs atteints, les appels `run_sql`
suivants de la même question renvoient immédiatement `sql_budget_exhausted`
sans toucher DuckDB. Le budget est créé par requête HTTP dans `/agent/chat` et
`/agent/chat/stream` (pas de compteur global partagé entre questions).

Tests : `test_attempt_budget_allows_initial_plus_two_corrections_then_refuses`,
`test_attempt_budget_counts_execution_and_timeout_failures`,
`test_agent_tools_execute_tool_passes_sql_budget`,
`test_agent_chat_enforces_per_question_sql_correction_budget` (route réelle
avec provider simulé : 3 réponses `sql_rejected` puis `sql_budget_exhausted`).

## Validation métier et contexte de schéma

- **Avertissements de résultat** (`warnings`, sans casser `rows/columns`) :
  - présence de `is_imputed = true` → avertit que des valeurs sont imputées ;
  - présence de `is_reliable = false` → avertit que des projections ne sont
    pas fiables ;
  - agrégat (`SUM`, `AVG`, `MEDIAN`, écart-type, variance, quantiles) sur
    `value`/`projected_value` sans référence à une colonne d'indicateur
    (`indicator_key`, `indicator_code`, `indicator_name`) → avertit que les
    unités sont mélangées et qu'il faut ventiler par indicateur.
- **Refus** : requête hors liste blanche, résultat > 100 colonnes, erreurs
  d'exécution/timeout/budget.
- **Contexte de schéma** : `sql_schema_context(conn, question)` lit les
  colonnes réelles par `PRAGMA table_info` (repli sur le contrat statique si
  l'introspection échoue) et interroge la couche sémantique Phase 1
  (`find_indicators`, `find_countries`) pour lister les codes/unités et pays
  probables de la question. Ce contexte est ajouté au message système de
  `/agent/chat` et `/agent/chat/stream` (test
  `test_agent_system_message_includes_schema_context_from_semantic_layer`).

## Tests et vérifications

- `tests/test_sql_guard.py` : **122 tests** (collecte pytest), couvrant :
  - 36 requêtes de référence autorisées (jointures, CTE, CTE récursive, quoting,
    sous-requêtes, fenêtrage, `CASE`, `CAST`, dates, `LIKE/ILIKE`, `VALUES`,
    littéraux contenant du SQL, etc.) ;
  - 54 requêtes interdites (S-01, S-02, DDL/DML, commentaires, multi-instructions,
    clauses DuckDB, schémas/catalogues, fonctions fichier/session) ;
  - exécution réelle sur fixture DuckDB : plafonds de lignes/colonnes, refus
    des écritures, timeout effectif, durcissement de connexion, erreurs non
    brutes, avertissements métier, budget de correction ;
  - contexte de schéma via la couche sémantique.
- `tests/test_api.py` : 2 tests ajoutés (contexte de schéma injecté dans le
  prompt système, budget SQL par question sur `/agent/chat`), tests Phase 2 et
  antérieurs inchangés.
- Suite complète : `py -m pytest -q` → **376 passed, 2 skipped** (skip Dagster
  préexistant + test LLM live opt-in) ; `py -m ruff check .` → OK.

## Limites connues (honnêtes)

- La validation AST est volontairement conservatrice : certaines expressions
  DuckDB valides mais non listées (JSON, types complexes, `LATERAL`, etc.) sont
  refusées. Il faut étendre explicitement `ALLOWED_NODE_TYPES` /
  `ALLOWED_FUNCTIONS` pour les autoriser.
- La liste blanche de fonctions s'appuie sur les noms canoniques SQLGlot ; la
  borne `<31.0.0` évite une dérive silencieuse liée à un changement de mapping.
- Le benchmark de 100 questions Text-to-SQL et le harnais de benchmark
  déterministe restent prévus en Phase 10 (non exécutés ici) ; la couverture
  actuelle est le corpus de requêtes de référence ci-dessus.
- Pas de cache SQL durable (Phase 9).
- La validation métier est statique/post-résultat ; elle ne remplace pas le
  registre métrique du futur Analytics Engine (Phase 4).
