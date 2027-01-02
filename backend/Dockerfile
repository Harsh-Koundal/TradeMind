FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Create non-root runtime user
RUN groupadd --system trademind && useradd --system --gid trademind --create-home trademind

COPY pyproject.toml ./
COPY src ./src
COPY alembic.ini ./
COPY alembic ./alembic

RUN pip install --no-cache-dir . && chown -R trademind:trademind /app

# Resolve the same source tree as Alembic so readiness can locate /app/alembic.ini.
ENV PYTHONPATH=/app/src

USER trademind

EXPOSE 8000

CMD ["sh", "-c", "alembic upgrade head && uvicorn trademind.asgi:app --host ${HOST:-127.0.0.1} --port ${PORT:-8000}"]
