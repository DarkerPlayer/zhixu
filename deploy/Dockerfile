FROM ghcr.io/astral-sh/uv:python3.11-bookworm-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/app/.venv/bin:$PATH \
    PYTHONPATH=/app/packages/core:/app/apps/server

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY packages/core packages/core
COPY packages/contracts packages/contracts
COPY apps/server apps/server
RUN uv sync --frozen --no-dev && \
    useradd --create-home --uid 10001 zhixu && \
    mkdir -p /data && chown zhixu:zhixu /data

EXPOSE 8765
USER zhixu
ENTRYPOINT ["python", "-m", "zhixu_server"]
CMD ["serve", "--data-dir", "/data", "--host", "0.0.0.0", "--port", "8765"]
