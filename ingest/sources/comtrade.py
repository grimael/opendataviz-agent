"""UN Comtrade (Commodity Trade Statistics) API connector."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from typing import Any

import dlt
import httpx

from ingest.config import (
    COMTRADE,
    COMTRADE_INDICATORS_BY_CODE,
)
from pipeline.config import AFRICAN_COUNTRIES
from ingest.sources.public_data import AFRICAN_M49


Fetch = Callable[[str, Mapping[str, str | int]], object]

_MAX_RETRIES = 3
_BASE_DELAY_SECONDS = 2

COMTRADE_COLUMNS = {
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


class COMTRADEResponseError(RuntimeError):
    """Raised when the UN Comtrade endpoint returns invalid JSON."""


def resolve_indicator_codes(
    requested: list[str] | tuple[str, ...] | None,
) -> tuple[str, ...]:
    """Validate and deduplicate configured COMTRADE indicator codes."""
    if requested is None:
        return tuple(COMTRADE_INDICATORS_BY_CODE)
    cleaned = tuple(dict.fromkeys(requested))
    missing = [code for code in cleaned if code not in COMTRADE_INDICATORS_BY_CODE]
    if missing:
        msg = f"Unknown COMTRADE indicator codes: {missing}"
        raise ValueError(msg)
    return cleaned


def _fetch_comtrade_json(
    url: str,
    params: Mapping[str, str | int] | None = None,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Fetch JSON with retry logic."""
    owns_client = client is None
    http = client or httpx.Client(timeout=45.0)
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
                    raise COMTRADEResponseError(msg)
                return payload
            except (httpx.HTTPError, ValueError) as err:
                last_error = err
                if attempt == _MAX_RETRIES:
                    break
                time.sleep(_BASE_DELAY_SECONDS * (2 ** (attempt - 1)))
        msg = f"Failed to fetch COMTRADE payload after {_MAX_RETRIES} attempts: {last_error}"
        raise COMTRADEResponseError(msg) from last_error
    finally:
        if owns_client:
            http.close()


def parse_comtrade_data(
    payload: Mapping[str, Any],
    target_indicator: str,
    indicator_name: str,
    unit: str,
) -> list[dict[str, Any]]:
    """Parse UN Comtrade data array into normalized observation rows."""
    if not payload:
        return []

    data_items = payload.get("data")
    if not isinstance(data_items, list):
        return []

    african_set = set(AFRICAN_COUNTRIES.keys())
    records: list[dict[str, Any]] = []

    for item in data_items:
        if not isinstance(item, dict):
            continue

        iso3 = item.get("reporterISO") or item.get("iso3") or AFRICAN_M49.get(item.get("reporterCode"))
        if not iso3:
            continue
        iso3 = str(iso3).strip().upper()

        if iso3 not in african_set:
            continue

        year_val = item.get("period") or item.get("year")
        if not year_val:
            continue
        try:
            year = int(str(year_val)[:4])
        except ValueError:
            continue

        raw_val = item.get("primaryValue")
        if raw_val is None:
            raw_val = item.get("tradeValue")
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
            "source": COMTRADE.key,
        })

    return records


@dlt.resource(
    name="comtrade_observations",
    write_disposition="merge",
    primary_key=("country_iso3", "indicator_code", "year"),
    columns=COMTRADE_COLUMNS,
)
def comtrade_observations_resource(
    indicator_codes: Sequence[str] | None = None,
    fetch_fn: Fetch = _fetch_comtrade_json,
) -> Iterator[list[dict[str, Any]]]:
    """dlt resource yielding validated UN Comtrade merchandise trade observations."""
    resolved_codes = resolve_indicator_codes(
        list(indicator_codes) if indicator_codes is not None else None
    )

    from datetime import UTC, datetime

    latest_year = datetime.now(UTC).year - 1
    endpoint = f"{COMTRADE.base_url}/preview/C/A/HS"
    reporter_codes = list(AFRICAN_M49)
    trade = {"TOTAL_EXPORT": {}, "TOTAL_IMPORT": {}}
    for code, flow in (("TOTAL_EXPORT", "X"), ("TOTAL_IMPORT", "M")):
        if code not in resolved_codes and "TRADE_BALANCE" not in resolved_codes:
            continue
        meta = COMTRADE_INDICATORS_BY_CODE[code]
        for year in range(latest_year - 2, latest_year + 1):
            for offset in range(0, len(reporter_codes), 10):
                payload = fetch_fn(endpoint, {
                    "flowCode": flow, "partnerCode": "0", "partner2Code": "0",
                    "cmdCode": "TOTAL", "customsCode": "C00", "motCode": "0",
                    "reporterCode": ",".join(map(str, reporter_codes[offset:offset + 10])),
                    "period": year,
                })
                for row in parse_comtrade_data(payload, code, meta.name, meta.unit):
                    trade[code][row["country_iso3"], row["year"]] = row
        if code in resolved_codes and trade[code]:
            yield list(trade[code].values())

    if "TRADE_BALANCE" in resolved_codes:
        meta = COMTRADE_INDICATORS_BY_CODE["TRADE_BALANCE"]
        exports, imports = trade["TOTAL_EXPORT"], trade["TOTAL_IMPORT"]
        yield [
            dict(exports[key], indicator_code=meta.code, indicator_name=meta.name,
                 value=exports[key]["value"] - imports[key]["value"])
            for key in exports.keys() & imports.keys()
        ]
