# Phase 2 — Fournisseur LLM Gemini officiel et résilience

## Ce qui a changé

- `api/llm.py` est organisé autour de l'interface `LLMProvider` (`complete` et
  `stream`) et de messages normalisés (`LLMMessage`, `LLMToolCall`,
  `LLMCompletion`, `LLMUsage`).
- `GeminiProvider` utilise le SDK officiel **`google-genai`** (`genai.Client`,
  `models.generate_content`, `models.generate_content_stream`). Aucun appel
  Gemini ne passe plus par `openai.OpenAI`.
- `GroqProvider` reste sur le SDK **`openai`** (endpoint Groq, décision Q4).
- Les tools de l'agent et le prompt système sont inchangés ; les 18 outils et
  le contrat des routes `/agent/chat` et `/agent/chat/stream` sont conservés
  pour les réponses réussies.

## Configuration

| Variable | Rôle |
|---|---|
| `LLM_PROVIDER` | `groq` ou `gemini` ; non défini = premier fournisseur dont la clé est présente (`groq` puis `gemini`) |
| `GROQ_API_KEY` | clé Groq |
| `LLM_MODEL` | modèle Groq optionnel (défaut `openai/gpt-oss-120b`) ; ignoré pour Gemini |
| `GEMINI_API_KEY` | clé Gemini |
| `GEMINI_MODEL` | modèle Gemini principal, **obligatoire** si Gemini est sélectionné ; aucun modèle par défaut n'est codé en dur |
| `GEMINI_FALLBACK_MODEL` | modèle Gemini de secours optionnel |
| `LLM_TIMEOUT_SECONDS` | timeout par appel normal (défaut 30 s) |
| `LLM_STREAM_TIMEOUT_SECONDS` | timeout par appel streaming (défaut 60 s) |
| `LLM_MAX_RETRIES` | retries par modèle (défaut 2, soit 3 tentatives) |

Documentation mise à jour : `.env.example`, `DEPLOY.md`, `README.md`.
`google-genai` est ajouté à `requirements.txt` et `pyproject.toml`.
`api/Dockerfile` copie désormais `semantic/` (paquet requis par l'API depuis
la Phase 1).

## Résilience

- Retries avec backoff exponentiel (`0,5 s`, `1 s`, plafond `8 s`) sur les
  statuts 429, 408, 5xx, timeouts et erreurs réseau.
- `Retry-After` (secondes ou date HTTP) est respecté et prioritaire sur le
  backoff ; au-delà de 60 s, le provider ne bloque pas la requête et bascule
  directement sur le modèle de secours.
- Bascule sur `GEMINI_FALLBACK_MODEL` après épuisement des retries du primaire
  (ou modèle primaire indisponible 404, ou `Retry-After` trop long). Les
  erreurs d'authentification et de requête invalide ne déclenchent ni retry ni
  fallback.
- Timeouts appliqués par appel via `HttpOptions(timeout=...)` (millisecondes
  pour `google-genai`, paramètre `timeout` pour `openai`) ; les retries internes
  du SDK sont désactivés (`attempts=1`) pour que le comportement soit contrôlé
  par nos providers.
- Streaming : les retries/fallback n'ont lieu que tant qu'aucun texte n'a été
  émis vers le client. Après un premier delta visible, une erreur est renvoyée
  sans rejouer la réponse (pas de texte dupliqué).
- Function calling Gemini : les `Part` brutes (dont `thought_signature`) sont
  conservées dans la conversation interne, et les résultats d'outils sont
  renvoyés en `FunctionResponse` avec le nom et l'identifiant fournisseur.

## Erreurs normalisées

`LLMError` expose `code`, `message`, `request_id` (via `to_dict()`), jamais le
corps brut du fournisseur ni une clé.

- `/agent/chat` : `HTTPException` avec `detail = {"code", "message",
  "request_id"}` et en-tête `X-Request-ID`.
- `/agent/chat/stream` : événement SSE `{"type": "error", "code", "message",
  "request_id"}`.
- Codes : `llm_not_configured` (503), `llm_rate_limited` (429),
  `llm_auth_failed` (401), `llm_timeout` / `llm_unreachable` (504),
  `llm_model_unavailable` / `llm_bad_request` / `llm_provider_error` (502),
  `llm_empty_stream` (502).

## Journalisation et usage

Chaque appel produit un log JSON :
- succès : `event="llm_call"`, `status="ok"`, `provider`, `model`,
  `latency_ms`, `stream`, `input_tokens`, `output_tokens`, `total_tokens`,
  `attempts`, `fallback_used`, `finish_reason`, `request_id` ;
- échec : `event="llm_call"`, `status="error"`, `error_code`, `http_status`,
  provider/modèle, latence, `request_id` ;
- `event="llm_retry"` et `event="llm_fallback"` pour les bascules.

Aucune clé ni corps d'erreur brut n'est journalisé. Les tests vérifient
l'absence de la clé et du détail fournisseur dans les logs et les réponses.

## Vérifications

- `tests/test_llm.py` : 22 tests mockés (sélection/configuration, Gemini
  complete/stream/function calling/usage/logs, retries 429/5xx/timeout,
  `Retry-After`, fallback, erreurs normalisées, Groq complete/stream,
  non-fuite des clés).
- `tests/test_api.py` : 4 tests ajoutés (round d'outil Gemini sur `/agent/chat`,
  erreur normalisée `/agent/chat`, erreur SSE `/agent/chat/stream`, round
  d'outil en streaming) en plus des tests existants inchangés.
- `tests/test_llm_live.py` : test d'intégration réel **opt-in**, ignoré par
  défaut. Commande hors CI avec une clé :
  ```powershell
  $env:LLM_PROVIDER="gemini"
  $env:GEMINI_API_KEY="<clé>"
  $env:GEMINI_MODEL="<modèle vérifié>"
  $env:RUN_LLM_LIVE="1"
  python -m pytest tests/test_llm_live.py -q
  ```
- Aucun appel LLM réel n'a été exécuté dans cet environnement (pas de clé
  locale) ; les identifiants de modèle Gemini restent à valider avec une clé
  réelle par le porteur.
