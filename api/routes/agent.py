"""Conversational agent: grounds an LLM's answers in the live warehouse via
function calling, so every figure it states traces back to a real /data,
/projections or quality query rather than being recalled from model memory.
"""

import json
import logging
from collections.abc import Iterator
from typing import Literal

import duckdb
import openai
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from pipeline.export import indicator_source

from ..agent_tools import TOOL_SCHEMAS, execute_tool
from ..copilot import CITATIONS
from ..db import get_connection
from ..limiter import limiter
from ..llm import get_llm
from ..security import require_site_origin

router = APIRouter(prefix="/agent", tags=["agent"])
logger = logging.getLogger(__name__)

MAX_TOOL_ROUNDS = 6
MAX_MESSAGE_LENGTH = 2000
MAX_HISTORY_MESSAGES = 16
MAX_TOKENS = 2200

SYSTEM_PROMPT = """Tu es l'assistant IA d'OpenDataViz, l'observatoire des données \
qui suit les indicateurs publiés du catalogue dans quatre pôles pour les pays \
africains. Les années disponibles dépendent des sources et des millésimes chargés ; les \
projections sont calculées sur les cinq années suivant la dernière année du warehouse \
et les outils ne renvoient à l'agent que les projections jugées fiables.

Tu es un analyste, pas un simple moteur de recherche. Tu disposes d'outils pour \
les séries temporelles, classements, comparaisons, projections, profils pays, \
croissance (CAGR), agrégats régionaux, corrélations, outliers, top movers, \
couverture des données, digital twin, génération de graphiques (make_chart) et \
recherche dans la documentation du projet (search_documentation) et requête \
SQL en lecture seule (run_sql). \
Pour toute question analytique, enchaîne les outils nécessaires (par exemple : \
croissance d'un pays puis agrégat régional pour situer le pays) avant de conclure. \
Appelle make_chart dès que l'utilisateur demande un graphique, une courbe, une \
évolution visuelle, un classement graphique ou une corrélation entre indicateurs ; \
le graphique s'affiche automatiquement sous ta réponse et tu n'as pas à le décrire \
en détail. Pour une question de méthodologie (imputation, projections, qualité, \
sécurité, déploiement), interroge search_documentation et appuie-toi sur les \
passages retournés sans les présenter comme des données chiffrées. \
N'utilise run_sql qu'en dernier recours, quand aucun outil dédié ne couvre la \
question ; écris une seule instruction SELECT en lecture seule, agrège ou filtre \
plutôt que de ramener des milliers de lignes.

Règles impératives :
- Ne réponds JAMAIS un chiffre de mémoire : appelle toujours un outil pour le vérifier, \
même si tu penses le connaître.
- Précise systématiquement si une valeur est observée, imputée par Machine Learning \
(KNN/itérative), ou projetée. Une projection retournée par l'outil a satisfait les \
critères de fiabilité ; elle reste une estimation et non une observation.
- Si un outil renvoie une erreur ou aucune donnée, dis-le clairement plutôt que d'inventer.
- Indique la source de l'indicateur lorsqu'elle est fournie par l'outil.
- Réponds dans la langue du message de l'utilisateur.
- Sois concis et clair : privilégie des réponses courtes, avec les chiffres clés en avant, \
puis 2 à 4 puces d'analyse (écart, tendance, positionnement régional, limite de couverture).
- Formatage strict : uniquement du texte, des **mots en gras** et des puces "- " pour les \
listes. N'utilise JAMAIS de titres Markdown, de listes numérotées, de tableaux, de \
séparateurs ni d'émojis.
"""


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=MAX_MESSAGE_LENGTH)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=MAX_MESSAGE_LENGTH)
    history: list[ChatMessage] = Field(default_factory=list, max_length=MAX_HISTORY_MESSAGES)


class ToolCallLog(BaseModel):
    name: str
    args: dict


class ChatResponse(BaseModel):
    reply: str
    tool_calls: list[ToolCallLog] = []
    citations: list[dict] = []
    charts: list[dict] = []


