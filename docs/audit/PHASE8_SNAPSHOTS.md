# Phase 8 — Snapshots versionnés, publication atomique et rollback

## Ce qui a changé

- **Nouveau module `pipeline/snapshots.py`** : stockage versionné, manifeste
  versionné (`schema_version: "1"`), checksums SHA-256, validation, pointeur
  `current.json`, commit atomique, rollback, rétention, CLI `list` / `validate`
  / `rollback`.
- **`pipeline/export.py`** :
  - `publish_snapshot(quality_report, db_path=..., export_dir=...,
    snapshot_root=..., retention=...)` construit un candidat complet dans un
    répertoire de staging caché (5 exports + rapport qualité + copie du fichier
    DuckDB), le checksum, le renomme en snapshot `candidate`, puis le publie ;
  - les fonctions d'export internes acceptent un `target_dir` optionnel (les
    appelants existants et les tests restent compatibles) et écrivent en UTF-8 ;
  - `_ensure_catalog_complete` est conservé et reste appelé avant tout export ;
  - `export_all()` reste disponible pour les appels directs historiques ; le
    CLI (`pipeline/main.py`) passe désormais par `publish_snapshot`.
- **`pipeline/main.py`** : `run_export(report)` publie un snapshot versionné ;
  nouvelles commandes `python -m pipeline.main snapshots` et
  `python -m pipeline.main rollback <version>`.
- **`api/db.py`** : résolveur de snapshot en lecture seule.
  - Si `SNAPSHOT_DIR/current.json` existe, la connexion ouvre
    `<SNAPSHOT_DIR>/<version>/warehouse.duckdb` en `read_only=True` après
    validation du manifeste et des checksums.
  - Résolution mise en cache par `(racine, version, sha256 du pointeur)` :
    les checksums ne sont recalculés qu'une fois par version ; un changement de
    pointeur (nouvelle publication ou rollback) invalide le cache.
  - Pointeur ou snapshot corrompu / incomplet / non `published` → `503`, jamais
    de repli silencieux. Sans aucun pointeur (entrepôt local historique) →
    repli sur `data/warehouse.duckdb`.
- **`api/routes/health.py`, `api/routes/v1.py`, `api/models.py`** : `/health`
  et `/v1/meta` exposent `snapshot` (`version`, `generated_at`, `checksum` court
  de 12 caractères, `status`). `/health` lit le score et la date qualité depuis
  le manifeste du snapshot servi (ou le rapport JSON historique en l'absence de
  snapshot).
- **Configuration** : `.env.example`, `README.md`, `DEPLOY.md` documentent
  `SNAPSHOT_DIR` (défaut `data/snapshots`) et `SNAPSHOT_RETENTION` (défaut `5`,
  `0` = illimité).
- **Docs** : cette note, `README.md` (architecture, flux, section Snapshots
  versionnés, API, variables, tests, déploiement) et `DEPLOY.md`.

## Format du snapshot

```
<SNAPSHOT_DIR>/
  current.json
  <version>/                       # 20261220T015346747990Z (UTC, triable)
    manifest.json
    warehouse.duckdb
    exports/
      indicators.json
      country_profiles.json
      rankings.json
      summary_stats.json
      projections.json
      quality_report.json
```

`manifest.json` (extrait) :

```json
{
  "schema_version": "1",
  "version": "20261220T015346747990Z",
  "generated_at": "2026-12-20T01:53:46.747990+00:00",
  "status": "published",
  "sha256": {
    "duckdb": "<64 hex>",
    "exports": {
      "indicators.json": "<64 hex>",
      "country_profiles.json": "<64 hex>",
      "rankings.json": "<64 hex>",
      "summary_stats.json": "<64 hex>",
      "projections.json": "<64 hex>",
      "quality_report.json": "<64 hex>"
    }
  },
  "quality": {
    "score": 87.0,
    "last_run": "2026-12-19T15:54:52.656243+00:00",
    "dimensions": {"completeness": {"score": 77.9}, "...": {}},
    "coverage": {
      "observations": 1234,
      "non_null": 1000,
      "countries": 54,
      "indicators": 124,
      "observed": 900,
      "imputed": 100,
      "imputed_pct": 10.0
    }
  },
  "error": null
}
```

