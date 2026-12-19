"""Extract economic data from the World Bank API v2."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Iterable

import httpx
import random
import time
import logging

from .config import (
    WB_BASE_URL, WB_FORMAT, WB_PER_PAGE,
    INDICATORS, AFRICAN_COUNTRIES,
    get_wb_date_range,
)

logger = logging.getLogger(__name__)

MAX_RETRIES = 5
BASE_DELAY = 2  # seconds
MAX_RETRY_DELAY = 30  # cap so a single flaky request cannot stall the run for long
# The World Bank API routinely takes 20-60s per full indicator request and can
# spike beyond that. A 30s timeout made most requests fail during slow periods;
# keep a generous read timeout and retry slowly instead.
REQUEST_TIMEOUT = httpx.Timeout(120.0, connect=15.0)
# Fewer parallel requests reduce pressure on the World Bank API, which in turn
# shortens each response instead of making all workers time out together.
DEFAULT_MAX_WORKERS = 4


class WorldBankFetchError(RuntimeError):
    """Raised when a World Bank API request still fails after all retries."""


def _build_url(
    indicator_code: str,
    date_range: str | None = None,
) -> str:
    """Build World Bank API URL for all African countries and one indicator."""
    country_codes = ";".join(AFRICAN_COUNTRIES.keys())
    resolved_range = date_range or get_wb_date_range()
    return (
        f"{WB_BASE_URL}/country/{country_codes}/indicator/{indicator_code}"
        f"?format={WB_FORMAT}&date={resolved_range}&per_page={WB_PER_PAGE}"
    )


def _fetch_with_retry(client: httpx.Client, url: str) -> list[dict[str, Any]]:
    """Fetch a URL with exponential backoff retries.

    Raises ``WorldBankFetchError`` when every attempt fails so callers can
    distinguish an outage from a valid empty response.
    """
    last_error: Exception | None = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = client.get(url, timeout=REQUEST_TIMEOUT)
            resp.raise_for_status()
            data = resp.json()
            # World Bank returns [metadata, records] for valid queries
            if isinstance(data, list) and len(data) == 2:
                return data[1] or []
            # Sometimes returns a dict with an error message
            logger.warning(f"Unexpected response format: {str(data)[:200]}")
            return []
        except (httpx.HTTPError, ValueError) as e:
            last_error = e
            if attempt >= MAX_RETRIES:
                break
            delay = min(
                MAX_RETRY_DELAY,
                BASE_DELAY * (2 ** (attempt - 1)) + random.uniform(0, 1.5),
            )
            logger.warning(
                f"Attempt {attempt}/{MAX_RETRIES} failed: {e}. Retrying in {delay:.1f}s..."
            )
            time.sleep(delay)
    message = f"All {MAX_RETRIES} attempts failed for {url[:160]}: {last_error}"
    logger.error(message)
    raise WorldBankFetchError(message) from last_error


def _fetch_indicator(
    code: str,
    meta: dict[str, Any],
    date_range: str | None = None,
) -> list[dict[str, Any]]:
    """Fetch one indicator in its own client so workers never share sockets."""
    url = _build_url(code, date_range)
    with httpx.Client() as client:
        records = _fetch_with_retry(client, url)
    count = len(records)
    non_null = sum(1 for r in records if r.get("value") is not None)
    logger.info(
        f"Extracted {meta['name']} ({code}) → {count} records ({non_null} non-null)"
    )
    return records


def extract_all(
    codes: Iterable[str] | None = None,
    max_workers: int = DEFAULT_MAX_WORKERS,
    date_range: str | None = None,
    strict: bool = False,
) -> list[dict[str, Any]]:
    """Extract indicators for all African countries, in parallel.

    Returns a list of raw records from the World Bank API.
    Each record has: country.id, country.value, indicator.id, indicator.value,
    date, value, etc.

    ``codes`` restricts the extraction to a subset of configured indicators
    (useful to backfill newly added poles without re-downloading everything).
    With ``strict=True`` an incomplete extraction raises instead of returning a
    partial dataset that would silently overwrite the published data.
    """
    if codes is None:
        selected = list(INDICATORS.items())
    else:
        selected = [(code, INDICATORS[code]) for code in codes if code in INDICATORS]
    if not selected:
        return []

    logger.info(
        "Extracting %s indicators with %s workers...", len(selected), max_workers
    )
    all_records: list[dict[str, Any]] = []
    failed_codes: list[str] = []
    workers = max(1, min(max_workers, len(selected)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(_fetch_indicator, code, meta, date_range): code
            for code, meta in selected
        }
        for future in as_completed(futures):
            code = futures[future]
            try:
                all_records.extend(future.result())
            except Exception:  # noqa: BLE001 - collect every failure for a clear report
                failed_codes.append(code)
                logger.exception("Extraction failed for %s", code)

    logger.info(
        "Total extracted: %s records (%s/%s indicators succeeded)",
        len(all_records),
        len(selected) - len(failed_codes),
        len(selected),
    )
    if failed_codes:
        failed_codes.sort()
        message = (
            f"World Bank extraction incomplete: {len(failed_codes)}/{len(selected)} "
            f"indicators failed ({', '.join(failed_codes)})"
        )
        if strict:
            raise WorldBankFetchError(message)
        logger.error(message)
    return all_records


def extract_country_metadata(client: httpx.Client | None = None) -> dict[str, dict]:
    """Fetch country metadata (income level, lat/lng, capital) from World Bank."""
    own_client = client is None
    if own_client:
        client = httpx.Client()
    
    try:
        country_codes = ";".join(AFRICAN_COUNTRIES.keys())
        url = f"{WB_BASE_URL}/country/{country_codes}?format={WB_FORMAT}&per_page=100"
        records = _fetch_with_retry(client, url)
        
        metadata = {}
        for r in records:
            iso3 = r.get("id", "")
            if iso3 in AFRICAN_COUNTRIES:
                metadata[iso3] = {
                    "income_level": r.get("incomeLevel", {}).get("value", "Unknown"),
                    "capital_city": r.get("capitalCity", ""),
                    "latitude": float(r.get("latitude", 0) or 0),
                    "longitude": float(r.get("longitude", 0) or 0),
                }
        return metadata
    finally:
        if own_client:
            client.close()