def _friendly_llm_error(e: Exception) -> tuple[int, str]:
    """Maps common provider failures to a short, user-facing French message
    instead of surfacing the raw provider error body (which for rate limits
    in particular is a large, technical JSON blob)."""
    if isinstance(e, openai.RateLimitError):
        return 429, "Le fournisseur IA a atteint son quota (limite de requêtes gratuites atteinte). Réessaie plus tard, ou renseigne une clé avec un quota plus élevé dans .env."
    if isinstance(e, openai.AuthenticationError):
        return 401, "La clé API du fournisseur IA est invalide ou expirée. Vérifie GROQ_API_KEY / GEMINI_API_KEY dans .env."
    if isinstance(e, (openai.APIConnectionError, openai.APITimeoutError)):
        return 504, "Impossible de joindre le fournisseur IA (réseau ou délai dépassé). Réessaie dans un instant."
    return 502, "Le fournisseur IA a renvoyé une erreur inattendue. Réessaie, ou vérifie les logs de l'API pour le détail technique."


def _citation_keys_from_result(result: object) -> set[str]:
    """Collect provider keys from a tool payload so the UI can show sources."""
    keys: set[str] = set()
    if not isinstance(result, dict):
        return keys

    for field in ("indicator", "indicator_x", "indicator_y"):
        indicator = result.get(field)
        if isinstance(indicator, dict) and indicator.get("code"):
            keys.add(indicator_source(str(indicator["code"])))

    chart = result.get("chart")
    if isinstance(chart, dict) and chart.get("source"):
        keys.add(str(chart["source"]))

    headline = result.get("headline_indicators")
    if isinstance(headline, dict):
        for item in headline.values():
            if isinstance(item, dict) and item.get("source"):
                keys.add(str(item["source"]))

    indicators = result.get("indicators")
    if isinstance(indicators, list):
        for item in indicators:
            if isinstance(item, dict) and item.get("source"):
                keys.add(str(item["source"]))

    if "projections" in result:
        keys.add("projections")
    if "overall_score" in result:
        keys.add("odip")
    if result.get("results") and result.get("query"):
        keys.add("documentation")

    return keys


def _build_citations(keys: set[str]) -> list[dict]:
    citations = []
    for key in sorted(keys):
        citation = CITATIONS.get(key)
        if citation:
            citations.append({
                "label": citation["label"],
                "kind": citation["kind"],
                "url": citation.get("url"),
            })
    return citations


def _base_messages(req: ChatRequest) -> list[dict]:
    messages: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]
    messages += [{"role": m.role, "content": m.content} for m in req.history[-MAX_HISTORY_MESSAGES:]]
    messages.append({"role": "user", "content": req.message})
    return messages


def _complete(client, model: str, messages: list[dict]):
    return client.chat.completions.create(
        model=model,
        messages=messages,
        tools=TOOL_SCHEMAS,
        tool_choice="auto",
        temperature=0.2,
        max_tokens=MAX_TOKENS,
    )


@router.post(
    "/chat",
    response_model=ChatResponse,
    dependencies=[Depends(require_site_origin)],
)
@limiter.limit("6/minute;40/hour")
def chat(request: Request, response: Response, req: ChatRequest, conn: duckdb.DuckDBPyConnection = Depends(get_connection)):
    client, model = get_llm()

    messages = _base_messages(req)
    tool_log: list[ToolCallLog] = []
    citation_keys: set[str] = set()
    charts: list[dict] = []

    for _ in range(MAX_TOOL_ROUNDS):
        try:
            completion = _complete(client, model, messages)
        except Exception as e:
            logger.exception("LLM call failed")
            status_code, detail = _friendly_llm_error(e)
            raise HTTPException(status_code=status_code, detail=detail)

        choice = completion.choices[0]
        msg = choice.message

        if not msg.tool_calls:
            return ChatResponse(
                reply=msg.content or "",
                tool_calls=tool_log,
                citations=_build_citations(citation_keys),
                charts=charts,
            )

        messages.append({"role": "assistant", "content": msg.content or "", "tool_calls": [tc.model_dump() for tc in msg.tool_calls]})

        for tc in msg.tool_calls:
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
            result = execute_tool(tc.function.name, args, conn)
            citation_keys |= _citation_keys_from_result(result)
            if isinstance(result.get("chart"), dict):
                charts.append(result["chart"])
            tool_log.append(ToolCallLog(name=tc.function.name, args=args))
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": json.dumps(result, ensure_ascii=False, default=str),
                }
            )

    return ChatResponse(
        reply="Désolé, je n'arrive pas à conclure sur cette question après plusieurs vérifications de données. Peux-tu la reformuler plus simplement ?",
        tool_calls=tool_log,
        citations=_build_citations(citation_keys),
    )


