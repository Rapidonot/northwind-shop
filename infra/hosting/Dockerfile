# H-1 (decision 0030): the hosted demo's Python image, used by two services in compose.hosted.yml:
# `app` (the gateway and the four MCP servers, `python -m northwind_hosting.stack`) and
# `hosted-proxy` (`python -m northwind_hosting`). Built on the server from the repository root:
#   docker compose -f infra/hosting/compose.hosted.yml build
# No platform is pinned: the image builds for the server's own CPU (Oracle A1 is arm64, Contabo
# x86_64). uv.lock carries wheels for both, the Agent SDK's bundled CLI included.
# Nothing secret is copied in: the root .dockerignore keeps .git, every env file and any key out.
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    FASTEMBED_CACHE_PATH=/opt/fastembed \
    PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1

# One unprivileged user. The two state directories are made here, owned by it, so the named volumes
# mounted on them start with that owner.
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin app \
    && mkdir -p /var/lib/northwind/hosted /var/lib/northwind/demo-store \
    && chown -R app:app /var/lib/northwind

WORKDIR /app
COPY . /app
RUN uv sync --frozen --no-dev \
    && python -c "from northwind_rag.embedding import FastEmbedEmbedder; FastEmbedEmbedder().embed(['warm'])" \
    && chmod -R a+rX /opt/venv /app \
    && chown -R app:app /opt/fastembed

USER app
CMD ["python", "-m", "northwind_hosting.stack"]
