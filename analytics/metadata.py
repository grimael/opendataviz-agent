"""Standard result metadata: unit, provenance status, imputation and warnings."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from .formulas import NATURE_IMPUTED, NATURE_PROJECTED


def build_metadata(
    unit: str | None = None,
    *,
    natures: Iterable[str] | None = None,
    total: int | None = None,
    imputed: int | None = None,
    series_incomplete: bool = False,
    missing_years: dict[str, list[int]] | None = None,
    warnings: Iterable[str] = (),
    projected_reliable: bool = False,
    units: dict[str, str | None] | None = None,
) -> dict[str, Any]:
    """Build the uniform metadata block attached to analytical results.

    ``status`` is one of ``observed``, ``imputed``, ``mixed``, ``projected_reliable``
    or ``unknown``. ``imputation_rate`` is the share of imputed values among the
    values actually used by the result.
    """
    nature_list = list(natures or [])
    if total is None:
        total = len(nature_list)
    if imputed is None:
        imputed = sum(1 for nature in nature_list if nature == NATURE_IMPUTED)
    imputed = max(0, min(int(imputed), int(total)))
    total = max(0, int(total))
    rate = round(imputed / total, 4) if total else 0.0

    if projected_reliable:
        status = "projected_reliable"
    elif total == 0:
        status = "unknown"
    elif imputed == 0:
        status = "observed"
    elif imputed == total:
        status = "imputed"
    else:
        status = "mixed"

    messages = list(warnings or ())
    if projected_reliable:
        messages.append(
            "Projections fiables uniquement (is_reliable = true) : ce sont des "
            "estimations, pas des observations."
        )
    if imputed:
        messages.append(
            f"Taux d'imputation : {rate * 100:.1f} % ({imputed} valeur(s) "
            f"imputée(s) sur {total}). Les valeurs imputées ne sont pas des "
            "observations directes."
        )
    if series_incomplete:
        detail = ""
        if missing_years:
            parts = [
                f"{label} : {years}"
                for label, years in missing_years.items()
                if years
            ]
            if parts:
                detail = " Années manquantes — " + " ; ".join(parts) + "."
        messages.append(f"Série incomplète.{detail}")

    metadata: dict[str, Any] = {
        "unit": unit,
        "status": status,
        "imputation_rate": rate,
        "imputed_values": imputed,
        "total_values": total,
        "series_incomplete": bool(series_incomplete),
        "warnings": messages,
    }
    if units is not None:
        metadata["units"] = dict(units)
    if missing_years:
        metadata["missing_years"] = {
            label: list(years)
            for label, years in missing_years.items()
            if years
        }
    return metadata


def merge_metadata(
    *metadatas: dict[str, Any] | None,
) -> dict[str, Any]:
    """Combine metadata blocks (e.g. scatter = correlation + two units)."""
    present = [item for item in metadatas if item]
    warnings: list[str] = []
    for item in present:
        for warning in item.get("warnings", []):
            if warning not in warnings:
                warnings.append(warning)
    units: dict[str, str | None] = {}
    for item in present:
        units.update(item.get("units", {}) or {})
    return {
        "unit": next((item.get("unit") for item in present if item.get("unit")), None),
        "units": units,
        "status": next(
            (item.get("status") for item in present if item.get("status")),
            "unknown",
        ),
        "imputation_rate": max(
            (item.get("imputation_rate", 0.0) for item in present), default=0.0
        ),
        "series_incomplete": any(
            item.get("series_incomplete", False) for item in present
        ),
        "warnings": warnings,
    }


__all__ = ["build_metadata", "merge_metadata", "NATURE_PROJECTED"]
