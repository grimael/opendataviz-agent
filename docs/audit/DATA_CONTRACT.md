# Contrat de données — OpenDataViz Agent

- **Date :** 2026-12-19 — commit `34bc2c6`
- **Source de vérité :** `data/warehouse.duckdb` (schéma créé par `pipeline/load.py`, alimenté par `python -m pipeline.main all`) et les 6 fichiers publiés dans `DASHBOARD_DATA_DIR` (`data/export/` par défaut).
- **Règle :** ce document décrit le contrat **observé**. Aucun nom de table, de colonne, d'unité, d'identifiant ou de format JSON ne doit être modifié sans validation explicite (voir § 7).

---

## 1. Invariants du warehouse DuckDB

1. **Schéma en étoile** : 3 dimensions + 1 table de faits + 1 table de projections.
2. **Clés primaires composites** :
   - `fact_indicators (country_key, indicator_key, date_key)` ;
   - `projections (country_key, indicator_key, year)`.
3. **Périmètre pays** : 54 pays africains (`dim_country`), codes ISO3/ISO2, région, niveau de revenu, capitale, coordonnées.
4. **Périmètre indicateurs** : 124 = 96 indicateurs World Bank WDI (`INDICATORS` dans `pipeline/config.py`) + 28 indicateurs secondaires publiés (`PUBLISHED_SECONDARY_INDICATORS`) répartis sur 9 sources.
5. **Pôles** (`POLES`, ordre et libellés) : `Economy`, `Health`, `Education`, `Infrastructure`, `Agriculture`, `Labour`, `Environment`, `Governance`, `Demography`, `Trade`.
6. **Une ligne de fait par (pays, indicateur, année)** ; `value` est non nulle dans l'état actuel (les trous sont comblés par imputation et marqués).
7. **Statut d'imputation** : `is_imputed = false` → observation officielle ; `is_imputed = true` → valeur non observée (KNN `imputation_method='knn'` ou prévision IMF marquée `imputation_method='imf'`). `imputation_method` porte la méthode ou la source d'origine pour les prévisions IMF.
8. **Projections séparées** : table `projections` dédiée ; `is_reliable` est le drapeau de publication ; une projection n'est jamais une observation.
9. **Année de référence World Bank dynamique** : `WB_END_YEAR` = année courante − 1 (2025 pour 2026), fenêtre par défaut `get_wb_date_range` ; `WB_PER_PAGE=10000`.
10. **Remplacement par indicateur** : un run ne supprime/remplace que les faits des indicateurs rechargés (pas de `DELETE` global) ; un indicateur non rechargé conserve son historique (voir `tests/test_load.py`).
11. **Export bloqué si incomplet** : `_ensure_catalog_complete` vérifie les 124 `short_name` attendus avant d'écrire le moindre JSON.

---

## 2. Schéma physique (types observés dans DuckDB 2.0.1)

### 2.1 `dim_country` — 54 lignes

| Colonne | Type | Null | Clé | Description |
|---|---|---|---|---|
| `country_key` | INTEGER | non | PK | Identifiant interne |
| `iso3_code` | VARCHAR | non | | Code ISO3 (ex. `GHA`) |
| `iso2_code` | VARCHAR | oui | | Code ISO2 (ex. `GH`) |
| `country_name` | VARCHAR | non | | Nom anglais (ex. `Ghana`) |
| `region` | VARCHAR | oui | | Région africaine (ex. `West Africa`) |
| `income_level` | VARCHAR | oui | | Niveau de revenu Banque mondiale |
| `capital_city` | VARCHAR | oui | | Capitale |
| `latitude` | DOUBLE | oui | | Latitude |
| `longitude` | DOUBLE | oui | | Longitude |

### 2.2 `dim_indicator` — 124 lignes

| Colonne | Type | Null | Clé | Description |
|---|---|---|---|---|
| `indicator_key` | INTEGER | non | PK | Identifiant interne |
| `indicator_code` | VARCHAR | non | | Code officiel (`NY.GDP.MKTP.CD`) ou code préfixé source (`IMF_NGDP_RPCH`, `WHO_WHOSIS_000001`, …) |
| `indicator_name` | VARCHAR | non | | Libellé |
| `category` | VARCHAR | oui | | Pôle (`POLES`) |
| `unit` | VARCHAR | oui | | Unité affichée |
| `short_name` | VARCHAR | oui | | Identifiant lisible unique (ex. `gdp`) ; clé d'URL et des JSON |

