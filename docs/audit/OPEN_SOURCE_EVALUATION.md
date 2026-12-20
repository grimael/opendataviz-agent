# Évaluation open source — OpenDataViz Agent

- **Date :** 2026-12-19 — base `34bc2c6`
- **Méthode :** vérification des métadonnées publiques (GitHub API, PyPI, npm) pour licence, dernière activité et version ; revue de l'adéquation fonctionnelle aux exigences de l'agent.
- **Limites :** aucune installation ni test d'intégration de ces projets n'a été réalisé en Phase 0. Les versions citées sont celles observées le 2026-12-19 ; elles doivent être re-vérifiées au moment de l'intégration (Phase 2/3/6/7). La mention « dernier push » est celle rapportée par GitHub API à cette date.

---

## 1. Grille d'évaluation

| Critère | Poids |
|---|---|
| Licence compatible avec une plateforme ouverte (MIT/Apache-2.0/BSD) | Éliminatoire si non compatible |
| Activité / maintenabilité (commits récents, releases, bus factor communautaire) | Élevé |
| Adéquation fonctionnelle aux exigences (Text-to-SQL, LLM Gemini, graphiques, cartes, observabilité) | Élevé |
| Coût d'intégration et interopérabilité Python/TS | Moyen |
| Sécurité et périmètre de données (auto-hébergement possible, pas d'envoi de données à un tiers) | Élevé |
| Réutilisation vs réécriture (éviter la sur-ingénierie) | Moyen |

---

## 2. Synthèse

| Projet | Rôle visé | Licence | Version / activité (2026-12-19) | Verdict recommandé |
|---|---|---|---|---|
| **LangGraph** | Orchestration de l'agent (déjà utilisé) | MIT | 1.2.24 épinglé (1.3.5 disponible sur PyPI) | **Réutiliser** (déjà en place) |
| **SQLGlot** | Parseur/transpileur SQL pour le garde-fou AST | MIT | 30.41.0, très actif | **Adopter** (Phase 3) |
| **google-genai** | SDK officiel Gemini | Apache-2.0 | 3.12.0, actif ; nécessite Python ≥ 3.11 | **Adopter** (Phase 2) |
| **openai** (SDK) | Accès Groq compatible OpenAI (déjà utilisé) | Apache-2.0 | 3.74.1 ; local 3.14.1 | **Conserver** pour Groq uniquement |
| **Apache ECharts** | Moteur de visualisation frontend | Apache-2.0 | 6.1.0, actif | **Adopter** (Phase 6/7) |
| **MapLibre GL JS** | Cartographie/choroplèthe | BSD-3-Clause | 6.23.0, actif | **Adopter** (Phase 6/7, optionnel selon périmètre) |
| **DB-GPT** | Plateforme agent/data type « chatbi » | MIT | Actif, ~20k ★ | **Ne pas adopter** comme socle (référence d'architecture seulement) |
| **Vanna** | Text-to-SQL RAG | MIT | **Archivé** (fév. 2026) | **Écarter** |
| **Dataherald** | Text-to-SQL API | Apache-2.0 | Dernier push juillet 2024 (peu actif) | **Écarter** |
| **Langfuse** | Observabilité LLM | GitHub API : `NOASSERTION` (à clarifier) | 5.3.0, actif | **Évaluer plus tard** (Phase 9), sous réserve de licence et d'auto-hébergement |

---

## 3. Fiches détaillées

### 3.1 LangGraph — orchestrateur d'agent

- **Usage actuel :** `api/copilot.py` (graphe déterministe `/v1/copilot/ask`) et `langgraph==1.2.24` épinglé dans `requirements.txt` / `requirements-agent.txt`.
- **Licence :** MIT.
- **Activité :** projet actif ; version PyPI observée 1.3.5, épinglée localement en 1.2.24.
- **Adéquation :** déjà en production dans le dépôt ; adapté aux graphes d'états, outillage et streaming.
- **Décision :** conserver et étendre à l'orchestration agent (Phase 5) sans changement de version non validé. Mettre à jour la version épinglée uniquement avec tests de non-régression du copilote.

### 3.2 SQLGlot — analyse syntaxique SQL

- **Rôle :** remplacer le garde-fou regex de `api/sql_guard.py` par une validation AST (dialecte `duckdb`) avec liste blanche stricte (tables, fonctions, expressions).
- **Licence :** MIT.
- **Activité :** 30.41.0, très actif.
- **Adéquation :** cible exacte du besoin Text-to-SQL robuste (Phase 3) ; capable de parser les constructions DuckDB (`QUALIFY`, `FILTER`, CTE, `WITH RECURSIVE`) que la liste noire actuelle rejette à tort.
- **Coût d'intégration :** faible à moyen (dépendance Python pure ; construire la liste blanche d'expressions et de fonctions, tests de non-régression sur les 18 outils et les requêtes documentées).
- **Risques :** différences de parsing entre versions ; épingler une version et ajouter des tests de corpus SQL. Un parseur AST valide la syntaxe mais **ne remplace pas** la défense en profondeur (connexion read-only, restriction d'accès externe DuckDB).
- **Décision :** **adopter** en Phase 3.

### 3.3 google-genai — SDK officiel Gemini

- **Rôle :** implémenter le fournisseur Gemini officiel demandé (`GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_FALLBACK_MODEL`, retries/429/timeouts, streaming, usage tokens).
- **Licence :** Apache-2.0.
- **Activité :** 3.12.0 sur PyPI, actif ; nécessite Python ≥ 3.11 (compatible avec `requires-python >=3.12` du projet et Python 3.12 en CI/Docker ; non testé ici en local Python 3.14.7 — à vérifier à l'installation).
- **Adéquation :** c'est le SDK demandé ; fonction calling, streaming et comptage d'usage natifs.
- **Coût d'intégration :** moyen (créer l'interface `LLMProvider`, l'adaptateur Gemini, les tests mockés, la gestion d'erreurs et de fallback).
- **Risque principal :** identifiants de modèle (`gemini-3.6-flash` actuellement en dur dans `api/llm.py`) non vérifiés sans clé ; valider via `GEMINI_MODEL`/`GEMINI_FALLBACK_MODEL` et un test réel hors CI.
- **Décision :** **adopter** en Phase 2 ; conserver `openai` SDK pour Groq.

### 3.4 Apache ECharts — moteur de graphiques frontend

- **Rôle :** rendu des spécifications `line`, `bar`, `scatter` existantes et des types cibles (area, stacked, horizontal, bubble, heatmap, treemap, radar, etc.), export PNG/SVG, événements d'interaction.
- **Licence :** Apache-2.0.
- **Activité :** 6.1.0 sur npm, actif.
- **Adéquation :** couvre l'ensemble des types requis et le rendu SVG/Canvas, thèmes clair/sombre, interactions, responsive ; pas de JS généré par LLM (spécification JSON validée → option ECharts construite par le frontend).
- **Coût d'intégration :** faible à moyen côté frontend (Phase 7) ; zéro impact sur le pipeline.
- **Décision :** **adopter**.

### 3.5 MapLibre GL JS — cartographie

- **Rôle :** choroplèthe et carte interactive des 54 pays africains si la vue carte est confirmée.
- **Licence :** BSD-3-Clause.
- **Activité :** 6.23.0 sur npm, actif.
- **Adéquation :** alternative ouverte à Mapbox GL, compatible avec un GeoJSON local de l'Afrique (le dépôt dashboard possède déjà `africa.geojson`).
- **Coût d'intégration :** moyen (fonds de carte/tuiles à décider : tuiles ouvertes ou GeoJSON embarqué sans tuiles externes, pour éviter une dépendance réseau).
- **Décision :** **adopter de façon optionnelle** en Phase 6/7, sur décision explicite d'inclure la carte dans le périmètre minimal.

### 3.6 DB-GPT — plateforme agent data open source

- **Constat :** MIT, actif (~20k ★).
- **Analyse :** plateforme complète (multi-modèles, agents, RAG, Text-to-SQL, UI) qui **remplacerait** une grande partie de l'architecture existante (FastAPI, outils, copilote) et imposerait sa propre stack et ses conventions. Le besoin est ciblé : agent ancré sur un warehouse DuckDB spécifique, avec contrat de données et exigences UX propres.
- **Coût d'intégration :** élevé ; risque fort de régression et de dette.
- **Décision :** **ne pas adopter** comme socle ; s'inspirer éventuellement de son architecture d'agents/RAG si besoin documenté.

### 3.7 Vanna — Text-to-SQL (RAG)

- **Constat :** MIT, mais dépôt **archivé** en février 2026.
- **Analyse :** adopter un composant archivé serait un risque de sécurité et de maintenance ; l'approche RAG Text-to-SQL n'est pas nécessaire pour 5 tables et 124 indicateurs.
- **Décision :** **écarter**.

### 3.8 Dataherald — Text-to-SQL API

- **Constat :** Apache-2.0, dernier push juillet 2024.
- **Analyse :** projet peu actif, orienté API Text-to-SQL générique avec sa propre stack ; requiert des composants supplémentaires (base vectorielle, moteur SQL) sans bénéfice mesurable par rapport à SQLGlot + couche sémantique interne.
- **Décision :** **écarter**.

### 3.9 Langfuse — observabilité LLM

- **Constat :** actif (5.3.0), licence signalée `NOASSERTION` par l'API GitHub → **à clarifier** (fichier LICENSE et conditions d'auto-hébergement/entreprise) avant toute adoption.
- **Analyse :** utile pour tracing des appels LLM, coût/tokens, évaluations (Phase 9). Non nécessaire au démarrage : des logs structurés + compteurs de tokens suffisent d'abord.
- **Décision :** **évaluer en Phase 9** ; ne rien intégrer sans clarification de licence et décision d'hébergement (l'auto-hébergement évite d'envoyer des données à un tiers).

### 3.10 openai (SDK Python) — déjà présent

- **Constat :** Apache-2.0 ; 3.74.1 sur PyPI, 3.14.1 installé localement.
- **Usage :** accès à l'endpoint Groq compatible OpenAI ; aujourd'hui aussi utilisé pour Gemini (à remplacer par `google-genai` en Phase 2).
- **Décision :** **conserver** pour Groq ; ne pas étendre l'usage Gemini.

---

## 4. Ce que l'on ne réutilise pas (et pourquoi)

| Option | Raison |
|---|---|
| Socle « chatbi » complet (DB-GPT, Dataherald, Vanna) | Dépôts inactifs/archivés ou surdimensionnés par rapport à un périmètre de 5 tables ; risque de régression et de dépendances lourdes |
| Moteur de graphiques propriétaire/SaaS | Apache ECharts couvre le besoin sous licence ouverte, sans JS généré par LLM |
| Base vectorielle pour le RAG | Corpus documentaire court ; BM25 actuel suffit, embeddings à réévaluer plus tard avec mesure |
| Tracing SaaS par défaut | Confidentialité et coût ; Langfuse auto-hébergé reste une option en Phase 9 |

---

## 5. Nouvelles dépendances proposées (après validation)

| Paquet | Version | Usage | Phase |
|---|---|---|---|
| `sqlglot` | épinglée (observée 30.41.0) | Validation AST SQL (dialecte DuckDB) | 3 |
| `google-genai` | épinglée (observée 3.12.0 ; vérifier Python local) | SDK officiel Gemini | 2 |
| `echarts` (npm) | épinglée (observée 6.1.0) | Rendu graphique frontend | 7 |
| `maplibre-gl` (npm) | épinglée (observée 6.23.0) | Choroplèthe/carte (optionnel) | 7 |
| Redis client (ex. `redis-py`) | à décider | Rate limiting/stockage partagé, cache | 9 (si multi-instances) |
| Langfuse (optionnel) | à décider après licence | Observabilité LLM | 9 |

Aucune de ces dépendances n'est installée ni ajoutée en Phase 0. Les versions exactes seront revérifiées et épinglées lors de la phase concernée, avec mise à jour de `requirements*.txt` et de Dependabot.
