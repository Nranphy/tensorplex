REGISTRY ?= ghcr.io/your-org/tensorplex
TAG ?= v0.1.0

.PHONY: help lint test test-syntax build build-vllm build-vllm-omni

help:
	@echo "Available targets:"
	@echo "  make lint             - Check Python/Shell syntax and lint rules"
	@echo "  make test             - Run CPU-only unit tests (pytest)"
	@echo "  make test-syntax      - Compile-check all Python files"
	@echo "  make build            - Build both vllm and vllm-omni via docker buildx bake"
	@echo "  make build-vllm       - Build vLLM engine image via bake"
	@echo "  make build-vllm-omni  - Build vLLM-Omni engine image via bake"

test:
	python -m pytest -q tests

test-syntax:
	python -m compileall -q serving engines scripts tests

lint:
	ruff check serving engines scripts tests

build:
	bash scripts/build_and_push.sh --target default --registry $(REGISTRY) --tag $(TAG)

build-vllm:
	bash scripts/build_and_push.sh --target vllm --registry $(REGISTRY) --tag $(TAG)

build-vllm-omni:
	bash scripts/build_and_push.sh --target vllm-omni --registry $(REGISTRY) --tag $(TAG)
