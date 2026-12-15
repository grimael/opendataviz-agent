"""World Bank WDI resource for dlt."""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterator, Mapping
from typing import Any

import dlt
import httpx

from ingest.config import WORLD_BANK_WDI
from pipeline.config import (
    AFRICAN_COUNTRIES,
    INDICATORS,
    WB_PER_PAGE,
)


Fetch = Callable[[str, Mapping[str, str | int]], object]

_ISO3 = re.compile(r"^[A-Z]{3}$")
_MAX_RETRIES = 3
_BASE_DELAY_SECONDS = 2

WDI_COLUMNS = {
    "country_iso3": {
        "data_type": "text",
        "nullable": False,
    },
    "country_name": {
        "data_type": "text",
        "nullable": False,
    },
    "indicator_code": {
        "data_type": "text",
        "nullable": False,
    },
    "indicator_name": {
        "data_type": "text",
        "nullable": False,
    },
    "year": {
        "data_type": "bigint",
        "nullable": False,
    },
    "value": {
        "data_type": "double",
        "nullable": True,
    },
    "unit": {
        "data_type": "text",
        "nullable": True,
    },
    "obs_status": {
        "data_type": "text",
        "nullable": True,
    },
    "decimal": {
        "data_type": "bigint",
        "nullable": True,
    },
}


class WorldBankResponseError(RuntimeError):
    """Raised when the WDI API returns an invalid payload."""


def resolve_indicator_codes(
    requested: list[str] | tuple[str, ...] | None,
) -> tuple[str, ...]:
    """Resolve WDI codes or existing short names to WDI codes."""
    if requested is None:
        return tuple(INDICATORS)

    by_short_name = {
        metadata["short"].lower(): code
        for code, metadata in INDICATORS.items()
    }

    resolved: list[str] = []
    unknown: list[str] = []

    for raw_value in requested:
        value = raw_value.strip()
        if not value:
            continue

        if value in INDICATORS:
            code = value
        else:
            code = by_short_name.get(value.lower())

        if code is None:
            unknown.append(value)
        elif code not in resolved:
            resolved.append(code)

    if unknown:
        raise ValueError(
            "Unknown World Bank indicators: "
            + ", ".join(sorted(unknown))
        )

    if not resolved:
        raise ValueError("At least one indicator is required")

    return tuple(resolved)


def _fetch_with_retry(
    client: httpx.Client,
    url: str,
    params: Mapping[str, str | int],
) -> object:
    last_error: httpx.HTTPError | None = None

    for attempt in range(_MAX_RETRIES):
        try:
            response = client.get(url, params=params)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPError as exc:
            last_error = exc
            if attempt + 1 < _MAX_RETRIES:
                time.sleep(_BASE_DELAY_SECONDS * (2**attempt))

    raise WorldBankResponseError(
        f"World Bank request failed after {_MAX_RETRIES} attempts"
    ) from last_error


def _decode_page(
    payload: object,
    *,
    requested_page: int,
) -> tuple[int, list[Mapping[str, Any]]]:
    if not isinstance(payload, list) or len(payload) != 2:
        raise WorldBankResponseError(
            "Expected [metadata, records] from the World Bank API"
        )

    metadata, raw_records = payload

    if not isinstance(metadata, Mapping):
        raise WorldBankResponseError(
            "World Bank page metadata is missing"
        )

    if raw_records is None:
        records: list[Mapping[str, Any]] = []
    elif isinstance(raw_records, list) and all(
        isinstance(record, Mapping)
        for record in raw_records
    ):
        records = raw_records
    else:
        raise WorldBankResponseError(
            "World Bank page records are not a list of objects"
        )

    try:
        total_pages = int(metadata.get("pages", 1))
    except (TypeError, ValueError) as exc:
        raise WorldBankResponseError(
            "World Bank page count is invalid"
        ) from exc

    if total_pages < requested_page:
        raise WorldBankResponseError(
            "World Bank page count is lower than the current page"
        )

    return total_pages, records


