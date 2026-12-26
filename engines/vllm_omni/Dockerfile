# vLLM-Omni engine image for multimodal / multi-stage generation.
# Heavy dependency install comes BEFORE app code COPY to maximize Docker layer cache hits.
# Model weights are NEVER baked into this image.

ARG BASE_IMAGE=base
ARG WEBUI_IMAGE=webui
FROM ${WEBUI_IMAGE} AS webui_assets
FROM ${BASE_IMAGE}

USER root

# vllm owns the `vllm serve ... --omni` CLI entrypoint and delegates to vllm-omni.
ARG VLLM_OMNI_VLLM_SPEC="vllm"
ARG VLLM_OMNI_PIP_SPEC="vllm-omni"
RUN uv pip install "${VLLM_OMNI_VLLM_SPEC}" "${VLLM_OMNI_PIP_SPEC}" \
    && test -x /opt/venv/bin/vllm

# Copy fast-changing app code & built WebUI AFTER heavy dependencies
COPY --chown=tensorplex:tensorplex serving /app/serving
COPY --from=webui_assets --chown=tensorplex:tensorplex /dist /app/webui/dist
COPY --chown=tensorplex:tensorplex scripts/download_model.py /app/scripts/download_model.py
COPY --chown=tensorplex:tensorplex scripts/check_env.py /app/scripts/check_env.py
COPY --chown=tensorplex:tensorplex engines/__init__.py /app/engines/__init__.py
COPY --chown=tensorplex:tensorplex engines/vllm_omni /app/engines/vllm_omni

ENV ENGINE_TYPE=vllm-omni \
    ENGINE_HOST=127.0.0.1 \
    ENGINE_PORT=8001

USER tensorplex

HEALTHCHECK --interval=30s --timeout=5s --start-period=180s --retries=3 \
    CMD curl -fsS http://127.0.0.1:${PORT:-8000}/health || exit 1

EXPOSE 8000
