# Phase 6 — Visualization Engine (specifications validées, prêtes pour le rendu)

## Ce qui a changé

- Nouveau paquet `visualization/` (Python pur, sans nouvelle dépendance) :
  - `visualization/spec.py` : schéma Pydantic strict et **versionné**
    (`schema_version: "1"`) pour les **12 types** : `line`, `area`, `bar`
    (verticale/horizontale), `stacked_bar`, `scatter`, `bubble`, `heatmap`,
    `treemap`, `radar`, `choropleth`, `kpi`, `table`.
  - `visualization/builders.py` : constructeurs purs (sans base de données)
    pour chaque type, qui valident toujours la spec produite ; couleurs issues
    des palettes, jamais du modèle.
  - `visualization/palette.py` : palettes accessibles `light`/`dark` (8 séries,
    contraste texte ≥ 4,5:1, séries ≥ 3:1).
  - `visualization/format.py` : formats de nombres/unités FR/EN (séparateurs,
    pourcentages, périodes).
  - `visualization/export.py` : sérialisation de secours CSV/tableau pour tous
    les types, avec neutralisation des formules tableur (`=`, `+`, `-`, `@`,
    tabulation) dans les seules cellules texte.
  - `visualization/recommend.py` : recommandation déterministe du type selon la
    nature des données (`recommend_chart_kind`), utilisée par
    `make_chart(kind="auto")` (`recommend_from_arguments`).
  - `visualization/mutation.py` : mutations conversationnelles validées
    (`mutate_chart_spec`), parsing FR/EN déterministe et re-validation
    systématique de la spec résultante.
  - `visualization/__init__.py` : API publique du moteur.
- `api/agent_tools.py` : `make_chart` étendu aux 12 types (les appels
  `line`/`bar`/`scatter` existants restent compatibles) ; nouveaux arguments
  optionnels `orientation`, `indicator_size`, `locale`, `theme`, `base_chart`,
  `modification` ; `kind="auto"` accepté. Chaque résultat garde
  `chart` + `metadata` (unité, statut, imputation, avertissements) et expose la
  provenance (`indicator`, `countries`, `year*`, `top_n`, `order`,
  `value_scale`, `theme`) nécessaire aux mutations.
- `agent/schemas.py` : `ChartSpec`, `ChartSeries`, `ChartPoint` et
  `validate_chart_spec` délèguent désormais au schéma `visualization/`
  (le code d'erreur historique `invalid_chart_spec` est conservé pour le
  service agent et le SSE).
- `agent/prompts.py` : les prompts FR/EN mentionnent les types disponibles et
  la modification via `base_chart` + `modification`.
- `api/Dockerfile` : copie `visualization/` dans l'image.
- `README.md` : arborescence, liste réelle des 18 outils, garde-fous du moteur
  de visualisation, tests.
- Aucun changement du pipeline d'ingestion, du schéma DuckDB, des exports JSON
  du dashboard, des 18 noms d'outils ni des contrats REST existants.

## Règles de validation serveur

`validate_chart_spec` refuse notamment :

- tout champ inconnu (`extra="forbid"`) et tout type hors des 12 ;
- les données vides, séries de longueur différente des libellés, séries sans
  aucune valeur, libellés de séries dupliqués ;
- les nombres `NaN`/`inf`, les tailles de bulles manquantes ou négatives, les
  nœuds de treemap négatifs ou tous nuls ;
- les cellules de heatmap sans valeurs, les libellés d'axes manquants pour
  `scatter`/`bubble`/`heatmap`, les codes ISO3 invalides ou dupliqués en
  choroplèthe, les colonnes de tableau dupliquées ou lignes non conformes ;
- les libellés/axes tronqués sans `truncate_axes: true` explicite (règle
  anti-trompeur) et `y_min >= y_max` ;
- les chaînes exécutables (`<script>`, `javascript:`, `data:text/html`,
  attributs `on*=`, balises `iframe/object/embed/svg`) et les caractères de
  contrôle dans tous les textes, y compris les clés ;
- les provenances invalides (`countries` non ISO3/dupliqués, `year_from >
  year_to`, `value_scale <= 0`).