Répartition par pôle (observée) : Economy 29, Health 24, Infrastructure 18, Education 17, Agriculture 6, Demography 6, Environment 6, Governance 6, Labour 6, Trade 6.

### 2.3 `dim_date` — 95 lignes

| Colonne | Type | Null | Clé | Description |
|---|---|---|---|---|
| `date_key` | INTEGER | non | PK | Égale à l'année |
| `year` | INTEGER | non | | Année |
| `decade` | VARCHAR | oui | | Décennie (`2000s`) |
| `is_recent` | BOOLEAN | oui | | `year >= 2020` dans `multi_source.py` |

### 2.4 `fact_indicators` — 168 937 lignes (19/12/2026)

| Colonne | Type | Null | Clé | Description |
|---|---|---|---|---|
| `country_key` | INTEGER | non | PK | → `dim_country` |
| `indicator_key` | INTEGER | non | PK | → `dim_indicator` |
| `date_key` | INTEGER | non | PK | → `dim_date` (année) |
| `value` | DOUBLE | oui | | Valeur de l'indicateur |
| `yoy_change` | DOUBLE | oui | | Variation année sur année (calculée par `pipeline/transform.py` / rafraîchie après imputation) |
| `is_imputed` | BOOLEAN | oui (défaut false) | | `true` = non observé |
| `imputation_method` | VARCHAR | oui | | `knn` (36 403 lignes) ou source pour les prévisions IMF (`imf`, 317 lignes) |
| `extracted_at` | TIMESTAMP | oui (défaut `current_timestamp`) | | Horodatage de chargement |

Aucune clé étrangère déclarée dans DuckDB ; les jointures sont assurées par le code et les tests. Aucun index secondaire (`duckdb_indexes()` vide) ; les PK sont les seuls index.

### 2.5 `projections` — 23 485 lignes

| Colonne | Type | Null | Clé | Description |
|---|---|---|---|---|
| `country_key` | INTEGER | non | PK | → `dim_country` |
| `indicator_key` | INTEGER | non | PK | → `dim_indicator` |
| `year` | INTEGER | non | PK | Année projetée |
| `projected_value` | DOUBLE | oui | | Valeur prévue |
| `method` | VARCHAR | oui | | `naive`, `drift`, `linear`, `damped_linear` |
| `confidence` | DOUBLE | oui | | Champ hérité, NULL pour les nouvelles projections |
| `generated_at` | TIMESTAMP | oui | | Horodatage de génération |
| `lower_80`, `upper_80`, `lower_95`, `upper_95` | DOUBLE | oui | | Intervalles de prédiction |
| `mase` | DOUBLE | oui | | Erreur absolue moyenne mise à l'échelle |
| `n_backtest` | INTEGER | oui | | Nombre de folds de backtest (3) |
| `is_reliable` | BOOLEAN | oui (`false`) | | Projection publiable (seuil MASE, historique, lag) |
| `was_clipped` | BOOLEAN | oui (`false`) | | Valeur bornée par l'enveloppe de plausibilité |
| `base_year` | INTEGER | oui | | Dernière année d'observation de la série |
| `is_plausible` | BOOLEAN | oui (`true`) | | Enveloppe de plausibilité respectée |

---

## 3. Métriques de référence (état local au 19/12/2026)

| Métrique | Valeur |
|---|---|
| Pays | 54 |
| Indicateurs (`dim_indicator`) | 124 (96 WDI + 28 secondaires) |
| Dates | 95 |
| Faits | 168 937 |
| Faits non nuls | 168 937 |
| Faits imputés | 36 720 (21,74 %) — `knn` 36 403, `imf` 317 |
| Indicateurs avec faits non nuls | 124 |
| Indicateurs avec valeurs imputées | 110 |
| Projections | 23 485 (fiables 11 960 ; non fiables 11 525) |
| Projections fiables : indicateurs / pays | 100 / 54 |
| Années des faits | 1932–2026 |
| Années des projections | 2024–2031 (fiables 2025–2031) |
| Méthodes de projection | naive 8 950, drift 5 820, damped_linear 4 365, linear 4 350 |
| Score qualité global | **87,0** — complétude 77,9, validité 100, fraîcheur 82,4 (poids 35/35/30) |
| Dernier rapport qualité | `2026-12-19T15:54:52.656243+00:00` |

