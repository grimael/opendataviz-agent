FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Run as an unprivileged user: an RCE in a dependency then cannot write to
# the app directory or the warehouse baked into the image.
RUN groupadd --system app && useradd --system --gid app --create-home app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=app:app pipeline/ pipeline/
COPY --chown=app:app ingest/ ingest/
COPY --chown=app:app semantic/ semantic/
COPY --chown=app:app analytics/ analytics/
COPY --chown=app:app visualization/ visualization/
COPY --chown=app:app agent/ agent/
COPY --chown=app:app api/ api/

# Documentation corpus for the agent's retrieval tool (api/knowledge.py).
COPY --chown=app:app README.md SECURITY.md DEPLOY.md ./
COPY --chown=app:app audit/ audit/

# Bake a fresh warehouse + dashboard JSON into the image at build time (needs
# network access to the World Bank API during `docker build`). Free hosting
# tiers (e.g. Render) don't offer a persistent disk, so the data can't be
# refreshed in place at runtime — redeploying the image is what refreshes it.
RUN python -m pipeline.main all

USER app

# Render terminates TLS in front of the container, so forwarded headers must be
# trusted for the real client IP (rate limiting) and the https scheme (HSTS).
# If you ever expose this container directly, drop these two flags and set
# TRUST_PROXY_HEADERS=0 in the environment.
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status == 200 else 1)"

CMD ["uvicorn", "api.main:app", \
     "--host", "0.0.0.0", "--port", "8000", \
     "--proxy-headers", "--forwarded-allow-ips", "*", \
     "--no-server-header", "--limit-concurrency", "200"]
