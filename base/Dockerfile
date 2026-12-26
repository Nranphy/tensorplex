# Base runtime image for all Tensorplex inference engines.
# Pinned CUDA/cuDNN + uv-managed Python 3.11 venv, non-root user, unified cache layout.
# Weights are NEVER baked into this image.

ARG CUDA_IMAGE=nvidia/cuda:12.4.1-cudnn-runtime-ubuntu22.04
ARG UV_VERSION=0.5.14
ARG NODE_IMAGE=node:22-alpine
FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv_bin
FROM ${NODE_IMAGE} AS webui_builder
WORKDIR /webui
RUN corepack enable && corepack prepare pnpm@10 --activate
COPY webui/package.json webui/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY webui ./
RUN pnpm run build
FROM ${CUDA_IMAGE}

LABEL org.opencontainers.image.source="https://github.com/your-org/tensorplex"
LABEL org.opencontainers.image.description="Cross-platform base image for multimodal GPU inference"

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_NO_CACHE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_INSTALL_DIR=/opt/python \
    VIRTUAL_ENV=/opt/venv \
    PATH="/opt/venv/bin:/usr/local/bin:${PATH}" \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    # Unified persistent cache & storage layout
    DATA_ROOT=/data \
    MODELS_DIR=/data/models \
    OUTPUT_DIR=/data/outputs \
    HF_HOME=/data/cache/huggingface \
    HF_HUB_CACHE=/data/cache/huggingface/hub \
    HF_HUB_ENABLE_HF_TRANSFER=1 \
    TORCH_HOME=/data/cache/torch \
    TRITON_CACHE_DIR=/data/cache/triton \
    XDG_CACHE_HOME=/data/cache \
    # Default internal engine loopback
    ENGINE_HOST=127.0.0.1 \
    ENGINE_PORT=8001 \
    LOG_REDACT_CONTENT=true \
    PYTHONPATH=/app

# Copy pinned uv binaries
COPY --from=uv_bin /uv /uvx /usr/local/bin/

# Minimal OS dependencies (no apt python3-pip/distutils needed thanks to uv)
RUN apt-get update && apt-get install -y --no-install-recommends \
        curl \
        ca-certificates \
        git \
        libgl1 \
        libglib2.0-0 \
        ffmpeg \
        tini \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Create standalone Python 3.11 virtual environment via uv
RUN uv venv /opt/venv --python 3.11

# Create non-root runtime user and standard directories
ARG APP_UID=10001
ARG APP_GID=10001
RUN groupadd --gid ${APP_GID} tensorplex \
    && useradd --uid ${APP_UID} --gid ${APP_GID} --create-home --shell /bin/bash tensorplex \
    && mkdir -p /app /data/models /data/outputs /data/cache/huggingface/hub /data/cache/torch /data/cache/triton \
    && chown -R tensorplex:tensorplex /app /data

WORKDIR /app

# Install pinned core serving dependencies into /opt/venv
COPY serving/core/requirements.txt /tmp/core-requirements.txt
RUN uv pip install -r /tmp/core-requirements.txt && rm -f /tmp/core-requirements.txt

# Copy unified serving layer & built WebUI static assets
COPY --chown=tensorplex:tensorplex serving /app/serving
COPY --from=webui_builder --chown=tensorplex:tensorplex /webui/dist /app/webui/dist
COPY --chown=tensorplex:tensorplex scripts/download_model.py /app/scripts/download_model.py
COPY --chown=tensorplex:tensorplex scripts/check_env.py /app/scripts/check_env.py

USER tensorplex

# tini forwards SIGTERM cleanly to Python entrypoint for graceful shutdown
ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["python", "-m", "serving.entrypoint"]