Sources secondaires publiées (`PUBLISHED_SECONDARY_INDICATORS`, 28 indicateurs / 9 sources) :

| Source | Nb | Codes |
|---|---|---|
| `imf` | 7 | `NGDP_RPCH`, `NGDPD`, `NGDPDPC`, `PCPIPCH`, `LUR`, `GGXWDG_NGDP`, `BCA_NGDPD` |
| `unicef` | 4 | `CME_MRY0T4`, `CME_MRY0`, `NT_SNT_ST_MOD`, `WS_PPL_W-SM` |
| `ilostat` | 4 | `UNE_DEAP_SEX_AGE_RT`, `EMP_TEMP_SEX_AGE_STE_NB`, `EAP_DWAP_SEX_AGE_RT`, `YTH_NEET_SEX_RT` |
| `who` | 4 | `WHOSIS_000001`, `MALARIA_EST_DEATHS`, `HIV_0000000001`, `GHED_CHE_GDP_SHA2011` |
| `comtrade` | 3 | `TOTAL_EXPORT`, `TOTAL_IMPORT`, `TRADE_BALANCE` |
| `itu` | 2 | `INT_USERS`, `BBD_SUB` |
| `unesco` | 2 | `LR_AG15T24`, `NER_1` |
| `faostat` | 1 | `FS` |
| `afdb` | 1 | `IATI_ACTIVITY_STARTS` |

Convention de `short_name` pour les sources secondaires : `secondary_short_name(source, code)` = `f"{source}_{code.lower().replace('-', '_')}"` (ex. `imf_ngdp_rpch`). Les `indicator_code` stockés sont `f"{SOURCE}_{code}"` (ex. `IMF_NGDP_RPCH`).

### Nuances de contrat vérifiées

- Les **prévisions IMF WEO** (`is_forecast=true`) sont stockées dans `fact_indicators` avec `is_imputed=true` et `imputation_method='imf'` (317 lignes). Elles sont donc comptées comme « imputées » dans les statistiques et exclues de la complétude « réellement observée ». C'est un choix de modélisation existant à ne pas modifier sans validation.
- Les indicateurs secondaires ne sont pas couverts par `DQ_THRESHOLDS` (seuils de validité définis pour les 96 WDI) ; la validité 100 porte donc sur les 96 WDI (96 entrées dans `dimensions.validity.details`).
- Les séries secondaires peuvent être très courtes : Comtrade = 132 faits par indicateur ; l'imputation peut donc représenter une part importante de certaines séries (à signaler dans les réponses analytiques).

---

## 4. Contrat des 6 fichiers JSON publiés

Écrits par `pipeline/export.py` dans `DASHBOARD_DATA_DIR` (ordre : `indicators.json`, `country_profiles.json`, `rankings.json`, `summary_stats.json`, `projections.json`, puis `quality_report.json`).

Le dépôt dashboard conserve en plus 3 fichiers qu'il possède (`africa.geojson`, `countries.json`, `map-data.json`) ; le workflow ETL les restaure après copie (`etl.yml`).

### 4.1 `indicators.json` (~24,8 Ko)

- **Type :** `dict[pole, list[Indicator]]` — 10 clés pôles, y compris pôles vides si besoin.
- **`Indicator` :** `{ "code": str, "short_name": str, "name": str, "unit": str, "source": str }`.
- `source` ∈ `worldbank`, `imf`, `unicef`, `ilostat`, `faostat`, `who`, `itu`, `unesco`, `comtrade`, `afdb`.
- Ne contient que les indicateurs ayant au moins une valeur non nulle.

### 4.2 `country_profiles.json` (~8,4 Mo)

- **Type :** `dict[iso3, CountryProfile]` — 54 clés.
- **`CountryProfile` :**
  - `name`, `iso3`, `iso2`, `region`, `income_level`, `capital_city`, `lat`, `lng` ;
  - `latest` : `dict[short_name, float]` (dernière valeur non nulle, imputée comprise) ;
  - `latest_is_imputed` : `dict[short_name, bool]` ;
  - `trends` : `dict[short_name, list[...]]` (séries de tendance).

### 4.3 `rankings.json` (~772 Ko)

