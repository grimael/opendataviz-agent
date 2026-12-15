"""Pandera schemas for the Phase 1 raw observation contracts."""

from __future__ import annotations

from typing import Any, Iterable

import pandas as pd
import pandera.pandas as pa
from pandera.pandas import Check, Column, DataFrameSchema


class IngestValidationError(RuntimeError):
    """Raised when raw rows violate the source contract."""


_COMMON_COLUMNS = {
    "country_iso3": Column(
        str,
        checks=[
            Check.str_length(min_value=3, max_value=3),
            Check.str_matches(r"^[A-Z]{3}$"),
        ],
        nullable=False,
    ),
    "country_name": Column(str, nullable=False),
    "indicator_code": Column(str, Check.str_length(min_value=1), nullable=False),
    "indicator_name": Column(str, nullable=False),
    "year": Column(
        int,
        checks=[Check.ge(1900), Check.le(2100)],
        nullable=False,
    ),
    "value": Column(float, nullable=True),
    "unit": Column(str, nullable=True),
}

WORLD_BANK_SCHEMA = DataFrameSchema(
    {
        **_COMMON_COLUMNS,
        "obs_status": Column(str, nullable=True, required=False),
        "decimal": Column(int, nullable=True, required=False),
    },
    strict=False,
    coerce=True,
)

IMF_WEO_SCHEMA = DataFrameSchema(
    {
        **_COMMON_COLUMNS,
        "frequency": Column(str, Check.isin(["A"]), nullable=False),
        "is_forecast": Column(bool, coerce=False, nullable=False),
        "source": Column(str, Check.isin(["imf"]), nullable=False),
    },
    strict=False,
    coerce=True,
)

_SCHEMAS = {
    "worldbank": WORLD_BANK_SCHEMA,
    "imf": IMF_WEO_SCHEMA,
}


def validate_observations(
    rows: Iterable[dict[str, Any]],
    *,
    source_key: str,
) -> pd.DataFrame:
    """Validate normalized rows and return the typed DataFrame.

    Raises:
        IngestValidationError: when at least one row violates the schema.
    """
    schema = _SCHEMAS.get(source_key)
    if schema is None:
        raise IngestValidationError(f"Unknown source contract: {source_key!r}")

    frame = pd.DataFrame(list(rows))
    if frame.empty:
        return frame

    try:
        return schema.validate(frame, lazy=True)
    except pa.errors.SchemaErrors as exc:
        failure_count = len(exc.failure_cases)
        raise IngestValidationError(
            f"{failure_count} row(s) violate the {source_key} contract: "
            f"{exc.failure_cases.head(5).to_dict('records')}"
        ) from exc