`current.json` :

```json
{
  "schema_version": "1",
  "version": "20261220T015346747990Z",
  "published_at": "2026-12-20T01:53:49.000000+00:00",
  "sha256": "<sha256 du fichier DuckDB>"
}
```

Statuts : `candidate` (snapshot complet checksumé mais pas encore publié),
`published` (courant ou antérieur publiable), `failed` (échec d'export, message
dans `error`, sans fichiers lourds). Un manifeste `failed` ne peut pas être
publié ni servir de cible de rollback.

## Publication atomique

1. Création d'un répertoire `.staging-<version>-<uuid>` sous `SNAPSHOT_DIR`.
2. Connexion DuckDB en lecture seule sur le fichier source ; appel de
   `_ensure_catalog_complete` ; écriture des 5 JSON et du rapport qualité dans
   `staging/exports/` ; copie du fichier DuckDB dans `staging/warehouse.duckdb`.
   Une erreur ici supprime le staging, enregistre un manifeste `failed` et ne
   touche ni `DASHBOARD_DATA_DIR` ni le pointeur courant.
3. Checksums SHA-256 de l'entrepôt et des six exports, écriture du manifeste
   `candidate`, renommage atomique du staging vers `<version>/`.
4. Commit : copie des six exports dans un répertoire temporaire de
   `DASHBOARD_DATA_DIR`, sauvegarde des six fichiers existants, remplacement
   fichier par fichier via `os.replace`, écriture du manifeste `published`, puis
   remplacement atomique de `current.json` (écrit dans un fichier temporaire du
   même répertoire). En cas d'échec avant la bascule du pointeur : les exports
   remplacés sont restaurés depuis la sauvegarde et le manifeste est remis à
   `candidate`.
5. Nettoyage des répertoires temporaires et application de la rétention
   (`SNAPSHOT_RETENTION` derniers snapshots publiés, le courant et la cible
   étant toujours conservés).

Le rollback rejoue exactement l'étape 4 pour un snapshot `published` validé :
les six JSON de `DASHBOARD_DATA_DIR` sont remplacés avec restauration en cas
d'échec, puis `current.json` est basculé vers la version cible. Le snapshot le
plus récent reste stocké : un rollback inverse est possible.

## Résolution API et invalidation du cache

- `api/db.py` lit `current.json` à chaque requête (fichier minuscule) ; la clé
  de cache inclut la racine, la version et le `sha256` du pointeur.
- À froid, le snapshot est validé (structure du manifeste, présence des sept
  fichiers, SHA-256 de chacun).
- Tant que le pointeur vise la même version, aucune relecture disque des
  checksums n'a lieu. Dès qu'un nouveau snapshot est publié ou qu'un rollback
  change la version, la clé change et le nouveau snapshot est validé.
- Les routes `/health` et `/v1/meta` dépendent du même résolveur ; un snapshot
  corrompu produit un `503` explicite.

## Tests et vérifications

