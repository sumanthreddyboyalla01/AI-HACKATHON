FROM ghcr.io/astral-sh/uv:0.7.12 AS uv
FROM python:3.12-alpine3.24 AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/backend \
    PATH="/opt/venv/bin:$PATH"
WORKDIR /app
RUN apk upgrade --no-cache && addgroup -g 10001 -S appgroup && \
    adduser -S -D -u 10001 -G appgroup appuser

FROM base AS dependencies
COPY --from=uv /uv /usr/local/bin/uv
COPY backend/pyproject.toml backend/requirements.lock.txt /build/
RUN --mount=type=cache,id=s/947d13a1-cfc7-5fcb-ba72-bb075262c586-/root/.cache/uv,target=/root/.cache/uv \
    uv venv /opt/venv && \
    uv pip install --link-mode=copy --python /opt/venv/bin/python --only-binary :all: \
    -c /build/requirements.lock.txt -r /build/pyproject.toml

FROM base AS app
COPY --from=dependencies /opt/venv /opt/venv
COPY alembic.ini /app/alembic.ini
COPY backend /app/backend
COPY migrations /app/migrations
COPY scripts /app/scripts
COPY data/raw /app/data/raw

# Tests and audits use the same runtime dependencies with development tools added.
FROM app AS validation
COPY --from=uv /uv /usr/local/bin/uv
RUN --mount=type=cache,id=s/947d13a1-cfc7-5fcb-ba72-bb075262c586-/root/.cache/uv,target=/root/.cache/uv \
    uv pip install --link-mode=copy --python /opt/venv/bin/python --only-binary :all: \
    -r backend/requirements.lock.txt && uv pip check --python /opt/venv/bin/python
USER appuser

FROM app AS runtime
COPY --from=uv /uv /usr/local/bin/uv
RUN uv pip uninstall --python /usr/local/bin/python --system pip && \
    /usr/local/bin/python -c "import importlib.util; assert importlib.util.find_spec('pip') is None" && \
    rm -f /usr/local/bin/uv
USER appuser
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--app-dir", "/app/backend", "--host", "0.0.0.0", "--port", "8000"]
