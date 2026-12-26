# Template Engine Dockerfile (built via docker-bake.hcl)
ARG BASE_IMAGE=base
ARG WEBUI_IMAGE=webui
FROM ${WEBUI_IMAGE} AS webui_assets
FROM ${BASE_IMAGE}

USER root
# 1. Install pinned backend dependencies FIRST for maximum Docker layer cache hits
# RUN uv pip install "<package>==<version>"

# 2. Copy fast-changing serving layer, WebUI assets, and engine runner AFTER dependencies
COPY --chown=tensorplex:tensorplex serving /app/serving
COPY --from=webui_assets --chown=tensorplex:tensorplex /dist /app/webui/dist
COPY --chown=tensorplex:tensorplex scripts/download_model.py /app/scripts/download_model.py
COPY --chown=tensorplex:tensorplex scripts/check_env.py /app/scripts/check_env.py
COPY --chown=tensorplex:tensorplex engines/__init__.py /app/engines/__init__.py
# COPY --chown=tensorplex:tensorplex engines/<your_engine> /app/engines/<your_engine>

ENV ENGINE_TYPE=<your_engine> \
    ENGINE_HOST=127.0.0.1 \
    ENGINE_PORT=8001

USER tensorplex

HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
    CMD curl -fsS http://127.0.0.1:${PORT:-8000}/health || exit 1

EXPOSE 8000