- Nouveau fichier `tests/test_snapshots.py` — **13 tests** :
  1. création/publication : manifeste `schema_version`, version, date, statut,
     checksums DuckDB + 6 exports, métadonnées qualité (score, dimensions,
     couverture), présence et égalité binaire des exports dans le snapshot et
     `DASHBOARD_DATA_DIR`, pointeur, validation CLI de la cible ;
  2. validation des manifestes `candidate` / `failed` et rejet des schémas,
     checksums ou statuts invalides ;
  3. refus d'un snapshot corrompu (entrepôt modifié, export modifié) ou
     incomplet (export supprimé) ;
  4. panne simulée au milieu de l'export : ancien jeu, ancien pointeur et
     snapshot courant intacts, manifeste `failed` enregistré ;
  5. panne simulée pendant la bascule des fichiers : les exports déjà remplacés
     sont restaurés, pointeur inchangé, snapshot laissé `candidate` non courant ;
  6. rollback N → N−1 : pointeur, fichier DuckDB lu par l'API et six JSON
     reviennent à la version antérieure ;
  7. refus de rollback vers un snapshot corrompu, incomplet, `failed`, inconnu
     ou un identifiant invalide, sans modification du courant ;
  8. rétention : seuls les N derniers publiés restent, rollback encore possible ;
  9. configuration de rétention (`SNAPSHOT_RETENTION`, erreur de parsing,
     `0` = illimité) ;
  10. CLI `list` / `validate` / `rollback` ;
  11. API `/health` + `/v1/meta` : version, date, checksum court, score qualité,
     cache non recalculé pour une même version, invalidation après rollback ;
  12. API : snapshot courant corrompu → `503` sur `/health` et `/v1/meta` ;
  13. repli historique sans pointeur : `snapshot: null` et lecture de
      `data/warehouse.duckdb` sans régression.
- **Intégration CLI réelle sur une copie temporaire** (entrepôt et qualité
  réels, `SNAPSHOT_DIR`/`DASHBOARD_DATA_DIR` dans `%TEMP%`, sans toucher aux
  données du dépôt) : deux `python -m pipeline.main export` successifs ont
  publié deux snapshots (`20261220T015346747990Z`,
  `20261220T015351939796Z`, checksum court `49d1b915b672`), `snapshots` a listé
  les deux avec le marqueur courant, `rollback` vers le premier a restauré un
  `country_profiles.json` au hash identique, puis `validate` a répondu
  `OK 20261220T015346747990Z published`.
- `py -m ruff check .` → OK.
- `py -m pytest -q` → **524 passed, 2 skipped**, 7 warnings (511 existants +
  13 nouveaux ; skips inchangés : Dagster préexistant et test LLM live sans
  clé). Non-régression confirmée sur `test_export.py`, `test_quality.py`,
  `test_load.py`, `test_api.py`, `test_copilot.py`, `test_semantic.py`,
  `test_orchestration.py` et le reste de la suite.
- Frontend non modifié par la Phase 8 ; ses suites sont relancées en
  vérification finale (`typecheck`, `build`, Vitest, Playwright).
- Aucun fichier du dashboard `opendataviz-pipeline` modifié
  (`git status --short` vide) ; aucun commit, aucun push, aucun déploiement.

## Limites et hors périmètre

- **Pas de verrou inter-processus** : la publication suppose un seul écrivain
  pipeline à la fois (le cron quotidien et l'API sont séparés ; l'API ne lit
  qu'en lecture seule). Une exécution concurrente de deux exports n'est pas
  arbitrée par un verrou de fichier ; le pointeur atomique empêche seulement
  un état partiel d'être servi.
- **Validation checksum en cache** : un snapshot déjà validé pour la version
  courante n'est pas re-hashé à chaque requête. Une corruption du disque après
  résolution ne sera détectée qu'au prochain changement de version/pointeur ou
  au redémarrage du processus.
- **Stockage local uniquement** : `SNAPSHOT_DIR` reste un répertoire local
  (pas de stockage objet) ; sur l'offre Render gratuite sans disque persistant,
  les snapshots vivent dans l'image reconstruite au build, donc le rollback
  s'opère avant reconstruction ou avec un volume persistant.
- **`export_all()` direct** : conservé pour compatibilité et utilisé seulement
  si `run_export` est appelé sans rapport qualité ; le chemin CLI normal
  (`export`, `all`) publie toujours via le snapshot atomique.
- **Pas de changement** du schéma DuckDB, du contenu des six JSON, des
  workflows, de `api/BUILD_STAMP` ni du contrat de données ; `pipeline/load.py`,
  `transform/`, `ingest/`, `orchestration/`, imputation et projections ne sont
  pas modifiés.
- Phase 9 (sécurité/performance/observabilité) et Phase 10 (benchmark) non
  commencées.
