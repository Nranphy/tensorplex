# vLLM engine runner strictly bound to 127.0.0.1.
# Model weights are NEVER baked into this image.

ARG BASE_IMAGE=ghcr.io/your-org/tensorplex-base:v0.1.0
FROM ${BASE_IMAGE}

USER root

# Pin vLLM version for reproducible builds (override via --build-arg VLLM_VERSION=...)
ARG VLLM_VERSION=0.6.6.post1

RUN uv pip install "vllm==${VLLM_VERSION}"

COPY --chown=tensorplex:tensorplex engines/__init__.py /app/engines/__init__.py
COPY --chown=tensorplex:tensorplex engines/vllm /app/engines/vllm

ENV ENGINE_TYPE=vllm \
    ENGINE_HOST=127.0.0.1 \
    ENGINE_PORT=8001

USER tensorplex

HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
    CMD curl -fsS http://127.0.0.1:${PORT:-8000}/health || exit 1

EXPOSE 8000
