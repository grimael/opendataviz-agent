"""Locale-aware formatting of numbers and units for chart specs and exports."""

from __future__ import annotations

from typing import Literal

Locale = Literal["fr", "en"]

DASH = "—"


def _check_locale(locale: str) -> Locale:
    if locale not in ("fr", "en"):
        raise ValueError(f"Locale inconnue : {locale!r} (fr ou en).")
    return locale  # type: ignore[return-value]


def format_number(
    value: float | int | None,
    *,
    locale: Locale | str = "fr",
    decimals: int = 2,
) -> str:
    """Format a number with locale grouping/decimal separators.

    French uses a narrow no-break space as thousands separator and a comma
    for decimals; English uses commas and a dot. Trailing zeros are trimmed.
    """
    if value is None:
        return DASH
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("valeur numérique attendue")
    if value != value or value in (float("inf"), float("-inf")):
        return DASH
    loc = _check_locale(locale)
    grouping = "\u202f" if loc == "fr" else ","
    decimal_sep = "," if loc == "fr" else "."
    if isinstance(value, int) or float(value).is_integer():
        text = f"{int(value):,}".replace(",", grouping)
        return text
    places = max(0, int(decimals))
    text = f"{float(value):,.{places}f}"
    integer, _, fraction = text.partition(".")
    fraction = fraction.rstrip("0")
    integer = integer.replace(",", grouping)
    if not fraction:
        return integer
    return f"{integer}{decimal_sep}{fraction}"


def format_value(
    value: float | int | None,
    unit: str | None = None,
    *,
    locale: Locale | str = "fr",
    decimals: int = 2,
) -> str:
    """Format a value with its unit (percent signs and currency included)."""
    if value is None:
        return DASH
    text = format_number(value, locale=locale, decimals=decimals)
    unit = (unit or "").strip()
    if not unit:
        return text
    if unit == "%":
        return f"{text} %"
    return f"{text} {unit}"


def format_period(year_from: int | None, year_to: int | None) -> str | None:
    """Small helper for explicit chart periods."""
    if year_from is None and year_to is None:
        return None
    if year_from is not None and year_to is not None:
        if year_from == year_to:
            return str(year_from)
        return f"{year_from}–{year_to}"
    return str(year_from if year_from is not None else year_to)


__all__ = ["DASH", "Locale", "format_number", "format_period", "format_value"]
