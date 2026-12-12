# syntax=docker/dockerfile:1.7
# Imagem única para API, worker, scheduler e migrações (spec 18).
# Tag fixada com digest (verificado em 2026-12-11 no Docker Hub).
FROM python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN groupadd --system --gid 10001 app && useradd --system --uid 10001 --gid app --create-home app \
    && mkdir -p /data/raw && chown app:app /data/raw

WORKDIR /srv/backend

COPY requirements.lock ./
RUN pip install -r requirements.lock

COPY pyproject.toml alembic.ini ./
COPY app ./app
COPY migrations ./migrations
RUN pip install --no-deps .

# Alvo de testes: `docker compose --profile test run --rm backend-test`
FROM base AS test
RUN pip install ".[dev]"
COPY tests ./tests
USER app
CMD ["python", "-m", "pytest"]

FROM base AS runtime
USER app
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-server-header"]
