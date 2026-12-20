"""Validated structured decisions used inside the agent loop.

Three schemas keep model output from leaking into privileged paths:

* :class:`ToolCallDecision` / :func:`validate_tool_decision` validate every
  tool call (allowed name, required/typed arguments) before dispatch;
* :class:`ChartSpec` validates chart payloads returned by ``make_chart``
  before the API exposes them (no unexpected keys, coherent series lengths);
* :class:`CorrectionReply` is the JSON-schema-constrained answer requested for
  the single post-generation correction attempt when a reply cites an
  ungrounded number.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from visualization.spec import (
    ChartPoint,
    ChartSeries,
    ChartSpec,
    ChartSpecError,
    validate_chart_spec as _validate_visualization_chart_spec,
)

TOOL_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


class SchemaValidationError(ValueError):
    """A structured decision failed server-side validation."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class ToolCallDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=64)
    arguments: dict[str, Any] = Field(default_factory=dict)

    @field_validator("name")
    @classmethod
    def _valid_name(cls, value: str) -> str:
        if not TOOL_NAME_RE.match(value):
            raise ValueError("invalid tool name")
        return value


def _schema_index(schemas: list[dict[str, Any]] | None) -> dict[str, dict[str, Any]]:
    index: dict[str, dict[str, Any]] = {}
    for schema in schemas or []:
        function = schema.get("function", schema) if isinstance(schema, dict) else {}
        name = function.get("name")
        if isinstance(name, str) and name:
            index[name] = function
    return index


def _type_matches(value: Any, expected: str) -> bool:
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "array":
        return isinstance(value, list)
    if expected == "object":
        return isinstance(value, dict)
    return True


def _validate_arguments(
    function: dict[str, Any],
    arguments: dict[str, Any],
) -> None:
    parameters = function.get("parameters") or {}
    properties = parameters.get("properties") or {}
    required = tuple(parameters.get("required") or ())
    missing = [name for name in required if name not in arguments or arguments[name] is None]
    if missing:
        raise SchemaValidationError(
            "invalid_tool_arguments",
            f"Arguments requis manquants pour cet outil : {', '.join(missing)}.",
        )
    if parameters.get("additionalProperties") is False or properties:
        unexpected = [name for name in arguments if name not in properties]
        if unexpected:
            raise SchemaValidationError(
                "invalid_tool_arguments",
                f"Arguments inconnus pour cet outil : {', '.join(sorted(unexpected))}.",
            )
    for name, value in arguments.items():
        if name not in properties:
            continue
        spec = properties[name]
        if not isinstance(spec, dict):
            continue
        expected = spec.get("type")
        if value is None:
            if name in required:
                raise SchemaValidationError(
                    "invalid_tool_arguments",
                    f"L'argument {name!r} ne peut pas être nul.",
                )
            continue
        if isinstance(expected, str) and not _type_matches(value, expected):
            raise SchemaValidationError(
                "invalid_tool_arguments",
                f"Type invalide pour l'argument {name!r} (attendu : {expected}).",
            )
        if expected == "array" and isinstance(value, list):
            item_type = (spec.get("items") or {}).get("type")
            if isinstance(item_type, str) and any(
                item is not None and not _type_matches(item, item_type)
                for item in value
            ):
                raise SchemaValidationError(
                    "invalid_tool_arguments",
                    f"Type invalide dans l'argument {name!r} (éléments attendus : {item_type}).",
                )


def validate_tool_decision(
    name: Any,
    arguments: Any,
    *,
    schemas: list[dict[str, Any]] | None = None,
    allowed_names: set[str] | frozenset[str] | None = None,
) -> ToolCallDecision:
    """Validate one model tool call, raising :class:`SchemaValidationError`."""
    if not isinstance(name, str) or not name:
        raise SchemaValidationError("invalid_tool_call", "Appel d'outil sans nom valide.")
    if allowed_names is None and schemas is not None:
        allowed_names = frozenset(_schema_index(schemas))
    if allowed_names is not None and name not in allowed_names:
        raise SchemaValidationError("unknown_tool", f"Outil inconnu ou non autorisé : {name!r}.")
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        raise SchemaValidationError(
            "invalid_tool_arguments",
            "Les arguments d'un outil doivent être un objet JSON.",
        )
    try:
        decision = ToolCallDecision(name=name, arguments=arguments)
    except ValidationError:
        raise SchemaValidationError("invalid_tool_call", "Appel d'outil invalide.") from None
    if schemas is not None:
        function = _schema_index(schemas).get(name)
        if function is None:
            raise SchemaValidationError("unknown_tool", f"Outil inconnu ou non autorisé : {name!r}.")
        _validate_arguments(function, decision.arguments)
    return decision


def validate_chart_spec(chart: Any) -> dict[str, Any]:
    """Validate a chart dict against the Visualization Engine schema."""
    if not isinstance(chart, dict):
        raise SchemaValidationError(
            "invalid_chart_spec", "Spécification de graphique invalide."
        )
    try:
        return _validate_visualization_chart_spec(chart)
    except ChartSpecError as error:
        raise SchemaValidationError("invalid_chart_spec", str(error)) from None


class CorrectionReply(BaseModel):
    """Structured output requested for the single correction attempt."""

    model_config = ConfigDict(extra="forbid")

    reply: str = Field(min_length=1, max_length=4000)


CORRECTION_SCHEMA: dict[str, Any] = CorrectionReply.model_json_schema()
CORRECTION_SCHEMA["additionalProperties"] = False


__all__ = [
    "CORRECTION_SCHEMA",
    "ChartPoint",
    "ChartSeries",
    "ChartSpec",
    "CorrectionReply",
    "SchemaValidationError",
    "ToolCallDecision",
    "validate_chart_spec",
    "validate_tool_decision",
]
