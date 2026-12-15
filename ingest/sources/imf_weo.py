"""IMF World Economic Outlook SDMX-JSON resource."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

import dlt
import httpx

from ingest.config import (
    IMF,
    IMF_WEO,
    IMF_WEO_INDICATORS_BY_CODE,
)
from pipeline.config import AFRICAN_COUNTRIES


Fetch = Callable[[str, Mapping[str, str | int]], object]

_MAX_RETRIES = 3
_BASE_DELAY_SECONDS = 2

WEO_COLUMNS = {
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
        "nullable": False,
    },
    "frequency": {
        "data_type": "text",
        "nullable": False,
    },
    "is_forecast": {
        "data_type": "bool",
        "nullable": False,
    },
    "source": {
        "data_type": "text",
        "nullable": False,
    },
}


class IMFWEOResponseError(RuntimeError):
    """Raised when the IMF WEO endpoint returns invalid SDMX-JSON."""


def resolve_indicator_codes(
    requested: list[str] | tuple[str, ...] | None,
) -> tuple[str, ...]:
    """Validate and deduplicate configured WEO indicator codes."""
    if requested is None:
        return tuple(IMF_WEO_INDICATORS_BY_CODE)

    resolved: list[str] = []
    unknown: list[str] = []

    for raw_value in requested:
        value = raw_value.strip().upper()
        if not value:
            continue

        if value not in IMF_WEO_INDICATORS_BY_CODE:
            unknown.append(raw_value.strip())
        elif value not in resolved:
            resolved.append(value)

    if unknown:
        raise ValueError(
            "Unknown IMF WEO indicators: "
            + ", ".join(sorted(unknown))
        )

    if not resolved:
        raise ValueError("At least one IMF WEO indicator is required")

    return tuple(resolved)


def _as_mapping(
    value: object,
    *,
    context: str,
) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise IMFWEOResponseError(
            f"Expected an object for {context}"
        )
    return value


def _as_sequence(
    value: object,
    *,
    context: str,
) -> Sequence[Any]:
    if not isinstance(value, list):
        raise IMFWEOResponseError(
            f"Expected a list for {context}"
        )
    return value


def _dimension_id(
    dimension: Mapping[str, Any],
    index: int,
    *,
    context: str,
) -> str:
    values = _as_sequence(
        dimension.get("values"),
        context=f"{context}.values",
    )

    try:
        value = _as_mapping(
            values[index],
            context=f"{context}.values[{index}]",
        )
    except IndexError as exc:
        raise IMFWEOResponseError(
            f"Dimension index out of range for {context}: {index}"
        ) from exc

    identifier = value.get("id")
    if not isinstance(identifier, str) or not identifier:
        raise IMFWEOResponseError(
            f"Missing dimension value id for {context}"
        )

    return identifier


def _decode_key(
    raw_key: object,
    *,
    expected_parts: int,
    context: str,
) -> tuple[int, ...]:
    parts = str(raw_key).split(":")

    if len(parts) != expected_parts:
        raise IMFWEOResponseError(
            f"Invalid {context} key: {raw_key!r}"
        )

    try:
        return tuple(int(part) for part in parts)
    except ValueError as exc:
        raise IMFWEOResponseError(
            f"Invalid {context} index: {raw_key!r}"
        ) from exc


def _find_dimension(
    dimensions: Sequence[Any],
    dimension_id: str,
    *,
    context: str,
) -> tuple[int, Mapping[str, Any]]:
    for position, raw_dimension in enumerate(dimensions):
        dimension = _as_mapping(
            raw_dimension,
            context=f"{context}[{position}]",
        )
        if dimension.get("id") == dimension_id:
            return position, dimension

    raise IMFWEOResponseError(
        f"Missing {dimension_id} dimension in {context}"
    )


def _parse_value(
    observation: object,
    *,
    context: str,
) -> float | None:
    if not isinstance(observation, list) or not observation:
        raise IMFWEOResponseError(
            f"Invalid observation for {context}"
        )

    raw_value = observation[0]
    if raw_value is None:
        return None

    if isinstance(raw_value, bool):
        raise IMFWEOResponseError(
            f"Invalid boolean observation for {context}"
        )

    try:
        return float(raw_value)
    except (TypeError, ValueError) as exc:
        raise IMFWEOResponseError(
            f"Invalid numeric observation for {context}: "
            f"{raw_value!r}"
        ) from exc


def parse_sdmx_json(
    payload: object,
    *,
    expected_indicator: str,
    start_year: int,
    end_year: int,
    vintage_year: int,
) -> Iterator[dict[str, Any]]:
    """Parse and normalise one IMF WEO SDMX-JSON payload."""
    root = _as_mapping(payload, context="payload")
    structure = _as_mapping(
        root.get("structure"),
        context="structure",
    )
    dimensions = _as_mapping(
        structure.get("dimensions"),
        context="structure.dimensions",
    )
    series_dimensions = _as_sequence(
        dimensions.get("series"),
        context="structure.dimensions.series",
    )
    observation_dimensions = _as_sequence(
        dimensions.get("observation"),
        context="structure.dimensions.observation",
    )

    country_position, country_dimension = _find_dimension(
        series_dimensions,
        "COUNTRY",
        context="structure.dimensions.series",
    )
    indicator_position, indicator_dimension = _find_dimension(
        series_dimensions,
        "INDICATOR",
        context="structure.dimensions.series",
    )
    frequency_position, frequency_dimension = _find_dimension(
        series_dimensions,
        "FREQUENCY",
        context="structure.dimensions.series",
    )
    time_position, time_dimension = _find_dimension(
        observation_dimensions,
        "TIME_PERIOD",
        context="structure.dimensions.observation",
    )

    data_sets = _as_sequence(
        root.get("dataSets"),
        context="dataSets",
    )
    if not data_sets:
        raise IMFWEOResponseError("IMF payload has no dataSets")

    data_set = _as_mapping(
        data_sets[0],
        context="dataSets[0]",
    )
    raw_series = data_set.get("series", {})
    series = _as_mapping(
        raw_series,
        context="dataSets[0].series",
    )

    indicator_config = IMF_WEO_INDICATORS_BY_CODE[
        expected_indicator
    ]

    for raw_series_key, raw_series_value in series.items():
        series_indexes = _decode_key(
            raw_series_key,
            expected_parts=len(series_dimensions),
            context="series",
        )
        country_iso3 = _dimension_id(
            country_dimension,
            series_indexes[country_position],
            context="COUNTRY",
        ).upper()
        indicator_code = _dimension_id(
            indicator_dimension,
            series_indexes[indicator_position],
            context="INDICATOR",
        )
        frequency = _dimension_id(
            frequency_dimension,
            series_indexes[frequency_position],
            context="FREQUENCY",
        )

        if indicator_code != expected_indicator:
            raise IMFWEOResponseError(
                "IMF response contains an unexpected indicator: "
                f"{indicator_code}"
            )

        if frequency != "A":
            raise IMFWEOResponseError(
                "IMF response contains an unexpected frequency: "
                f"{frequency}"
            )

        if country_iso3 not in AFRICAN_COUNTRIES:
            continue

        series_value = _as_mapping(
            raw_series_value,
            context=f"series[{raw_series_key!r}]",
        )
        observations = _as_mapping(
            series_value.get("observations", {}),
            context=(
                f"series[{raw_series_key!r}].observations"
            ),
        )

        for raw_observation_key, raw_observation in (
            observations.items()
        ):
            observation_indexes = _decode_key(
                raw_observation_key,
                expected_parts=len(observation_dimensions),
                context="observation",
            )
            raw_period = _dimension_id(
                time_dimension,
                observation_indexes[time_position],
                context="TIME_PERIOD",
            )

            try:
                year = int(raw_period)
            except ValueError as exc:
                raise IMFWEOResponseError(
                    f"Invalid annual TIME_PERIOD: {raw_period!r}"
                ) from exc

            if year < start_year or year > end_year:
                continue

            value = _parse_value(
                raw_observation,
                context=(
                    f"series {raw_series_key}, "
                    f"period {raw_observation_key}"
                ),
            )

            yield {
                "country_iso3": country_iso3,
                "country_name": AFRICAN_COUNTRIES[
                    country_iso3
                ]["name"],
                "indicator_code": indicator_code,
                "indicator_name": indicator_config.name,
                "year": year,
                "value": value,
                "unit": indicator_config.unit,
                "frequency": frequency,
                "is_forecast": year >= vintage_year,
                "source": IMF.key,
            }


def _fetch_with_retry(
    client: httpx.Client,
    url: str,
    params: Mapping[str, str | int],
) -> object:
    last_error: Exception | None = None

    for attempt in range(_MAX_RETRIES):
        try:
            response = client.get(url, params=params)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            last_error = exc
            if attempt + 1 < _MAX_RETRIES:
                time.sleep(_BASE_DELAY_SECONDS * (2**attempt))

    raise IMFWEOResponseError(
        f"IMF request failed after {_MAX_RETRIES} attempts"
    ) from last_error


def _iter_indicator(
    *,
    indicator_code: str,
    start_year: int,
    end_year: int,
    vintage_year: int,
    fetch: Fetch,
) -> Iterator[dict[str, Any]]:
    endpoint = IMF_WEO.endpoint_template.format(
        indicator=indicator_code
    )
    params: dict[str, str | int] = {
        "startPeriod": start_year,
        "endPeriod": end_year,
    }
    payload = fetch(endpoint, params)

    yield from parse_sdmx_json(
        payload,
        expected_indicator=indicator_code,
        start_year=start_year,
        end_year=end_year,
        vintage_year=vintage_year,
    )


@dlt.resource(
    name="observations",
    write_disposition="append",
    columns=WEO_COLUMNS,
)
def imf_weo_resource(
    *,
    start_year: int,
    end_year: int,
    indicator_codes: list[str] | tuple[str, ...] | None = None,
    vintage_year: int | None = None,
    fetch: Fetch | None = None,
) -> Iterator[dict[str, Any]]:
    """Yield normalised annual IMF WEO observations."""
    if start_year > end_year:
        raise ValueError(
            "start_year must be lower than or equal to end_year"
        )

    resolved_indicators = resolve_indicator_codes(
        indicator_codes
    )
    resolved_vintage_year = (
        datetime.now(UTC).year
        if vintage_year is None
        else vintage_year
    )

    if fetch is not None:
        for indicator_code in resolved_indicators:
            yield from _iter_indicator(
                indicator_code=indicator_code,
                start_year=start_year,
                end_year=end_year,
                vintage_year=resolved_vintage_year,
                fetch=fetch,
            )
        return

    with httpx.Client(
        timeout=60.0,
        follow_redirects=True,
        headers={"Accept": "application/json"},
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
                vintage_year=resolved_vintage_year,
                fetch=default_fetch,
            )
