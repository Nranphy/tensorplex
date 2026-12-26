REGISTRY ?= ghcr.io/your-org/tensorplex
TAG ?= v0.1.0

.PHONY: help lint test test-syntax build

help:
	@echo "Available targets:"
	@echo "  make lint         - Check Python/Shell syntax and lint rules"
	@echo "  make test         - Run CPU-only unit tests (pytest)"
	@echo "  make test-syntax  - Compile-check all Python files"
	@echo "  make build        - Build unified Tensorplex image via docker buildx bake"

test:
	python -m pytest -q tests

test-syntax:
	python -m compileall -q serving engines scripts tests

lint:
	ruff check serving engines scripts tests

build:
	bash scripts/build_and_push.sh --registry $(REGISTRY) --tag $(TAG)
