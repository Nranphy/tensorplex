# Template Engine Dockerfile
ARG BASE_IMAGE=ghcr.io/your-org/tensorplex-base:v0.1.0
FROM ${BASE_IMAGE}

USER root
# Install your pinned backend dependencies here (e.g. sglang, stable-diffusion-cpp, faster-whisper)
# RUN uv pip install "<package>==<version>"

COPY --chown=tensorplex:tensorplex engines/__init__.py /app/engines/__init__.py
# COPY --chown=tensorplex:tensorplex engines/<your_engine> /app/engines/<your_engine>

ENV ENGINE_TYPE=<your_engine> \
    ENGINE_HOST=127.0.0.1 \
    ENGINE_PORT=8001

USER tensorplex
EXPOSE 8000
