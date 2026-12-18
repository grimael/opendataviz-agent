"""UNICEF Global Databases SDMX-JSON resource."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from typing import Any

import dlt
import httpx

from ingest.config import (
    UNICEF,
    UNICEF_INDICATORS_BY_CODE,
)
from pipeline.config import AFRICAN_COUNTRIES


Fetch = Callable[[str, Mapping[str, str | int]], object]

_MAX_RETRIES = 3
_BASE_DELAY_SECONDS = 2

UNICEF_COLUMNS = {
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


class UNICEFResponseError(RuntimeError):
    """Raised when the UNICEF endpoint returns invalid SDMX-JSON."""


def resolve_indicator_codes(
    requested: list[str] | tuple[str, ...] | None,
) -> tuple[str, ...]:
    """Validate and deduplicate configured UNICEF indicator codes."""
    if requested is None:
        return tuple(UNICEF_INDICATORS_BY_CODE)
    cleaned = tuple(dict.fromkeys(requested))
    missing = [code for code in cleaned if code not in UNICEF_INDICATORS_BY_CODE]
    if missing:
        msg = f"Unknown UNICEF indicator codes: {missing}"
        raise ValueError(msg)
    return cleaned


def _fetch_sdmx_json(
    url: str,
    params: Mapping[str, str | int] | None = None,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Fetch SDMX-JSON with exponential backoff on HTTP/transport errors."""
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
                    raise UNICEFResponseError(msg)
                return payload
            except (httpx.HTTPError, ValueError) as err:
                last_error = err
                if attempt == _MAX_RETRIES:
                    break
                time.sleep(_BASE_DELAY_SECONDS * (2 ** (attempt - 1)))
        msg = f"Failed to fetch UNICEF payload after {_MAX_RETRIES} attempts: {last_error}"
        raise UNICEFResponseError(msg) from last_error
    finally:
        if owns_client:
            http.close()


def parse_unicef_sdmx(
    payload: Mapping[str, Any],
    target_indicator: str,
    indicator_name: str,
    unit: str,
) -> list[dict[str, Any]]:
    """Parse SDMX-JSON data payload from UNICEF into normalized observation rows."""
    if not payload:
        return []
    
    content = payload.get("data", payload)
    data_section = content.get("dataSets")
    if not data_section:
        return []

    structure = content.get("structure", {})
    dimensions = structure.get("dimensions", {})
    series_dims = dimensions.get("series", [])
    obs_dims = dimensions.get("observation", [])
    sex_pos = next((i for i, dim in enumerate(series_dims) if dim.get("id") == "SEX"), None)

    # Find position of GEO dimension (ref area)
    geo_pos = None
    for i, dim in enumerate(series_dims):
        if dim.get("id") in ("REF_AREA", "GEO", "COUNTRY"):
            geo_pos = i
            break

    # Find position of TIME dimension
    time_pos = None
    for i, dim in enumerate(obs_dims):
        if dim.get("id") in ("TIME_PERIOD", "TIME", "YEAR"):
            time_pos = i
            break

    records: list[dict[str, Any]] = []
    african_set = set(AFRICAN_COUNTRIES.keys())

    # SDMX-JSON series iteration
    datasets = data_section if isinstance(data_section, list) else [data_section]
    for ds in datasets:
        series_dict = ds.get("series", {})
        for s_key, s_data in series_dict.items():
            key_indices = [int(k) for k in s_key.split(":")]
            if sex_pos is not None:
                sex = series_dims[sex_pos]["values"][key_indices[sex_pos]]["id"]
                if sex not in {"_T", "T"}:
                    continue
            country_iso3 = None
            if geo_pos is not None and geo_pos < len(key_indices):
                val_idx = key_indices[geo_pos]
                dim_values = series_dims[geo_pos].get("values", [])
                if val_idx < len(dim_values):
                    country_iso3 = dim_values[val_idx].get("id")

            if not country_iso3 or country_iso3 not in african_set:
                continue

            country_name = AFRICAN_COUNTRIES[country_iso3]["name"]
            obs_dict = s_data.get("observations", {})
            for o_key, o_val in obs_dict.items():
                val = o_val[0] if isinstance(o_val, list) and o_val else o_val
                if val is None:
                    continue
                try:
                    num_val = float(val)
                except (ValueError, TypeError):
                    continue

                year_str = o_key
                if time_pos is not None:
                    time_indices = [int(k) for k in o_key.split(":")]
                    if time_pos < len(time_indices):
                        t_idx = time_indices[time_pos]
                        dim_vals = obs_dims[time_pos].get("values", [])
                        if t_idx < len(dim_vals):
                            year_str = dim_vals[t_idx].get("id")

                try:
                    year = int(str(year_str)[:4])
                except ValueError:
                    continue

                records.append({
                    "country_iso3": country_iso3,
                    "country_name": country_name,
                    "indicator_code": target_indicator,
                    "indicator_name": indicator_name,
                    "year": year,
                    "value": num_val,
                    "unit": unit,
                    "frequency": "A",
                    "is_forecast": False,
                    "source": UNICEF.key,
                })

    by_country_year = {}
    conflicting_keys = set()
    for row in records:
        key = row["country_iso3"], row["year"]
        previous = by_country_year.setdefault(key, row)
        if previous["value"] != row["value"]:
            conflicting_keys.add(key)
    return [row for key, row in by_country_year.items() if key not in conflicting_keys]


@dlt.resource(
    name="unicef_observations",
    write_disposition="merge",
    primary_key=("country_iso3", "indicator_code", "year"),
    columns=UNICEF_COLUMNS,
)
def unicef_observations_resource(
    indicator_codes: Sequence[str] | None = None,
    fetch_fn: Fetch = _fetch_sdmx_json,
) -> Iterator[list[dict[str, Any]]]:
    """dlt resource yielding validated UNICEF child health/welfare observations."""
    resolved_codes = resolve_indicator_codes(
        list(indicator_codes) if indicator_codes is not None else None
    )

    for code in resolved_codes:
        meta = UNICEF_INDICATORS_BY_CODE[code]
        countries = "+".join(AFRICAN_COUNTRIES)
        indicator = "NT_ANT_HAZ_NE2" if code == "NT_SNT_ST_MOD" else code
        endpoint = f"{UNICEF.base_url}/data/UNICEF,GLOBAL_DATAFLOW,1.0/{countries}.{indicator}."
        try:
            payload = fetch_fn(endpoint, {"format": "sdmx-json"})
            if isinstance(payload, dict):
                rows = parse_unicef_sdmx(payload, code, meta.name, meta.unit)
                if rows:
                    yield rows
        except Exception as exc:
            raise RuntimeError(f"UNICEF extraction failed for {code}: {exc}") from exc
