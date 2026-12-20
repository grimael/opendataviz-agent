# Phase 4 — Analytics Engine déterministe

## Ce qui a changé

- Nouveau paquet `analytics/` (pur Python, sans appel LLM, sans NumPy/SciPy) :
  - `analytics/formulas.py` : formules pures — croissance (CAGR, variation
    absolue/relative, `growth_from_points`), agrégats (moyenne, médiane, somme,
    min, max, `aggregate_summary`), z-scores/outliers, force de corrélation,
    moyenne mobile, qualité de série (années manquantes, valeurs imputées),
    garde-fou d'unités (`require_compatible_units`, `UnitCompatibilityError`,
    `InvalidAggregationError`), normalisation des agrégations FR/EN.
  - `analytics/metadata.py` : `build_metadata` / `merge_metadata` — bloc de
    métadonnées standard (`unit`, `status`, `imputation_rate`,
    `imputed_values`, `total_values`, `series_incomplete`, `warnings`,
    `missing_years`, `units`).
  - `analytics/scores.py` : `percentile_rank`, `build_scores`, `make_rank`,
    `LatestValue`, `HEADLINE_INDICATORS`, `SCORE_DEFINITIONS`,
    `COMPONENT_LABELS` (calculs auparavant dans `api/intelligence.py`).
  - `analytics/__init__.py` : API publique du paquet.
- `api/agent_tools.py` : les outils délèguent les calculs à `analytics/` et
  attachent les métadonnées (`metadata` + `warnings` au niveau racine) via
  `_attach_metadata`. Les **18 noms d'outils, signatures et clés existantes
  sont conservés** (ajouts purement additifs : `metadata`, `warnings`,
  `unit` dans les blocs `indicator`, `nature`/`is_imputed` déjà présents).
  Outils concernés : `get_indicator_timeseries`, `get_indicator_ranking`,
  `get_projections`, `get_country_profile`, `compare_countries`,
  `get_indicator_growth`, `get_regional_aggregate`, `get_correlation`,
  `get_outliers`, `get_top_movers`, `get_coverage` (3 modes),
  `get_country_intelligence_tool`, `make_chart` (line/bar/scatter).
- `api/intelligence.py` : réexporte les symboles historiques depuis
  `analytics.scores`, ajoute `metadata` au payload
  `compute_country_intelligence` (endpoint `/v1/countries/{iso3}/intelligence`).
- `api/Dockerfile` : copie `analytics/` dans l'image (comme `semantic/`).
- Aucun changement de schéma DuckDB, aucun changement du pipeline
  d'ingestion/imputation/projection, aucun nouvel appel LLM, aucune nouvelle
  dépendance.

## Métadonnées standard

Chaque résultat **réussi** contient `metadata` (et `warnings` à la racine si la
liste n'est pas vide) :

| Clé | Valeur |
| --- | --- |
| `unit` | unité de l'indicateur (`US$`, `%`, `habitants`…), `None` pour les résultats multi-indicateurs |
| `units` | dict des unités par indicateur quand plusieurs indicateurs cohabitent (`units` de `get_correlation`, `get_coverage(country, pole)`) |
| `status` | `observed`, `imputed`, `mixed`, `projected_reliable` ou `unknown` (aucune valeur) |
| `imputation_rate` | part des valeurs imputées parmi les valeurs effectivement utilisées (arrondie 4 décimales) |
| `imputed_values` / `total_values` | compteurs |
| `series_incomplete` | `True` si année manquante, pays absent ou pays sans assez de points |
| `missing_years` | `{série: [années manquantes]}` (si présent) |
| `warnings` | messages métier (taux d'imputation, série incomplète, unités, causalité, projections fiables) |

Les résultats en **erreur** conservent le contrat existant
`{"error": "..."}` (pas de métadonnées), afin de ne pas casser les appelants
et les tests.

## Règles métier transverses

1. **Séries incomplètes** : détection des années manquantes (grille de la
   période ou fenêtre d'années) dans `get_indicator_timeseries`,
   `get_indicator_growth`, `get_top_movers` (les trous intermédiaires sont
   signalés sans exclure le pays ; seuls les points de début/fin absents
   excluent le pays), `compare_countries` (pays demandé sans valeur).
2. **Taux d'imputation** : `imputation_rate` + avertissement explicite
   (« Les valeurs imputées ne sont pas des observations directes »).
3. **Distinction observée / imputée / projetée** : `nature` = `observée` /
   `imputée` / `projetée fiable` ; le statut agrégé distingue `observed`,
   `imputed`, `mixed` et `projected_reliable`.
4. **Unités** : `unit` est présent dans chaque bloc `indicator`, dans
   `headline_indicators`, chaque ligne de `get_coverage`, les rangs de
   `get_country_intelligence_tool` et les points de `compute_country_intelligence`.
   Les résultats multi-indicateurs portent `units` et un avertissement
   « ne pas additionner des unités différentes ».
5. **Refus d'addition d'unités incompatibles** : `require_compatible_units` et
   `aggregate_values(..., units=...)` lèvent `UnitCompatibilityError` pour toute
   somme/moyenne mêlant unités connues différentes ou unité inconnue + unité
   connue. `get_regional_aggregate` passe l'unité de l'indicateur au moteur ;
   comme chaque outil existant porte sur un seul indicateur, aucun outil actuel
   n'additionne deux unités différentes — le garde-fou est vérifié par tests et
   protège les futurs outils composites (Phase 5).
6. **Corrélation ≠ causalité** : `get_correlation` (et `make_chart` scatter qui
   hérite de ses métadonnées) ajoute l'avertissement
   « Corrélation n'implique pas causalité. » ; `interpretation` reste la force
   qualitative calculée par `correlation_strength`.
7. **Projections fiables uniquement** : la requête SQL de `get_projections` (et
   `load_reliable_projections`) filtre `is_reliable = TRUE` ; statut
   `projected_reliable` et avertissement dédié ; si aucune projection fiable
   n'existe, `projections: {}` avec `note`.

## Équivalence des résultats

- Les tests de référence existants (`tests/test_agent_tools.py`,
  `tests/test_intelligence.py`, `tests/test_api.py`) passent **sans
  modification** : valeurs numériques, clés et ordres inchangés pour les
  scénarios de référence.
- `tests/test_analytics.py` (26 tests) : formules pures, statuts et
  avertissements, intégration sur un warehouse en mémoire (5 pays, 2
  indicateurs, trou 2020, valeur imputée, projection fiable et non fiable),
  cas limites (mono-pays, pays sans données sur la période, projection non
  fiable seule, corrélation sans recouvrement, somme régionale).
- Sonde de fumée exécutée sur le warehouse local `data/warehouse.duckdb`
  (124 indicateurs, lecture seule) : 16 appels d'outils + `compute_country_intelligence`
  sans erreur, tous avec `metadata`.
- Limite honnête : aucune capture « avant/après » automatique n'a été conservée
  sur le warehouse réel (le refactoring a été couvert par les tests de
  référence et la sonde de fumée) ; un tel différentiel pourra être intégré au
  benchmark déterministe de la Phase 10.

## Vérifications

- `py -m ruff check .` → `All checks passed!`
- `py -m pytest -q` → **402 passed, 2 skipped**, 7 warnings (mêmes
  dépréciations tierces qu'en Phase 3 ; skips = Dagster préexistant + test LLM
  live opt-in).
- Aucun commit, aucun push, aucun déploiement.