Les specs générées portent `schema_version: "1"`, l'unité, la source, le statut
(`observed`, `imputed`, `mixed`, `projected_reliable`, `unknown`) et la locale
(`fr`/`en`) quand elle est fournie.

## Comportement de `make_chart` par type

| Type | Source des données (DuckDB) |
|---|---|
| `line`, `area` | Série temporelle d'un indicateur pour 1 à 6 pays, années alignées |
| `bar` | Classement de pays (ou sous-ensemble explicite après mutation), verticale ou horizontale |
| `stacked_bar` | Un indicateur, pays en catégories, années en séries (même unité) |
| `scatter` | Corrélation deux indicateurs (même année), points pays |
| `bubble` | Corrélation deux indicateurs + indicateur de taille |
| `heatmap` | Un indicateur, pays × années |
| `treemap` | Répartition d'un indicateur entre pays (valeurs négatives refusées, message clair) |
| `radar` | Un indicateur comparé entre 3 à 8 pays (même unité) |
| `choropleth` | Un indicateur par pays (ISO3) pour une année ou la dernière disponible |
| `kpi` | Cartes par pays pour un indicateur, ou indicateurs phares d'un profil pays (unité par carte) |
| `table` | Tableau pays / ISO3 / année / valeur / statut, libellés FR ou EN |

## Mutations conversationnelles

`make_chart(base_chart=..., modification=...)` ou `mutate_chart_spec` :

- `ajoute le Ghana` / `add Ghana` / `retire le Ghana` / `remove Ghana` :
  reconstruction des données via le warehouse, puis re-validation ; bornes de
  pays (6 pour line/area, 8 pour radar, 54 sinon), refus des doublons/absents ;
- `en histogramme`, `en barres horizontales`, `en courbe`, `en aire`, etc. :
  changement de type/orientation ; un type incompatible avec les données
  existantes est refusé par la validation ;
- `en milliards`, `en millions`, `en milliers` / `in billions`, `in millions` :
  division des valeurs, unité et `value_scale` mis à jour ; refus pour les
  pourcentages et les types non scalables ; un ajout de pays après mise à
  l'échelle conserve l'échelle ;
- `tri croissant` / `tri décroissant` : tri des barres (et barres empilées) ;
- `en camembert` est explicitement refusé (type hors spec), avec orientation
  vers les types pris en charge ;
- toute spec modifiée passe à nouveau par `validate_chart_spec` (aucun script,
  aucune sortie de schéma).

## Limites et hors périmètre

- Pas encore de composant frontend, de rendu ECharts/MapLibre ni d'export
  PNG/SVG : c'est le périmètre de la Phase 7. La spec est conçue pour être
  consommée directement (labels/séries/points/cellules/régions/kpis/colonnes).
- Pas de régénération des JSON du dashboard ; aucun fichier du dashboard touché.
- Les tests n'appellent aucun LLM et n'utilisent pas le warehouse réel ; un
  smoke test manuel en lecture seule sur `data/warehouse.duckdb` (124
  indicateurs, 54 pays) a vérifié les 12 types et les mutations principales.
- `make_chart` conserve 18 outils au total ; seuls des arguments optionnels ont
  été ajoutés.

## Vérifications

- `py -m ruff check .` → `All checks passed!`
- `py -m pytest -q` → **510 passed, 2 skipped**, 7 warnings (dépréciations
  tierces ; skips = Dagster préexistant + test LLM live sans clé).
- Nouveaux tests : `tests/test_visualization.py` (67 tests) — 12 specs
  valides/listées, cas invalides par type, anti-JS, axes, statuts/unités,
  palettes contrastées, formats FR/EN, exports CSV/tableau pour chaque type,
  recommandation, mutations FR/EN (parsing, échelle, tri, ajout/retrait via
  rebuild, refus), `make_chart` sur les 12 types, erreurs métier, mutations
  conversationnelles, schéma d'outil.
- Tests existants `make_chart_*`, agent, API et analytics inchangés et verts.
- Aucun commit, aucun push, aucun déploiement.
