FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy

COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
COPY registry ./registry
COPY static ./static
RUN uv sync --frozen --no-dev

RUN useradd --create-home app
USER app

ENV HOST=0.0.0.0 PORT=8080
EXPOSE 8080
CMD ["/app/.venv/bin/movement-mcp"]
