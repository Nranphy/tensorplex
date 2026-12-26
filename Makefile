REGISTRY ?= ghcr.io/your-org/tensorplex
TAG ?= v0.1.0
BASE_IMAGE ?= $(REGISTRY)-base:$(TAG)

.PHONY: help lint test test-syntax build-base build-vllm build-vllm-omni

help:
	@echo "Available targets:"
	@echo "  make lint             - Check Python/Shell syntax and lint rules"
	@echo "  make build-base       - Build base CUDA/Python image"
	@echo "  make build-vllm       - Build vLLM engine image"
	@echo "  make build-vllm-omni  - Build vLLM-Omni engine image"
	@echo "  make test             - Run CPU-only unit tests (pytest)"
	@echo "  make test-syntax      - Compile-check all Python files"

test:
	python -m pytest -q tests

test-syntax:
	python -m compileall -q serving engines scripts tests

lint:
	ruff check serving engines scripts tests

build-base:
	bash scripts/build_and_push.sh --target base --registry $(REGISTRY) --tag $(TAG)

build-vllm:
	bash scripts/build_and_push.sh --target vllm --registry $(REGISTRY) --tag $(TAG) --base-image $(BASE_IMAGE)

build-vllm-omni:
	bash scripts/build_and_push.sh --target vllm-omni --registry $(REGISTRY) --tag $(TAG) --base-image $(BASE_IMAGE)
