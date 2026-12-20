# Phase 10 — Rapport de benchmark (déterministe)

- **Version du corpus** : `1.0.0`
- **Mode** : `deterministic` (sans appel LLM)
- **Questions évaluées** : **122** (FR : 69, EN : 53)
- **Score global** : **122/122 (100.00 %)** — cible ≥ 95 % → **OK**
- **Durée totale** : 4.913 s

## Détail par catégorie

| Catégorie | Réussites | Total | Exactitude | Latence moy. (ms) |
|---|---:|---:|---:|---:|
| `ambiguities` | 3 | 3 | 100.0 % | 51.76 |
| `comparisons` | 5 | 5 | 100.0 % | 45.54 |
| `correlation` | 4 | 4 | 100.0 % | 78.51 |
| `country_aliases` | 30 | 30 | 100.0 % | 6.26 |
| `growth` | 4 | 4 | 100.0 % | 36.24 |
| `indicator_synonyms` | 28 | 28 | 100.0 % | 58.26 |
| `out_of_scope` | 6 | 6 | 100.0 % | 179.83 |
| `outliers` | 3 | 3 | 100.0 % | 30.25 |
| `projections` | 4 | 4 | 100.0 % | 30.06 |
| `quality_coverage` | 9 | 9 | 100.0 % | 40.27 |
| `rankings` | 5 | 5 | 100.0 % | 26.56 |
| `regional_aggregations` | 5 | 5 | 100.0 % | 34.84 |
| `sql_direct` | 8 | 8 | 100.0 % | 32.40 |
| `sql_security` | 8 | 8 | 100.0 % | 1.29 |

## Échecs détaillés

Aucun échec.

## Volet LLM réel

Non exécuté dans cet environnement (aucune clé `GEMINI_API_KEY` / `GROQ_API_KEY` configurée).
Pour lancer le volet LLM réel :

```bash
python scripts/benchmark.py --mode llm --limit 25
```