- **Type :** `dict[short_name, list[RankRow]]` — 124 clés (tous les indicateurs publiés).
- **`RankRow` :** `{ "rank": int, "country": str, "iso3": str, "value": float, "year": int, "is_imputed": bool, "imputation_method": str|null }`.
- Classement par valeur décroissante sur la dernière année disponible par pays.

### 4.4 `summary_stats.json` (~44 Ko)

- **Type :** `dict[short_name, SummaryStats]`.
- **`SummaryStats` :** `{ "name", "category", "unit", "avg", "min", "max", "median", "countries", "observed_count", "imputed_count", "observed_pct_latest", "imputed_pct_latest" }`.
- Statistiques de la dernière coupe transversale, avec comptage observé/imputé.

### 4.5 `projections.json` (~4,1 Mo)

- **Type :** `dict[iso3, dict[short_name, list[ProjectionRow]]]` — 54 pays.
- **`ProjectionRow` :** `{ "year": int, "value": float, "method": str, "confidence": null|float, "mase": float, "n_backtest": int, "is_reliable": bool, "is_plausible": bool, "was_clipped": bool, "base_year": int }`.
- Les intervalles (`lower_80`, etc.) ne sont **pas** exportés dans ce fichier (disponibles via l'API `/projections/{indicator}`).
- Le fichier contient aussi les projections non fiables (drapeau `is_reliable`), à filtrer côté consommateur.

### 4.6 `quality_report.json` (~139 Ko)

- **Type :** `dict` avec :
  - `last_run` (ISO 8601 UTC), `overall_score` (float), `total_records`, `non_null_records`, `countries_covered`, `indicators_checked`, `year_range` (`"1932-2026"`) ;
  - `dimensions` : `completeness` (score + `details` 124 entrées : `indicator`, `name`, `total_records`, `non_null`, `completeness_pct`, `status`), `validity` (score + `details` 96 entrées : `indicator`, `name`, `total_checked`, `valid`, `invalid`, `valid_pct`, `range`, `status`), `freshness` (score, `reference_year`, `details` 124 entrées incluant `latest_year`, `countries_with_data`, `latest_observed_year`, `countries_with_observation`, `countries_without_observation`, `coverage_pct`, `median_latest_observed_year`, `median_lag_years`, `countries_by_status`, `score`, `status`) ;
  - `imputation` : `{ "non_null_records", "imputed_records", "observed_records", "imputed_pct", "by_method": { "knn": 36403, "imf": 317 } }`.
- Les champs `by_country` sont **retirés** avant export (`without_country_details`).
- `quality_report.json` est lu par `GET /health` (`last_quality_score`, `last_quality_run`) et par l'outil agent `get_data_quality`. Depuis le correctif `34bc2c6`, `python -m pipeline.main export` exécute `run_quality()` avant l'export.

---

## 5. Sémantique des statuts (règle absolue de restitution)

| Statut | Origine | Signification | Champs |
|---|---|---|---|
| Observation officielle | Source (WB, IMF, …) | Valeur publiée par la source | `fact_indicators.is_imputed = false` ; API `nature: "observée"` |
| Valeur imputée | `pipeline/imputation.py` (KNN par pôle, replis `time_interp`, `mean_fallback`) ou prévision IMF | Valeur non observée, estimée | `is_imputed = true`, `imputation_method` |
| Projection | `pipeline/projection.py` (naive, drift, linear, damped_linear) | Prévision ML à 5 ans, distincte d'une observation | table `projections`, `is_reliable`, intervalles |

Toute réponse (API, agent, dashboard) doit distinguer ces trois statuts. L'API `/projections/{indicator}` accepte `reliable_only` ; l'outil agent `get_projections` filtre déjà `is_reliable = TRUE`.

---

## 6. Contrat d'API exposé (vue contractuelle)

| Route | Réponse | Remarques |
|---|---|---|
| `GET /health` | `HealthStatus` (`status`, `database`, `total_facts`, `total_imputed`, `total_projections`, `total_reliable_projections`, `llm_provider?`, `llm_configured`, `llm_model?`, `last_quality_score?`, `last_quality_run?`) | `llm_provider`/`llm_model` divulgués seulement avec clé API valide |
| `GET /indicators` | `dict[pole, list[IndicatorOut]]` ; `IndicatorOut` : `code`, `name`, `category`, `unit`, `short_name`, `source` | Filtre `?pole=` |
| `GET /countries` | `list[CountryOut]` | Filtre `?region=` |
| `GET /data/{indicator_code}` | `list[DataPoint]` (`country_iso3`, `country_name`, `year`, `value`, `is_imputed`, `imputation_method`) | `country` répétable (≤ 54), `year_from`, `year_to`, `include_imputed` ; accepte code ou `short_name` |
| `GET /projections/{indicator_code}` | `list[ProjectionPoint]` (dont `lower_80/upper_80/lower_95/upper_95`, `mase`, `n_backtest`, `is_reliable`, `is_plausible`, `was_clipped`, `base_year`) | `reliable_only` ; `country` répétable (≤ 54) |
| `GET /export/{indicator_code}` | CSV, XLSX, DTA, SAV, Parquet | `scope=all|observed` ; quotas 20/min ; cellules CSV neutralisées |
| `GET /export/bundle` | multi-indicateurs ≤ 96 | `indicators` requis ; quotas 6/min·40/h |
| `GET /v1/meta` | métadonnées marketplace (couverture, endpoints) | — |
| `GET /v1/countries/{iso3}/intelligence` | `CountryIntelligenceOut` (scores, coverage, headline, ranks, projections) | ISO3 `^[A-Za-z]{3}$` ; 404 si inconnu |
| `POST /v1/copilot/ask` | `CopilotResponse` (`answer`, `citations`, `tools_used`, `intent`, `mode`) | Déterministe, sans LLM ; 20/min |
| `POST /agent/chat` | `ChatResponse` (`reply`, `tool_calls`, `citations`, `charts`) | LLM + 18 outils ; garde d'origine ; 6/min·40/h |
| `POST /agent/chat/stream` | SSE `delta` / `tool` / `done` / `error` | `done` contient `citations`, `tool_calls`, `charts` |

Dérive constatée : `README.md` documente `GET /indicators/{code}` (détail d'un indicateur) qui **n'existe pas** dans `api/routes/indicators.py` (404 vérifié). À corriger dans la doc ou à implémenter.

---

## 7. Protocole de modification (non négociable)

Toute évolution touchant au pipeline ou au contrat doit suivre :

1. Identifier les composants consommateurs (`api/routes/*`, `api/agent_tools.py`, `api/intelligence.py`, `api/copilot.py`, dashboard, exports) et les tests concernés.
2. Documenter la modification, l'alternative non intrusive, les risques de régression, et demander validation avant de modifier `ingest/`, `pipeline/`, `transform/`, `orchestration/` ou les formats JSON.
3. Ne jamais renommer table/colonne, changer une unité, une clé pays, un identifiant d'indicateur ou un format JSON silencieusement.
4. Ajouter ou adapter un test de non-régression **avant** le changement (tests existants de référence : `test_config.py`, `test_pipeline.py`, `test_load.py`, `test_export.py`, `test_quality.py`, `test_multi_source.py`, `test_api.py`).
5. Vérifier `ruff check .` et `pytest -q` (baseline : 228 passed, 1 skipped).
6. Toute migration doit être additive et non destructive (pas de `DROP`, pas de suppression de colonne).

### Risques de régression prioritaires

| Zone | Risque | Filet actuel |
|---|---|---|
| `pipeline/export.py` | Suppression/renommage d'un champ JSON consommé par le dashboard | `test_export.py` (7 tests) — ne couvre pas tous les champs |
| `pipeline/load.py` | Perte d'historique d'un indicateur non rechargé | `test_load.py` (4 tests) |
| `pipeline/imputation.py` | Écrasement de valeurs réelles / invention hors fenêtre active | `test_imputation.py` (8 tests) |
| `pipeline/projection.py` | Projection non fiable publiée / non-idempotence | `test_projection.py` (13) + `test_plausibility.py` (11) |
| `api/sql_guard.py` | Lecture de fichiers, écriture impossible (read_only) | `test_sql_guard.py` (7 tests) — **manque le cas S-01** |
| `api/agent_tools.py` | Rupture des noms/args d'outils attendus par le LLM | `test_agent_tools.py` (19 tests) |
| CI `etl.yml` | Publication partielle si un export échoue | `_ensure_catalog_complete` ; export non atomique (S-08) |