def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


@router.post(
    "/chat/stream",
    dependencies=[Depends(require_site_origin)],
)
@limiter.limit("6/minute;40/hour")
def chat_stream(request: Request, response: Response, req: ChatRequest, conn: duckdb.DuckDBPyConnection = Depends(get_connection)):
    """Same agent loop as /chat, streamed as Server-Sent Events.

    Events: `delta` (answer text), `tool` (a tool just ran), `done`
    (citations + tool log) and `error` (friendly provider failure).
    """
    client, model = get_llm()
    messages = _base_messages(req)

    def events() -> Iterator[str]:
        tool_log: list[ToolCallLog] = []
        citation_keys: set[str] = set()
        charts: list[dict] = []

        for _ in range(MAX_TOOL_ROUNDS):
            try:
                stream = client.chat.completions.create(
                    model=model,
                    messages=messages,
                    tools=TOOL_SCHEMAS,
                    tool_choice="auto",
                    temperature=0.2,
                    max_tokens=MAX_TOKENS,
                    stream=True,
                )
            except Exception as e:
                logger.exception("LLM streaming call failed")
                _, detail = _friendly_llm_error(e)
                yield _sse({"type": "error", "message": detail})
                return

            content_parts: list[str] = []
            tool_calls: dict[int, dict] = {}

            try:
                for chunk in stream:
                    choices = getattr(chunk, "choices", None)
                    if not choices:
                        continue
                    delta = choices[0].delta
                    if delta is None:
                        continue
                    if getattr(delta, "content", None):
                        content_parts.append(delta.content)
                        yield _sse({"type": "delta", "text": delta.content})
                    for tc in getattr(delta, "tool_calls", None) or []:
                        index = getattr(tc, "index", 0) or 0
                        entry = tool_calls.setdefault(index, {"id": "", "name": "", "arguments": ""})
                        if getattr(tc, "id", None):
                            entry["id"] = tc.id
                        function = getattr(tc, "function", None)
                        if function is not None:
                            if getattr(function, "name", None):
                                entry["name"] = function.name
                            if getattr(function, "arguments", None):
                                entry["arguments"] += function.arguments
            except Exception as e:
                logger.exception("LLM stream failed mid-flight")
                _, detail = _friendly_llm_error(e)
                yield _sse({"type": "error", "message": detail})
                return

            if not tool_calls:
                yield _sse({
                    "type": "done",
                    "citations": _build_citations(citation_keys),
                    "tool_calls": [entry.model_dump() for entry in tool_log],
                    "charts": charts,
                })
                return

            assembled = []
            for index in sorted(tool_calls):
                entry = tool_calls[index]
                assembled.append({
                    "id": entry["id"],
                    "type": "function",
                    "function": {
                        "name": entry["name"],
                        "arguments": entry["arguments"] or "{}",
                    },
                })

            messages.append({
                "role": "assistant",
                "content": "".join(content_parts) or None,
                "tool_calls": assembled,
            })

            for call in assembled:
                name = call["function"]["name"]
                try:
                    args = json.loads(call["function"]["arguments"] or "{}")
                except json.JSONDecodeError:
                    args = {}
                result = execute_tool(name, args, conn)
                citation_keys |= _citation_keys_from_result(result)
                if isinstance(result.get("chart"), dict):
                    charts.append(result["chart"])
                tool_log.append(ToolCallLog(name=name, args=args))
                yield _sse({"type": "tool", "name": name})
                messages.append({
                    "role": "tool",
                    "tool_call_id": call["id"],
                    "content": json.dumps(result, ensure_ascii=False, default=str),
                })

        fallback = "Désolé, je n'arrive pas à conclure sur cette question après plusieurs vérifications de données. Peux-tu la reformuler plus simplement ?"
        yield _sse({"type": "delta", "text": fallback})
        yield _sse({
            "type": "done",
            "citations": _build_citations(citation_keys),
            "tool_calls": [entry.model_dump() for entry in tool_log],
            "charts": charts,
        })

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
