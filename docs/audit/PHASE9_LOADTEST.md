# Phase 9 — Rapport de test de charge

Date : 2026-12-20
Outil : `scripts/loadtest.py` (mode embarqué `httpx.ASGITransport`, fournisseur LLM simulé, base réelle locale `data/warehouse.duckdb` ~13,4 Mo, cache par version actif `API_CACHE_TTL_SECONDS=60`, `DAILY_TOKEN_BUDGET=0`, `RATE_LIMIT_DEFAULT=100000/minute`, IP virtuelles distinctes via `X-Forwarded-For`).

## Seuils indicatifs (mono-instance locale)

| Scénario | Route | Seuil p95 | Taux d'erreur max |
|---|---|---:|---:|
| `cached_read` | `GET /data/NY.GDP.MKTP.CD` (cache chaud) | 150 ms | 1 % |
| `export_csv` | `GET /export/NY.GDP.MKTP.CD?format=csv` | 1 000 ms | 1 % |
| `agent_mocked` | `POST /agent/chat` (LLM mocké) | 500 ms | 1 % |
| `sse_first_event` | `POST /agent/chat/stream` (1er événement `data:`) | 500 ms | 1 % |

## Résultats — charge nominale (`--requests 10 --concurrency 1`)

| Scénario | RPS | p50 ms | p95 ms | p99 ms | Err % | Seuil p95 | Statut |
|---|---:|---:|---:|---:|---:|---:|---|
| `cached_read` | 207,64 | 4,39 | 6,54 | 6,54 | 0,00 % | 150 ms | **OK** |
| `export_csv` | 21,67 | 43,66 | 65,20 | 65,20 | 0,00 % | 1 000 ms | **OK** |
| `agent_mocked` | 6,20 | 157,39 | 209,79 | 209,79 | 0,00 % | 500 ms | **OK** |
| `sse_first_event` | 6,42 | 155,11 | 161,32 | 161,32 | 0,00 % | 500 ms | **OK** |

## Résultats — concurrence (`--requests 40 --concurrency 8`)

| Scénario | RPS | p50 ms | p95 ms | p99 ms | Err % | Seuil p95 | Statut |
|---|---:|---:|---:|---:|---:|---:|---|
| `cached_read` | 121,09 | 64,48 | 82,86 | 91,54 | 0,00 % | 150 ms | **OK** |
| `export_csv` | 45,87 | 164,89 | 194,15 | 207,49 | 0,00 % | 1 000 ms | **OK** |
| `agent_mocked` | 7,78 | 962,56 | 1 218,10 | 1 232,88 | 0,00 % | 500 ms | **FAIL** |
| `sse_first_event` | 7,61 | 961,48 | 1 184,68 | 1 332,98 | 0,00 % | 500 ms | **FAIL** |

Code de sortie : `1` pour `--concurrency 8` (seuils p95 dépassés sur les deux scénarios agent).

## Analyse

- **Zéro erreur (0,00 %)** sur les 4 scénarios, à concurrence 1 comme à concurrence 8.
- **Lectures cachées** : très rapides (p95 6,54 ms séquentiel, 82,86 ms à concurrence 8). Le hit de cache n'ouvre pas DuckDB grâce à `LazyConnection`.
- **Exports CSV** : p95 194,15 ms à concurrence 8, très largement sous le seuil de 1 000 ms.
- **Agent / SSE** : coût unitaire ~155 ms à concurrence 1 (résolution sémantique, ouverture lecture seule DuckDB et construction du contexte schéma SQL avant le premier appel LLM). À concurrence 8 dans un seul processus Python, les 8 requêtes se mettent en file (8 × ~155 ms ≈ 1,2 s). Ce test n'inclut pas la latence réelle d'un fournisseur LLM (typiquement 0,5 à 5 s).
- **Piste d'amélioration hors Phase 9** : mettre en cache le contexte de schéma SQL (`sql_schema_context` statique) par version de snapshot pour abaisser la latence de base de l'agent.

## Reproduire

```bash
python scripts/loadtest.py --requests 10 --concurrency 1
python scripts/loadtest.py --requests 40 --concurrency 8
# Contre un serveur démarré :
python scripts/loadtest.py --base-url http://127.0.0.1:8000 --requests 20 --concurrency 4
```

## Limites

- Benchmark exécuté en mode embarqué ASGI (sans surcharge réseau TCP/TLS ni proxy nginx).
- Fournisseur LLM simulé : la latence, le streaming et les erreurs réseau de Gemini/Groq ne sont pas mesurés ici.
- Mono-instance, sur poste Windows de développement (non représentatif d'un conteneur Render gratuit).
