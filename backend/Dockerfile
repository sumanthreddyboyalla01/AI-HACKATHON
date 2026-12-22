FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_SYSTEM_PYTHON=1

WORKDIR /app

# Install uv for deterministic lock-file installs
COPY --from=ghcr.io/astral-sh/uv:0.7.12 /uv /bin/uv

# Copy dependency lock first for cache efficiency
COPY backend/pyproject.toml backend/requirements.lock.txt backend/uv.lock* /app/backend/

WORKDIR /app/backend
RUN uv pip install --system --no-cache -r requirements.lock.txt

WORKDIR /app
COPY alembic.ini /app/alembic.ini
COPY backend /app/backend
COPY migrations /app/migrations
COPY scripts /app/scripts
COPY data/raw /app/data/raw

RUN uv pip install --system --no-cache --no-deps /app/backend && \
    useradd -m -u 10001 appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

CMD ["sh", "-c", "alembic -c /app/alembic.ini upgrade head && python /app/scripts/seed_dataset.py && uvicorn app.main:app --app-dir /app/backend --host 0.0.0.0 --port 8000"]
