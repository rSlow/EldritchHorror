FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project --no-dev

COPY . .

RUN uv sync --frozen --no-dev

ENV PATH="/app/.venv/bin:$PATH"

EXPOSE 8000

# Запуск через Gunicorn (обязательно добавьте gunicorn в pyproject.toml!)
CMD ["gunicorn", "--chdir", "src/backend", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3"]
