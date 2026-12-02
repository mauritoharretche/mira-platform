FROM ghcr.io/astral-sh/uv:0.13.7@sha256:96f40d3904aad8d0bd010539001d36c8e2188b981e1334471a90c4a1d93bb490 AS uv
FROM python:3.14.10-slim-bookworm@sha256:e60ad028afdcdd14772a3d46decf0eaf616720f9102aeb4397a2045ff6718c3d AS dependencies
COPY --from=uv --chown=0:0 --chmod=0755 /uv /usr/local/bin/uv
WORKDIR /app/apps/api
COPY --chown=0:0 --chmod=0644 apps/api/pyproject.toml apps/api/uv.lock ./
ENV UV_PYTHON_DOWNLOADS=never UV_NO_MANAGED_PYTHON=1 UV_LINK_MODE=copy
RUN uv sync --locked --no-dev --no-install-project --no-cache

FROM python:3.14.10-slim-bookworm@sha256:e60ad028afdcdd14772a3d46decf0eaf616720f9102aeb4397a2045ff6718c3d AS runtime
RUN groupadd --gid 10001 mira && useradd --uid 10001 --gid 10001 --no-create-home mira
WORKDIR /app/apps/api
RUN install -d -m 0755 /app/scripts/engineering /app/infra/runtime
COPY --from=dependencies --chown=0:0 --chmod=u=rwX,go=rX /app/apps/api/.venv ./.venv
COPY --chown=0:0 --chmod=u=rwX,go=rX apps/api/ ./
COPY --chown=0:0 --chmod=0644 scripts/engineering/run_interactive_demo.py scripts/engineering/ops_runner.py /app/scripts/engineering/
COPY --chown=0:0 --chmod=0644 infra/runtime/gunicorn.conf.py infra/runtime/backend-preflight.py /app/infra/runtime/
ENV PATH=/app/apps/api/.venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10001:10001
STOPSIGNAL SIGTERM
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=3 CMD ["python", "-B", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health/live/', timeout=2).close()"]
CMD ["gunicorn", "--config", "/app/infra/runtime/gunicorn.conf.py", "config.wsgi:application"]
