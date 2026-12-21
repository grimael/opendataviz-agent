"""Shared test environment.

The suite issues far more than 120 requests per minute from a single test
client, so the production global quota would turn the run into a sea of 429s.
Keep rate limiting enabled (endpoint quotas still apply and are asserted), but
raise the global default for tests. ``api.limiter`` reads this at import time,
which is why it must be set here, before the test modules import the app.

The Phase 9 response cache is disabled by default for the legacy suite (each
test uses its own temporary warehouse, but the legacy cache namespace is a
single process-wide ``legacy:*`` key). Cache tests re-enable it explicitly via
``api.cache.query_cache.configure(...)``.
"""

import os

os.environ["RATE_LIMIT_DEFAULT"] = "100000/minute"
os.environ.setdefault("RATE_LIMIT_STORAGE_URI", "memory://")
os.environ.setdefault("TRUST_PROXY_HEADERS", "1")
os.environ.setdefault("ALLOWED_ORIGINS", "https://opendataviz.onrender.com")
os.environ.setdefault("API_CACHE_TTL_SECONDS", "0")

import pytest


@pytest.fixture(autouse=True)
def _isolate_phase9_runtime_state():
    """Reset cache, metrics and daily token budget around every test.

    The orchestration CI job only installs ingestion, Dagster and test
    requirements (no FastAPI), so ``api.cache`` is optional here; caching is
    still reset whenever the API stack is available.
    """
    from api import budget
    from api.observability import metrics

    try:
        from api.cache import query_cache
    except ImportError:
        query_cache = None

    if query_cache is not None:
        query_cache.clear()
    budget.reset_token_budget()
    metrics.reset()
    yield
    if query_cache is not None:
        query_cache.clear()
    budget.reset_token_budget()
    metrics.reset()
