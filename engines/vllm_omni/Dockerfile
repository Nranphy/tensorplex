# vLLM-Omni engine image for multimodal / multi-stage generation.
# Pin VLLM_OMNI_PIP_SPEC to a verified release before production rollout.

ARG BASE_IMAGE=ghcr.io/your-org/tensorplex-base:v0.1.0
FROM ${BASE_IMAGE}

USER root

ARG VLLM_OMNI_PIP_SPEC="vllm-omni"

# Note: verify exact vllm-omni version/CUDA wheel compatibility for your target model.
RUN uv pip install "${VLLM_OMNI_PIP_SPEC}"

COPY --chown=tensorplex:tensorplex engines/__init__.py /app/engines/__init__.py
COPY --chown=tensorplex:tensorplex engines/vllm_omni /app/engines/vllm_omni

ENV ENGINE_TYPE=vllm-omni \
    ENGINE_HOST=127.0.0.1 \
    ENGINE_PORT=8001

USER tensorplex

HEALTHCHECK --interval=30s --timeout=5s --start-period=180s --retries=3 \
    CMD curl -fsS http://127.0.0.1:${PORT:-8000}/health || exit 1

EXPOSE 8000
