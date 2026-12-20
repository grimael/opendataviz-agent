# Phase 5 — Agent conversationnel bilingue (service `agent/`)

## Ce qui a changé

- Nouveau paquet `agent/` (Python pur, sans FastAPI, zéro nouvelle dépendance) :
  - `agent/service.py` : boucle conversationnelle complète extraite de
    `api/routes/agent.py` (`run_agent`, `AgentRequest`, `AgentResult`,
    `AgentConfig`, `AgentCancelled`, `ToolCallEntry`). Bornes par défaut :
    6 tours d'outils, 12 appels d'outils, 2 200 tokens, 16 messages
    d'historique, 24 000 caractères par sortie d'outil, température 0,2
    (`AGENT_*` pour ajuster).
  - `agent/language.py` : détection FR/EN lexicale et déterministe
    (`detect_language`, `resolve_language`), langue explicite prioritaire,
    puis message, puis langue des tours précédents, puis `fr` par défaut.
  - `agent/prompts.py` : prompts système FR/EN, consigne de langue de réponse,
    cadrage des sorties d'outils comme données non fiables
    (`__untrusted_data__`), contextes schéma/suivi, demande de clarification,
    demande de correction JSON, messages de repli et réponses prudentes.
  - `agent/memory.py` : `SessionStore` en RAM, thread-safe, borné (TTL 30 min,
    500 sessions max avec éviction LRU, 16 messages max par session, contenus
    tronqués à 4 000 caractères, nettoyage des tours entiers). Sessions
    enregistrées uniquement après un tour réussi.
  - `agent/clarify.py` : détection déterministe des mentions ambiguës
    (pays/indicateurs) via les index de la couche sémantique ; les formulations
    volontairement plurielles (« les deux », « both ») ne déclenchent pas de
    clarification.
  - `agent/followup.py` : contexte de suivi (dernier pays/indicateur actifs,
    question/réponse précédentes tronquées) à partir de l'historique de
    session ou de `history`.
  - `agent/schemas.py` : validation serveur des décisions structurées :
    `validate_tool_decision` (nom autorisé + schéma JSON des 18 outils),
    `validate_chart_spec` (`ChartSpec`, `extra="forbid"`, cohérence
    labels/séries/points) et `CorrectionReply` / `CORRECTION_SCHEMA`.
  - `agent/grounding.py` : extraction des nombres cités (formats FR/EN :
    espaces de milliers, virgule décimale, pourcentages, millions/milliards),
    construction des références depuis les résultats d'outils, validation avec
    tolérance d'arrondi.
  - `agent/guard.py` : encadrement des sorties d'outils
    (`prepare_tool_payload`) avec marqueur `__untrusted_data__` et troncature.
  - `agent/citations.py` : catalogue de citations et clés dérivées des
    résultats d'outils (comportement conservé).
  - `agent/__init__.py` : API publique du paquet.
- `api/llm.py` : champ optionnel `response_schema` sur `complete()` et les
  providers. Groq l'envoie via `response_format` (`json_schema`) ; Gemini via
  `response_mime_type="application/json"` + `response_schema` dans
  `GenerateContentConfig`. Comportement inchangé quand le champ est absent.
