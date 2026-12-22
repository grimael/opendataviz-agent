"""LangGraph StateGraph orchestration for the OpenDataViz Agent.

Graph topology::

    START -> prepare ─┬─(ambiguous)──> clarify ────────────────────> END
                      └─(clear)──────> llm_step ─┬─(tool_calls)──> execute_tools ─┐
                                                 │  ▲                              │
                                                 │  └────(rounds left)─────────────┘
                                                 │  └────(budget exhausted)──> finalize -> END
                                                 └─(final text)──> grounding_check -> finalize -> END

The graph wraps the existing ``_Runner`` safeguards (SQLGlot guard budget,
strict tool-argument validation, chart spec validation, numeric grounding,
bounded session memory and cooperative cancellation) without altering the
public SSE event contract (``delta``, ``tool``, ``chart``).
"""

from __future__ import annotations

from typing import Any, Callable, TypedDict

from langgraph.graph import END, START, StateGraph

from api.agent_tools import TOOL_SCHEMAS
from api.llm import LLMMessage
from api.sql_guard import SQLAttemptBudget, sql_schema_context

from .citations import citation_keys_from_result
from .clarify import find_ambiguous_mentions
from .followup import build_followup_context
from .grounding import build_references
from .guard import prepare_tool_payload
from .language import Language, resolve_language
from .prompts import FALLBACK_REPLIES, clarification_prompt, system_prompt
from .schemas import SchemaValidationError, validate_chart_spec, validate_tool_decision
from .smalltalk import smalltalk_reply
from .tool_cache import cached_tool_result, store_tool_result

GRAPH_NODES: tuple[str, ...] = (
    "prepare",
    "smalltalk",
    "clarify",
    "llm_step",
    "execute_tools",
    "grounding_check",
    "finalize",
)


class AgentGraphState(TypedDict, total=False):
    effective_history: list[Any]
    client_seed: list[Any]
    language: Language
    ambiguous_mentions: list[Any]
    smalltalk_reply: str | None
    messages: list[LLMMessage]
    round_index: int
    last_message: LLMMessage | None
    last_chunks: list[str]
    tool_log: list[Any]
    citation_keys: set[str]
    charts: list[dict[str, Any]]
    tool_results: list[Any]
    tool_args: list[Any]
    warnings: list[str]
    sql_budget: SQLAttemptBudget
    tool_calls_used: int
    raw_reply: str
    final_reply: str
    emit_chunks: list[str]
    result: Any


def _compact_tool_result(name: str, result: dict[str, Any]) -> dict[str, Any]:
    """Shrink bulky payloads sent back to the model (charts stay in tool_results)."""
    chart = result.get("chart")
    if name != "make_chart" or not isinstance(chart, dict):
        return result
    series_count = len(chart.get("series") or [])
    row_count = len(
        chart.get("labels")
        or chart.get("points")
        or chart.get("nodes")
        or chart.get("boxes")
        or chart.get("cells")
        or chart.get("regions")
        or chart.get("kpis")
        or chart.get("rows")
        or []
    )
    compact = {key: value for key, value in result.items() if key != "chart"}
    compact["chart"] = {
        "kind": chart.get("kind"),
        "title": chart.get("title"),
        "status": chart.get("status"),
        "unit": chart.get("unit"),
        "series": series_count,
        "items": row_count,
        "note": "Graphique validé et déjà affiché ; inutile de le décrire en détail.",
    }
    return compact


