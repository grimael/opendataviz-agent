"""WHO (World Health Organization) Global Health Observatory API connector."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from typing import Any

import dlt
import httpx

from ingest.config import (
    WHO,
    WHO_INDICATORS_BY_CODE,
)
from pipeline.config import AFRICAN_COUNTRIES


Fetch = Callable[[str, Mapping[str, str | int]], object]

_MAX_RETRIES = 3
_BASE_DELAY_SECONDS = 2

WHO_COLUMNS = {
    "country_iso3": {"data_type": "text", "nullable": False},
    "country_name": {"data_type": "text", "nullable": False},
    "indicator_code": {"data_type": "text", "nullable": False},
    "indicator_name": {"data_type": "text", "nullable": False},
    "year": {"data_type": "bigint", "nullable": False},
    "value": {"data_type": "double", "nullable": True},
    "unit": {"data_type": "text", "nullable": False},
    "frequency": {"data_type": "text", "nullable": False},
    "is_forecast": {"data_type": "bool", "nullable": False},
    "source": {"data_type": "text", "nullable": False},
}


class WHOResponseError(RuntimeError):
    """Raised when the WHO GHO endpoint returns invalid OData/JSON."""


def resolve_indicator_codes(
    requested: list[str] | tuple[str, ...] | None,
) -> tuple[str, ...]:
    """Validate and deduplicate configured WHO indicator codes."""
    if requested is None:
        return tuple(WHO_INDICATORS_BY_CODE)
    cleaned = tuple(dict.fromkeys(requested))
    missing = [code for code in cleaned if code not in WHO_INDICATORS_BY_CODE]
    if missing:
        msg = f"Unknown WHO indicator codes: {missing}"
        raise ValueError(msg)
    return cleaned


def _fetch_who_json(
    url: str,
    params: Mapping[str, str | int] | None = None,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Fetch OData/JSON from WHO GHO with retry logic."""
    owns_client = client is None
    http = client or httpx.Client(timeout=90.0)
    try:
        last_error: Exception | None = None
        for attempt in range(1, _MAX_RETRIES + 1):
            try:
                response = http.get(url, params=params)
                if response.status_code == 404:
                    return {}
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, dict):
                    msg = f"Expected JSON object from {url}, got {type(payload).__name__}"
                    raise WHOResponseError(msg)
                return payload
            except (httpx.HTTPError, ValueError) as err:
                last_error = err
                if attempt == _MAX_RETRIES:
                    break
                time.sleep(_BASE_DELAY_SECONDS * (2 ** (attempt - 1)))
        msg = f"Failed to fetch WHO payload after {_MAX_RETRIES} attempts: {last_error}"
        raise WHOResponseError(msg) from last_error
    finally:
        if owns_client:
            http.close()


def parse_who_data(
    payload: Mapping[str, Any],
    target_indicator: str,
    indicator_name: str,
    unit: str,
) -> list[dict[str, Any]]:
    """Parse WHO GHO value list into normalized observation rows."""
    if not payload:
        return []

    values = payload.get("value")
    if not isinstance(values, list):
        return []

    african_set = set(AFRICAN_COUNTRIES.keys())
    records: list[dict[str, Any]] = []

    for item in values:
        if not isinstance(item, dict):
            continue
        if item.get("Dim1Type") == "SEX" and item.get("Dim1") not in {"BTSX", "SEX_BTSX"}:
            continue

        iso3 = item.get("SpatialDim") or item.get("Country")
        if not iso3:
            continue
        iso3 = str(iso3).strip().upper()

        if iso3 not in african_set:
            continue

        time_dim = item.get("TimeDim") or item.get("Year")
        if not time_dim:
            continue
        try:
            year = int(str(time_dim)[:4])
        except ValueError:
            continue

        raw_val = item.get("NumericValue")
        if raw_val is None:
            raw_val = item.get("Value")
        if raw_val is None:
            continue
        try:
            num_val = float(raw_val)
        except (ValueError, TypeError):
            continue

        country_name = AFRICAN_COUNTRIES[iso3]["name"]

        records.append({
            "country_iso3": iso3,
            "country_name": country_name,
            "indicator_code": target_indicator,
            "indicator_name": indicator_name,
            "year": year,
            "value": num_val,
            "unit": unit,
            "frequency": "A",
            "is_forecast": False,
            "source": WHO.key,
        })

    return records


@dlt.resource(
    name="who_observations",
    write_disposition="merge",
    primary_key=("country_iso3", "indicator_code", "year"),
    columns=WHO_COLUMNS,
)
def who_observations_resource(
    indicator_codes: Sequence[str] | None = None,
    fetch_fn: Fetch = _fetch_who_json,
) -> Iterator[list[dict[str, Any]]]:
    """dlt resource yielding validated WHO Global Health Observatory observations."""
    resolved_codes = resolve_indicator_codes(
        list(indicator_codes) if indicator_codes is not None else None
    )

    for code in resolved_codes:
        meta = WHO_INDICATORS_BY_CODE[code]
        indicator = "GHED_CHEGDP_SHA2011" if code == "GHED_CHE_GDP_SHA2011" else code
        endpoint = f"{WHO.base_url}/{indicator}"
        try:
            payload = fetch_fn(endpoint, {"$filter": "SpatialDimType eq 'COUNTRY'"})
            if isinstance(payload, dict):
                rows = parse_who_data(payload, code, meta.name, meta.unit)
                if rows:
                    yield rows
        except Exception as exc:
            raise RuntimeError(f"WHO extraction failed for {code}: {exc}") from exc