def normalise_record(
    record: Mapping[str, Any],
    *,
    expected_indicator: str,
) -> dict[str, Any] | None:
    """Normalise one WDI record, excluding non-target aggregates."""
    iso3 = str(record.get("countryiso3code") or "").upper()

    if (
        not _ISO3.fullmatch(iso3)
        or iso3 not in AFRICAN_COUNTRIES
    ):
        return None

    raw_indicator = record.get("indicator")
    indicator = (
        raw_indicator
        if isinstance(raw_indicator, Mapping)
        else {}
    )
    indicator_code = str(
        indicator.get("id") or expected_indicator
    )

    if indicator_code != expected_indicator:
        raise WorldBankResponseError(
            "World Bank response contains an unexpected indicator: "
            f"{indicator_code}"
        )

    raw_year = record.get("date")
    try:
        year = int(str(raw_year))
    except (TypeError, ValueError) as exc:
        raise WorldBankResponseError(
            f"Invalid WDI year: {raw_year!r}"
        ) from exc

    raw_value = record.get("value")
    try:
        value = (
            None
            if raw_value is None
            else float(raw_value)
        )
    except (TypeError, ValueError) as exc:
        raise WorldBankResponseError(
            f"Invalid WDI value: {raw_value!r}"
        ) from exc

    raw_decimal = record.get("decimal")
    try:
        decimal = (
            None
            if raw_decimal in (None, "")
            else int(raw_decimal)
        )
    except (TypeError, ValueError) as exc:
        raise WorldBankResponseError(
            f"Invalid WDI decimal: {raw_decimal!r}"
        ) from exc

    raw_country = record.get("country")
    country = (
        raw_country
        if isinstance(raw_country, Mapping)
        else {}
    )

    return {
        "country_iso3": iso3,
        "country_name": str(
            country.get("value")
            or AFRICAN_COUNTRIES[iso3]["name"]
        ),
        "indicator_code": indicator_code,
        "indicator_name": str(
            indicator.get("value")
            or INDICATORS[indicator_code]["name"]
        ),
        "year": year,
        "value": value,
        "unit": str(record.get("unit") or ""),
        "obs_status": str(record.get("obs_status") or ""),
        "decimal": decimal,
    }


def _iter_indicator(
    *,
    indicator_code: str,
    start_year: int,
    end_year: int,
    fetch: Fetch,
) -> Iterator[dict[str, Any]]:
    countries = ";".join(AFRICAN_COUNTRIES)
    endpoint = WORLD_BANK_WDI.endpoint_template.format(
        countries=countries,
        indicator=indicator_code,
    )

    page = 1
    total_pages = 1

    while page <= total_pages:
        params: dict[str, str | int] = {
            "format": "json",
            "date": f"{start_year}:{end_year}",
            "per_page": WB_PER_PAGE,
            "page": page,
        }
        payload = fetch(endpoint, params)
        total_pages, records = _decode_page(
            payload,
            requested_page=page,
        )

        for record in records:
            normalised = normalise_record(
                record,
                expected_indicator=indicator_code,
            )
            if normalised is not None:
                yield normalised

        page += 1


@dlt.resource(
    name="observations",
    write_disposition="append",
    columns=WDI_COLUMNS,
)
def worldbank_resource(
    *,
    start_year: int,
    end_year: int,
    indicator_codes: list[str] | tuple[str, ...] | None = None,
    fetch: Fetch | None = None,
) -> Iterator[dict[str, Any]]:
    """Yield normalised, paginated WDI observations."""
    if start_year > end_year:
        raise ValueError(
            "start_year must be lower than or equal to end_year"
        )

    resolved_indicators = resolve_indicator_codes(
        indicator_codes
    )

    if fetch is not None:
        for indicator_code in resolved_indicators:
            yield from _iter_indicator(
                indicator_code=indicator_code,
                start_year=start_year,
                end_year=end_year,
                fetch=fetch,
            )
        return

    with httpx.Client(
        timeout=60.0,
        follow_redirects=True,
    ) as client:

        def default_fetch(
            url: str,
            params: Mapping[str, str | int],
        ) -> object:
            return _fetch_with_retry(client, url, params)

        for indicator_code in resolved_indicators:
            yield from _iter_indicator(
                indicator_code=indicator_code,
                start_year=start_year,
                end_year=end_year,
                fetch=default_fetch,
            )