def build_agent_graph(
    runner: Any,
    *,
    tool_entry_cls: type[Any],
    agent_result_cls: type[Any],
    agent_cancelled_exc: type[BaseException],
    check_cancel: Callable[[Any], None],
    on_node: Callable[[str], None] | None = None,
) -> Any:
    """Compile and return the LangGraph ``StateGraph`` for one agent turn."""

    def _notify(node: str) -> None:
        if on_node is not None:
            on_node(node)

    def prepare(state: AgentGraphState) -> dict[str, Any]:
        _notify("prepare")
        request = runner.request
        effective_history, client_seed = runner._resolve_history()
        language: Language = resolve_language(
            request.language,
            request.message,
            effective_history,
        )
        runner.language = language

        # Greetings, thanks and "what can you do?" are answered instantly
        # without an LLM call: no latency, no grounding fallback.
        instant = smalltalk_reply(request.message, language)
        if instant is not None:
            return {
                "effective_history": list(effective_history),
                "client_seed": list(client_seed),
                "language": language,
                "ambiguous_mentions": [],
                "smalltalk_reply": instant,
            }

        mentions = find_ambiguous_mentions(runner.conn, request.message)
        if mentions:
            return {
                "effective_history": list(effective_history),
                "client_seed": list(client_seed),
                "language": language,
                "ambiguous_mentions": list(mentions),
            }

        followup = build_followup_context(
            runner.conn, request.message, effective_history
        )
        followup_note = (
            followup.as_prompt_note(language) if effective_history else None
        )
        schema_context = sql_schema_context(runner.conn, request.message)
        prompt = system_prompt(
            language,
            schema_context=schema_context,
            followup_context=followup_note or "",
        )
        messages: list[LLMMessage] = [LLMMessage(role="system", content=prompt)]
        messages.extend(
            LLMMessage(role=entry.role, content=entry.content)
            for entry in effective_history
        )
        messages.append(LLMMessage(role="user", content=request.message))

        return {
            "effective_history": list(effective_history),
            "client_seed": list(client_seed),
            "language": language,
            "ambiguous_mentions": [],
            "messages": messages,
            "round_index": 0,
            "last_message": None,
            "last_chunks": [],
            "tool_log": [],
            "citation_keys": set(),
            "charts": [],
            "tool_results": [],
            "tool_args": [],
            "warnings": [],
            "sql_budget": SQLAttemptBudget(),
            "tool_calls_used": 0,
        }

    def smalltalk(state: AgentGraphState) -> dict[str, Any]:
        _notify("smalltalk")
        reply = state["smalltalk_reply"] or ""
        language = state["language"]
        check_cancel(runner.cancel_event)
        runner._emit({"type": "delta", "text": reply})
        runner._record_turn(reply, state["client_seed"])
        return {
            "final_reply": reply,
            "emit_chunks": [],
            "result": agent_result_cls(
                reply=reply,
                conversation_id=runner.request.conversation_id,
                language=language,
            ),
        }

    def clarify(state: AgentGraphState) -> dict[str, Any]:
        _notify("clarify")
        language = state["language"]
        mentions = state["ambiguous_mentions"]
        reply = clarification_prompt(
            language,
            [mention.as_prompt_item() for mention in mentions],
        )
        check_cancel(runner.cancel_event)
        runner._emit({"type": "delta", "text": reply})
        runner._record_turn(reply, state["client_seed"])
        return {
            "final_reply": reply,
            "result": agent_result_cls(
                reply=reply,
                conversation_id=runner.request.conversation_id,
                language=language,
            ),
        }

    def llm_step(state: AgentGraphState) -> dict[str, Any]:
        _notify("llm_step")
        check_cancel(runner.cancel_event)
        messages = state["messages"]
        if runner.streaming:
            if runner.progressive:
                references = build_references(
                    state["tool_results"],
                    state["tool_args"],
                    question=runner.request.message,
                )
                completion, chunks = runner._stream_round(
                    messages, references=references
                )
                gate = runner.last_stream_gate
                if (
                    completion.message.tool_calls
                    and gate is not None
                    and gate.emitted_chars
                ):
                    # A preamble streamed before tool calls is replaced once
                    # the tool runs; the final round starts from a clean text.
                    runner._emit({"type": "replace", "text": ""})
            else:
                completion, chunks = runner._stream_round(messages)
        else:
            completion = runner._complete(
                messages,
                tools=TOOL_SCHEMAS,
                temperature=runner.config.temperature,
                max_tokens=runner.config.max_tokens,
                request_id=runner.request.request_id,
            )
            chunks = []
        return {
            "last_message": completion.message,
            "last_chunks": list(chunks),
            "round_index": state["round_index"] + 1,
        }

    def execute_tools(state: AgentGraphState) -> dict[str, Any]:
        _notify("execute_tools")
        msg = state["last_message"]
        assert msg is not None
        messages = list(state["messages"])
        messages.append(msg)

        tool_log = list(state["tool_log"])
        citation_keys = set(state["citation_keys"])
        charts = list(state["charts"])
        tool_results = list(state["tool_results"])
        tool_args = list(state["tool_args"])
        warnings = list(state["warnings"])
        sql_budget = state["sql_budget"]
        tool_calls_used = state["tool_calls_used"]

        for call in msg.tool_calls:
            check_cancel(runner.cancel_event)
            args_for_log = call.arguments if isinstance(call.arguments, dict) else {}
            result: Any
            if tool_calls_used >= runner.config.max_tool_calls:
                result = {
                    "error": "Budget d'appels d'outils atteint pour cette question.",
                    "code": "tool_budget_exhausted",
                }
            else:
                tool_calls_used += 1
                try:
                    decision = validate_tool_decision(
                        call.name,
                        call.arguments,
                        schemas=TOOL_SCHEMAS,
                    )
                except SchemaValidationError as exc:
                    result = {"error": exc.message, "code": exc.code}
                else:
                    args_for_log = decision.arguments
                    result = cached_tool_result(
                        runner.conn, decision.name, decision.arguments
                    )
                    if result is None:
                        try:
                            result = runner.executor(
                                decision.name,
                                decision.arguments,
                                runner.conn,
                                sql_budget=sql_budget,
                            )
                        except agent_cancelled_exc:
                            raise
                        except Exception:  # noqa: BLE001 - safe error to model
                            result = {
                                "error": "Erreur interne de l'outil.",
                                "code": "tool_internal_error",
                            }
                        store_tool_result(
                            runner.conn, decision.name, decision.arguments, result
                        )
            if not isinstance(result, dict):
                result = {"result": result}

            citation_keys |= citation_keys_from_result(result)
            raw_chart = result.get("chart")
            valid_chart: dict[str, Any] | None = None
            if raw_chart is not None:
                try:
                    valid_chart = validate_chart_spec(raw_chart)
                except SchemaValidationError as exc:
                    warnings.append(exc.code)
                else:
                    charts.append(valid_chart)

            tool_log.append(tool_entry_cls(name=call.name, args=args_for_log))
            tool_results.append(result)
            tool_args.append(args_for_log)

            check_cancel(runner.cancel_event)
            runner._emit({"type": "tool", "name": call.name})
            if valid_chart is not None:
                runner._emit({"type": "chart", "chart": valid_chart})

            messages.append(
                LLMMessage(
                    role="tool",
                    content=prepare_tool_payload(
                        _compact_tool_result(call.name, result),
                        max_chars=runner.config.max_tool_output_chars,
                    ),
                    tool_call_id=call.id,
                    tool_name=call.name,
                )
            )

        out: dict[str, Any] = {
            "messages": messages,
            "tool_log": tool_log,
            "citation_keys": citation_keys,
            "charts": charts,
            "tool_results": tool_results,
            "tool_args": tool_args,
            "warnings": warnings,
            "tool_calls_used": tool_calls_used,
        }
        if state["round_index"] >= runner.config.max_tool_rounds:
            fallback = FALLBACK_REPLIES[state["language"]]
            out["final_reply"] = fallback
            out["emit_chunks"] = [fallback]
        return out

    def grounding_check(state: AgentGraphState) -> dict[str, Any]:
        _notify("grounding_check")
        msg = state["last_message"]
        chunks = list(state["last_chunks"])
        language = state["language"]
        warnings = list(state["warnings"])
        raw_reply = (msg.content if msg is not None else "") or ""
        raw_text = raw_reply
        if not raw_reply.strip():
            raw_reply = FALLBACK_REPLIES[language]
            chunks = []
        references = build_references(
            state["tool_results"],
            state["tool_args"],
            question=runner.request.message,
        )
        final_reply = runner._ground_reply(
            state["messages"],
            raw_reply,
            references,
            warnings,
            tool_results=state["tool_results"],
        )
        gate = runner.last_stream_gate
        if runner.progressive and gate is not None:
            if final_reply == raw_reply and raw_reply == raw_text and raw_text.strip():
                tail = gate.finish()
                if tail:
                    runner._emit({"type": "delta", "text": tail})
            else:
                # Grounded prefix sentences may already be visible; replace
                # them atomically with the authoritative final answer.
                runner._emit({"type": "replace", "text": final_reply})
            emit_chunks: list[str] = []
        elif final_reply == raw_reply and chunks:
            emit_chunks = chunks
        else:
            emit_chunks = [final_reply] if final_reply else []
        return {
            "raw_reply": raw_reply,
            "final_reply": final_reply,
            "emit_chunks": emit_chunks,
            "warnings": warnings,
        }

    def finalize(state: AgentGraphState) -> dict[str, Any]:
        _notify("finalize")
        result = runner._finish(
            state["final_reply"],
            state["emit_chunks"],
            tool_log=state["tool_log"],
            citation_keys=state["citation_keys"],
            charts=state["charts"],
            warnings=state["warnings"],
            language=state["language"],
            seed=state["client_seed"],
        )
        return {"result": result}

    def route_after_prepare(state: AgentGraphState) -> str:
        if state.get("smalltalk_reply"):
            return "smalltalk"
        return "clarify" if state.get("ambiguous_mentions") else "llm_step"

    def route_after_llm(state: AgentGraphState) -> str:
        msg = state.get("last_message")
        if msg is not None and msg.tool_calls:
            return "execute_tools"
        return "grounding_check"

    def route_after_tools(state: AgentGraphState) -> str:
        if state["round_index"] >= runner.config.max_tool_rounds:
            return "finalize"
        return "llm_step"

    graph = StateGraph(AgentGraphState)
    graph.add_node("prepare", prepare)
    graph.add_node("smalltalk", smalltalk)
    graph.add_node("clarify", clarify)
    graph.add_node("llm_step", llm_step)
    graph.add_node("execute_tools", execute_tools)
    graph.add_node("grounding_check", grounding_check)
    graph.add_node("finalize", finalize)

    graph.add_edge(START, "prepare")
    graph.add_conditional_edges(
        "prepare",
        route_after_prepare,
        {"smalltalk": "smalltalk", "clarify": "clarify", "llm_step": "llm_step"},
    )
    graph.add_edge("smalltalk", END)
    graph.add_edge("clarify", END)
    graph.add_conditional_edges(
        "llm_step",
        route_after_llm,
        {"execute_tools": "execute_tools", "grounding_check": "grounding_check"},
    )
    graph.add_conditional_edges(
        "execute_tools",
        route_after_tools,
        {"llm_step": "llm_step", "finalize": "finalize"},
    )
    graph.add_edge("grounding_check", "finalize")
    graph.add_edge("finalize", END)

    return graph.compile()
