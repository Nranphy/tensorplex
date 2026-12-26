# Unified Tensorplex GPU inference image supporting both `vllm` and `vllm-omni`.
# Select the active backend at runtime via `ENGINE_TYPE=vllm|vllm-omni`.
# Model weights are NEVER baked into this image.

ARG CUDA_IMAGE=nvidia/cuda:12.4.1-cudnn-runtime-ubuntu22.04
ARG UV_VERSION=0.5.14
ARG NODE_IMAGE=node:22-alpine

# Stage 1: uv binary
FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv_bin

# Stage 2: Build static React + Less WebUI (Node is NOT included in final image)
FROM ${NODE_IMAGE} AS webui_builder
WORKDIR /webui
RUN corepack enable && corepack prepare pnpm@10 --activate
COPY webui/package.json webui/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY webui ./
RUN pnpm run build

# Stage 3: Unified CUDA runtime + vLLM + vLLM-Omni + serving layer
FROM ${CUDA_IMAGE}

LABEL org.opencontainers.image.source="https://github.com/Nranphy/tensorplex"
LABEL org.opencontainers.image.description="Unified cross-platform GPU inference image (vLLM + vLLM-Omni + WebUI)"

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
    HF_XET_HIGH_PERFORMANCE=1 \
    TORCH_HOME=/data/cache/torch \
    TRITON_CACHE_DIR=/data/cache/triton \
    XDG_CACHE_HOME=/data/cache \
    # Default runtime engine & strictly loopback internal bind
    ENGINE_TYPE=vllm-omni \
    ENGINE_HOST=127.0.0.1 \
    ENGINE_PORT=8001 \
    LOG_REDACT_CONTENT=true \
    PYTHONPATH=/app

COPY --from=uv_bin /uv /uvx /usr/local/bin/

RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        ninja-build \
        curl \
        ca-certificates \
        git \
        libgl1 \
        libglib2.0-0 \
        ffmpeg \
        tini \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Standalone Python 3.11 venv via uv
RUN uv venv /opt/venv --python 3.11

# Non-root runtime user and standard data directories
ARG APP_UID=10001
ARG APP_GID=10001
RUN groupadd --gid ${APP_GID} tensorplex \
    && useradd --uid ${APP_UID} --gid ${APP_GID} --create-home --shell /bin/bash tensorplex \
    && mkdir -p /app /data/models /data/outputs /data/cache/huggingface/hub /data/cache/torch /data/cache/triton \
    && chown -R tensorplex:tensorplex /app /data

WORKDIR /app

# 1. Install heavy vLLM + vLLM-Omni layer FIRST (isolated from core-requirements.txt)
# Keep vLLM and vLLM-Omni major/minor versions aligned, and verify import at build time.
ARG VLLM_PIP_SPEC="vllm==0.34.0"
ARG VLLM_OMNI_PIP_SPEC="vllm-omni==0.34.0"
RUN uv pip install "${VLLM_PIP_SPEC}" "${VLLM_OMNI_PIP_SPEC}" \
    && test -x /opt/venv/bin/vllm \
    && python -c "import vllm, vllm_omni; print('vllm:', vllm.__version__, 'vllm-omni:', vllm_omni.__version__)"

# 2. Install lightweight serving dependencies in a separate layer so edits never invalidate vLLM cache
COPY serving/core/requirements.txt /tmp/core-requirements.txt
RUN uv pip install -r /tmp/core-requirements.txt && rm -f /tmp/core-requirements.txt

# 3. Copy fast-changing app code & built WebUI LAST
COPY --chown=tensorplex:tensorplex serving /app/serving
COPY --chown=tensorplex:tensorplex engines /app/engines
COPY --from=webui_builder --chown=tensorplex:tensorplex /webui/dist /app/webui/dist
COPY --chown=tensorplex:tensorplex scripts/download_model.py /app/scripts/download_model.py
COPY --chown=tensorplex:tensorplex scripts/check_env.py /app/scripts/check_env.py

USER tensorplex

HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
    CMD curl -fsS http://127.0.0.1:${PORT:-8000}/health || exit 1

EXPOSE 8000

# tini (-s subreaper) forwards SIGTERM and reaps zombies even when cloud host wraps PID 1
ENTRYPOINT ["/usr/bin/tini", "-s", "--"]
CMD ["python", "-m", "serving.entrypoint"]
