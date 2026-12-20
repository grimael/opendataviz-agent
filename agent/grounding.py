"""Post-generation numeric grounding: every digit in the reply must trace to a
tool result (or the user's own question / tool arguments).

Design choices (documented limits):
- rounded displays are accepted (``12,5 %`` matches ``12.468`` with 0.5 ULP of
  the displayed precision);
- French/English number formatting is parsed (spaces as thousands separators,
  comma or dot decimals, ``%``, ``million(s)``/``milliard(s)``/``billion(s)``);
- percentages may match either a percent-valued indicator (``12.46``) or a
  ratio (``0.1246`` * 100);
- numbers embedded in identifiers (`CO2`, `ISO3`) are ignored; numbers spelled
  out in words (``deux``, ``three``) are not checked.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

_NUMBER_RE = re.compile(
    r"(?<![\dA-Za-z_])"
    r"(-?\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[.,]\d+)?|-?\d+(?:[.,]\d+)?)"
    r"(?![\dA-Za-z_])"
    r"(?P<suffix>\s*(?:%|percent\b|pour\s+cent\b|milliards?\b|millions?\b|billions?\b|thousands?\b|bn\b|mn\b|k\b))?",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class NumericClaim:
    raw: str
    mantissa: float
    decimals: int
    is_percent: bool
    multiplier: float

    @property
    def expanded(self) -> float:
        return self.mantissa * self.multiplier


@dataclass(frozen=True)
class GroundingReport:
    checked: int
    ungrounded: tuple[str, ...]

    @property
    def grounded(self) -> bool:
        return not self.ungrounded


def _parse_claim(match: re.Match[str]) -> NumericClaim:
    raw_number = match.group(1)
    suffix = (match.group("suffix") or "").strip().lower()
    is_percent = "%" in suffix or "percent" in suffix or "pour cent" in suffix
    multiplier = 1.0
    if any(word in suffix for word in ("milliard", "billion", "bn")):
        multiplier = 1e9
    elif any(word in suffix for word in ("million", "mn")):
        multiplier = 1e6
    elif any(word in suffix for word in ("mille", "thousand")) or suffix == "k":
        multiplier = 1e3

    cleaned = raw_number.replace(" ", "").replace("\u00a0", "").replace("\u202f", "")
    cleaned = cleaned.replace(",", ".")
    if "." in cleaned:
        decimals = len(cleaned.split(".", 1)[1])
    else:
        decimals = 0
    try:
        mantissa = float(cleaned)
    except ValueError:
        mantissa = 0.0
    return NumericClaim(
        raw=match.group(0).strip(),
        mantissa=mantissa,
        decimals=decimals,
        is_percent=is_percent,
        multiplier=multiplier,
    )


def extract_numeric_claims(text: str | None) -> list[NumericClaim]:
    """Parse numeric tokens in *text* (ordered, with formatting metadata)."""
    if not text:
        return []
    normalized = text.replace("\u2212", "-")
    return [_parse_claim(match) for match in _NUMBER_RE.finditer(normalized)]


class GroundingReferences:
    """Values that the reply is allowed to cite for the current turn."""

    def __init__(self) -> None:
        self._values: list[float] = []

    def add_number(self, value: float) -> None:
        self._values.append(float(value))

    def add_text(self, text: str | None) -> None:
        for claim in extract_numeric_claims(text):
            self._values.append(claim.mantissa)
            if claim.multiplier != 1.0:
                self._values.append(claim.expanded)

    def add_payload(self, payload: Any) -> None:
        """Recursively collect numeric fields, string numbers, list lengths."""
        if isinstance(payload, bool) or payload is None:
            return
        if isinstance(payload, (int, float)):
            self.add_number(payload)
            return
        if isinstance(payload, str):
            self.add_text(payload)
            return
        if isinstance(payload, dict):
            for key, value in payload.items():
                if isinstance(key, str):
                    # Keys are labels/codes; only harvest numbers from keys if
                    # they are pure data fields (e.g. {"2022": 12.0}).
                    self.add_text(key)
                self.add_payload(value)
            return
        if isinstance(payload, (list, tuple, set)):
            self.add_number(len(payload))
            for item in payload:
                self.add_payload(item)

    @property
    def values(self) -> tuple[float, ...]:
        return tuple(self._values)

    def __len__(self) -> int:
        return len(self._values)

    def matches(self, claim: NumericClaim) -> bool:
        tolerance = 0.5 * (10.0 ** -claim.decimals) + 1e-9
        options: list[tuple[float, float]] = [
            (claim.mantissa, tolerance),
            (claim.expanded, tolerance * claim.multiplier),
        ]
        for value, tol in options:
            for reference in self._values:
                if abs(reference - value) <= tol:
                    return True
                if claim.is_percent:
                    if abs(reference * 100.0 - value) <= tol:
                        return True
                    if abs(reference / 100.0 - value) <= max(tol, 1e-9):
                        return True
        return False

    def check(self, reply: str | None) -> GroundingReport:
        claims = extract_numeric_claims(reply)
        ungrounded = tuple(
            claim.raw for claim in claims if not self.matches(claim)
        )
        return GroundingReport(checked=len(claims), ungrounded=ungrounded)


def validate_reply(reply: str | None, references: GroundingReferences) -> GroundingReport:
    return references.check(reply)


def build_references(
    tool_results: Iterable[Any] = (),
    tool_args: Iterable[Any] = (),
    question: str | None = None,
) -> GroundingReferences:
    references = GroundingReferences()
    for result in tool_results:
        references.add_payload(result)
    for args in tool_args:
        references.add_payload(args)
    references.add_text(question)
    return references


__all__ = [
    "GroundingReferences",
    "GroundingReport",
    "NumericClaim",
    "build_references",
    "extract_numeric_claims",
    "validate_reply",
]
