"""African Development Bank activity data published through IATI."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from typing import Any

import dlt
import httpx

from ingest.config import (
    AFDB,
    AFDB_INDICATORS_BY_CODE,
)
from pipeline.config import AFRICAN_COUNTRIES


Fetch = Callable[[str, Mapping[str, str | int]], object]

_MAX_RETRIES = 3
_BASE_DELAY_SECONDS = 2

AFDB_COLUMNS = {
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


class AFDBResponseError(RuntimeError):
    """Raised when the AfDB endpoint returns invalid JSON."""


def resolve_indicator_codes(
    requested: list[str] | tuple[str, ...] | None,
) -> tuple[str, ...]:
    """Validate and deduplicate configured AfDB indicator codes."""
    if requested is None:
        return tuple(AFDB_INDICATORS_BY_CODE)
    cleaned = tuple(dict.fromkeys(requested))
    missing = [code for code in cleaned if code not in AFDB_INDICATORS_BY_CODE]
    if missing:
        msg = f"Unknown AfDB indicator codes: {missing}"
        raise ValueError(msg)
    return cleaned


def _fetch_afdb_json(
    url: str,
    params: Mapping[str, str | int] | None = None,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Fetch JSON with backoff."""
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
                    raise AFDBResponseError(msg)
                return payload
            except (httpx.HTTPError, ValueError) as err:
                last_error = err
                if attempt == _MAX_RETRIES:
                    break
                time.sleep(_BASE_DELAY_SECONDS * (2 ** (attempt - 1)))
        msg = f"Failed to fetch AfDB payload after {_MAX_RETRIES} attempts: {last_error}"
        raise AFDBResponseError(msg) from last_error
    finally:
        if owns_client:
            http.close()


def parse_afdb_data(
    payload: Mapping[str, Any],
    target_indicator: str,
    indicator_name: str,
    unit: str,
) -> list[dict[str, Any]]:
    """Parse AfDB data array into normalized observation rows."""
    if not payload:
        return []

    data_items = payload.get("data") or payload.get("records")
    if not isinstance(data_items, list):
        return []

    african_set = set(AFRICAN_COUNTRIES.keys())
    records: list[dict[str, Any]] = []

    for item in data_items:
        if not isinstance(item, dict):
            continue

        iso3 = item.get("CountryCode") or item.get("ISO3") or item.get("iso3")
        if not iso3:
            continue
        iso3 = str(iso3).strip().upper()

        if iso3 not in african_set:
            continue

        year_val = item.get("Year") or item.get("Date")
        if not year_val:
            continue
        try:
            year = int(str(year_val)[:4])
        except ValueError:
            continue

        raw_val = item.get("Value") or item.get("IndicatorValue")
        if raw_val is None:
            continue
        try:
            val = float(raw_val)
        except (ValueError, TypeError):
            continue

        country_name = AFRICAN_COUNTRIES[iso3]["name"]

        records.append({
            "country_iso3": iso3,
            "country_name": country_name,
            "indicator_code": target_indicator,
            "indicator_name": indicator_name,
            "year": year,
            "value": val,
            "unit": unit,
            "frequency": "A",
            "is_forecast": False,
            "source": AFDB.key,
        })

    return records


@dlt.resource(
    name="afdb_observations",
    write_disposition="merge",
    primary_key=("country_iso3", "indicator_code", "year"),
    columns=AFDB_COLUMNS,
)
def afdb_observations_resource(
    indicator_codes: Sequence[str] | None = None,
    fetch_fn: Fetch = _fetch_afdb_json,
) -> Iterator[list[dict[str, Any]]]:
    """dlt resource yielding validated AfDB socio-economic observations."""
    resolved_codes = resolve_indicator_codes(
        list(indicator_codes) if indicator_codes is not None else None
    )

    for code in resolved_codes:
        meta = AFDB_INDICATORS_BY_CODE[code]
        if fetch_fn is _fetch_afdb_json:
            if code == "IATI_ACTIVITY_STARTS":
                from ingest.sources.public_data import afdb_rows

                yield afdb_rows(meta, fetch_fn)
            continue
        endpoint = f"{AFDB.base_url}/data/AFDB/{code}"
        try:
            payload = fetch_fn(endpoint, {})
            if isinstance(payload, dict):
                rows = parse_afdb_data(payload, code, meta.name, meta.unit)
                if rows:
                    yield rows
        except Exception as exc:
            raise RuntimeError(f"AFDB extraction failed for {code}: {exc}") from exc