- `api/routes/agent.py` : devient une fine couche HTTP autour de
  `agent.service.run_agent` (validation Pydantic, rate limit, résolution du
  provider, SSE, heartbeat, annulation, mapping d'erreurs normalisées).
  - `ChatRequest` accepte `conversation_id` optionnel (motif
    `^[A-Za-z0-9_-]{1,64}$`) et `language` optionnel (`fr`/`en`).
  - `ChatResponse` ajoute `conversation_id` et `warnings` optionnels, omis
    quand absents (`response_model_exclude_none=True`) : sans ces champs la
    réponse reste exactement `{reply, tool_calls, citations, charts}`.
  - SSE : `delta`, `tool`, `chart` (événement dédié pour une spec validée),
    `heartbeat` (`{"type": "heartbeat"}`), `done` enrichi (réponse, citations,
    journal, graphiques, `warnings`/`conversation_id` si présents), `error`
    normalisé (`code`, `message`, `request_id`). Heartbeat réglable via
    `AGENT_SSE_HEARTBEAT_SECONDS` (défaut 15 s, `0` désactive). La déconnexion
    du client positionne l'événement d'annulation vérifié entre les appels
    LLM/outils.
- `api/Dockerfile` : copie `agent/` dans l'image.
- `.env.example`, `README.md` : variables et contrat documentés.
- Aucun changement du pipeline d'ingestion, du schéma DuckDB, des exports, des
  18 outils ou des endpoints existants.

## Déroulement d'un tour

1. Validation de la requête (rôle `system` refusé dans `history`,
   `conversation_id` contrôlé) puis résolution de la langue.
2. Chargement de la mémoire : session serveur prioritaire si
   `conversation_id` existe, sinon `history` client borné (qui peut amorcer
   une nouvelle session).
3. Clarification déterministe éventuelle (Congo, CO2, …) **avant tout appel
   LLM** : réponse dans la langue détectée, tour enregistré, événement `delta`.
4. Prompt système avec contexte schéma (`sql_schema_context`) et note de suivi
   (pays/indicateur actifs, tours précédents) ; messages de session puis
   question.
5. Boucle bornée : appels LLM (streaming ou non) → validation de chaque appel
   d'outil → exécution avec budget SQL partagé par question → encadrement de la
   sortie → validation de la spec graphique → événements `tool`/`chart`.
6. Réponse finale : les nombres cités sont comparés aux résultats d'outils.
   Si des nombres ne sont pas corroborés, **une** tentative de correction
   structurée est demandée (`response_schema=CORRECTION_SCHEMA`, température
   0). Si la correction échoue ou reste non corroborée, la réponse est
   remplacée par un message prudent sans chiffre non vérifié, avec
   avertissement `numeric_grounding_failed` (ou `numeric_claims_corrected` en
   cas de correction réussie).
7. Émission des `delta` du texte final retenu (en streaming, les fragments
   sont mis en tampon jusqu'à validation pour ne jamais diffuser un chiffre
   non vérifié), puis `done` / enregistrement du tour en session.
8. Erreurs provider normalisées via `api.llm.normalize_llm_error` : HTTP
   normalisé sur `/chat`, événement `error` sur `/stream` ; jamais de corps
   brut ni de clé.

## Choix et limites

- **Pas de LangGraph pour l'agent** : la machine à états est un service Python
  déterministe testable hors HTTP, sans dépendance supplémentaire ; LangGraph
  reste utilisé par `api/copilot.py`.
- **Mémoire mono-instance** : stockage en RAM par processus, aucune
  persistance durable. Un déploiement multi-instances nécessite un stockage
  partagé (Redis) avant de s'appuyer sur `conversation_id` entre workers ; sans
  `conversation_id`, le client envoie son propre historique borné.
- **Clarification** : une mention ambiguë est signalée lorsque le terme seul
  reste ambigu dans les index sémantiques ; un alias plus long non ambigu
  (ex. « CO2 emissions » → total) n'est pas signalé.
- **Correction des chiffres** : tolérance d'arrondi/format FR-EN ; les nombres
  présents dans les résultats d'outils sont acceptés. Les nombres provenant
  d'un texte libre du modèle hors résultats d'outils déclenchent la correction.
- **Pas de test réel des providers LLM** : pas de clé locale
  (`tests/test_llm_live.py` reste opt-in et ignoré) ; toute la boucle est
  testée avec des providers simulés.

## Vérifications

- `py -m ruff check .` → `All checks passed!`
- `py -m pytest -q` → **443 passed, 2 skipped**, 7 warnings (dépréciations
  tierces ; skips = Dagster préexistant + test LLM live opt-in).
- Nouveaux tests : `tests/test_agent.py` (service, langue FR/EN, mémoire
  bornée/LRU/TTL, suivi serveur, clarification, outils enchaînés, budgets,
  injection, grounding/correction/repli, annulation, heartbeat SSE),
  compléments `tests/test_api.py` (mémoire via `conversation_id`, contrat de
  réponse, événement `chart`, heartbeat/déconnexion) et `tests/test_llm.py`
  (`response_schema` Gemini/Groq).
- Aucun commit, aucun push, aucun déploiement.
