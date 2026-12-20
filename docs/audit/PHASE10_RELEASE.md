# Phase 10 — Recette de release (`v1.0.0`)

- **Date :** 2026-12-20
- **Version :** `1.0.0` (définie dans `pyproject.toml`)
- **Corpus de référence :** `benchmarks/corpus.json` (`1.0.0`, 122 questions FR/EN)
- **Baseline de benchmark :** `benchmarks/baseline_v1.0.0.json`

---

## 1. Critères de sortie (Phase 10)

| Critère | Cible | Résultat | Statut |
|---|---|---|---|
| Corpus bilingue versionné | ≥ 100 questions FR/EN, toutes catégories | 122 questions, 14 catégories | **OK** |
| Benchmark déterministe (sans LLM) | ≥ 95 % | **122/122 (100,00 %)** en 4,91 s | **OK** |
| Sécurité SQL (S-01, DDL/DML, comments, multi-stmt) | 100 % rejetés | **8/8 (100,0 %)** | **OK** |
| Lint backend (`ruff check .`) | 0 erreur | `All checks passed!` | **OK** |
| Suite backend (`pytest -q`) | 0 échec | **558 passed, 2 skipped** (dont `test_benchmark.py` et `test_docs_sync.py`) | **OK** |
| Tests frontend (`vitest run`) + accessibilité `axe-core` | 100 % verts, 0 violation | **52/52 passed**, 0 violation `axe` | **OK** |
| Build production frontend (`tsc --noEmit && vite build`) | Succès | Built in 1,52 s | **OK** |
| E2E Playwright (FR journey, thèmes, erreurs, mobile) | 4/4 verts | **4/4 passed** | **OK** |
| Documentation finale & changelog | Présents et synchronisés | `CHANGELOG.md`, `PHASE10_BENCHMARK.md`, `PHASE10_RELEASE.md` | **OK** |
| Volet LLM réel (`--mode llm` / `test_llm_live.py`) | Optionnel hors CI (clé requise) | Non exécuté localement (aucune clé `GEMINI_API_KEY` / `GROQ_API_KEY`) | **Reporté (hors CI)** |

---

## 2. Reproduire la recette

```bash
# Benchmark déterministe (bloquant ≥ 95 %)
python scripts/benchmark.py --min-score 0.95

# Comparaison de régression contre la baseline v1.0.0
python scripts/benchmark.py --baseline benchmarks/baseline_v1.0.0.json --markdown docs/audit/PHASE10_BENCHMARK.md

# Lint & tests backend (incluant test_benchmark.py et test_docs_sync.py)
ruff check .
python -m pytest -q

# Frontend (tests unitaires + a11y + build + E2E)
cd frontend
npm test
npm run build
npm run test:e2e

# Volet LLM réel (quand GEMINI_API_KEY ou GROQ_API_KEY est configurée)
python scripts/benchmark.py --mode llm --limit 25
```

---

## 3. Limites connues au gel `v1.0.0`

- **Volet LLM réel non exécuté dans cet environnement** : aucune clé `GEMINI_API_KEY` ou `GROQ_API_KEY` n'est présente localement. Le script `scripts/benchmark.py --mode llm` et `tests/test_llm_live.py` sont prêts pour une exécution dédiée avec clé.
- **`data/warehouse.duckdb` non versionné dans Git** : `tests/test_benchmark.py` valide systématiquement le schéma et la couverture du corpus en CI, et exécute l'évaluation complète dès que le fichier DuckDB est présent.
- **Redis & `pip-audit` locaux** : Redis n'est pas installé en local (repli mémoire mono-instance actif) ; `pip-audit` est exécuté par le job CI `security`.
