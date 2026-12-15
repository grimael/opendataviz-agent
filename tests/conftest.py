"""Shared test environment.

The suite issues far more than 120 requests per minute from a single test
client, so the production global quota would turn the run into a sea of 429s.
Keep rate limiting enabled (endpoint quotas still apply and are asserted), but
raise the global default for tests. ``api.limiter`` reads this at import time,
which is why it must be set here, before the test modules import the app.
"""

import os

os.environ["RATE_LIMIT_DEFAULT"] = "100000/minute"
os.environ.setdefault("RATE_LIMIT_STORAGE_URI", "memory://")
os.environ.setdefault("TRUST_PROXY_HEADERS", "1")
os.environ.setdefault(
    "ALLOWED_ORIGINS", "https://opendataviz-dashboard.onrender.com"
)
