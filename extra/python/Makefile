# Copyright 2026 Robert Bosch GmbH
#
# SPDX-License-Identifier: Apache-2.0

REPO_DIR       ?= $(abspath $(CURDIR)/../..)
UV_CACHE_DIR   ?= $(HOME)/.cache/uv
UV_OFFLINE     ?= false
PYTHON_IMAGE   ?= ghcr.io/astral-sh/uv:python3.12-bookworm
PYTHON_PACKAGE_VERSION ?=
TESTSCRIPT_PYTHON_IMAGE ?= dse-modelc-testscript-python:local
E2E_TESTS      ?= $(sort $(wildcard $(CURDIR)/tests/e2e/*.txtar))
ifdef SAVE
TESTSCRIPT_E2E_SAVE := -work
endif
ifdef LOG
TESTSCRIPT_E2E_LOG := -v
endif

PYTHON_RUN = docker run --rm \
	--network=host \
	--user $$(id -u):$$(id -g) \
	--volume '$(REPO_DIR)':/repo \
	--volume '$(abspath $(UV_CACHE_DIR))':/uv-cache \
	--workdir /repo/extra/python \
	--env HOME=/tmp \
	--env UV_CACHE_DIR=/uv-cache \
	--env UV_PROJECT_ENVIRONMENT=/tmp/venv \
	--env UV_LINK_MODE=copy \
	--env UV_OFFLINE \
	--env HTTP_PROXY --env HTTPS_PROXY --env NO_PROXY \
	--env PIP_INDEX_URL --env PIP_EXTRA_INDEX_URL \
	--env UV_INDEX_URL --env UV_EXTRA_INDEX_URL

PYTHON_CLEAN_RUN = docker run --rm \
	--user $$(id -u):$$(id -g) \
	--volume '$(REPO_DIR)':/repo \
	--workdir /repo/extra/python

.PHONY: all help build test test_pytest test_e2e lint
.PHONY: clean cleanall do-cleanall prepare-cache do-build do-sync
.PHONY: do-test-pytest do-test_testscript-e2e do-testscript-image do-lint
all: build

help:
	@echo "All Python commands run in Docker images; no host Python/uv needed."
	@echo "  build        Build wheels, sdists and release archive in dist; no native build required."
	@echo "  test         Run all pytest and Python e2e tests."
	@echo "  test_pytest  Run unit/integration tests (TEST=packages/dse-simulation/tests to select)."
	@echo "  test_e2e     Run Python e2e fixtures in the Python testscript container."
	@echo "  lint         Apply Ruff fixes/formatting, then run Mypy and Pyright."
	@echo "  clean        Remove Python build outputs and tool caches; retain uv cache."
	@echo "  cleanall     Also remove local environments/bytecode/lockfile, project uv entries and e2e image."

prepare-cache:
	@mkdir -p '$(UV_CACHE_DIR)'

build: prepare-cache
	@$(PYTHON_RUN) \
		--env PYTHON_PACKAGE_VERSION='$(PYTHON_PACKAGE_VERSION)' \
		$(PYTHON_IMAGE) $(MAKE) do-build

do-build:
	@set -eu; \
	mkdir -p build; \
	stage=$$(mktemp -d build/python.XXXXXX); \
	trap 'rm -rf "$$stage"' EXIT; \
	cp -R packages "$$stage/packages"; \
	mkdir "$$stage/python"; \
	if [ -n "$$PYTHON_PACKAGE_VERSION" ]; then \
		echo "$$PYTHON_PACKAGE_VERSION" | grep -Eq '^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$$' || \
			{ echo "Expected a release version like 1.2.3: $$PYTHON_PACKAGE_VERSION" >&2; exit 1; }; \
		sed -i -E \
			-e "s/^version = \"[^\"]*\"$$/version = \"$$PYTHON_PACKAGE_VERSION\"/" \
			-e "s/\"(boschglobal-dse-(simulation|fmpy))[<>=!~][^\"]*\"/\"\1==$$PYTHON_PACKAGE_VERSION\"/g" \
			"$$stage"/packages/*/pyproject.toml; \
	fi; \
	for pkg in dse dse-simulation dse-fmpy; do \
		uv build "$$stage/packages/$$pkg" --no-sources --wheel --sdist --out-dir "$$stage/python"; \
	done; \
	tar -czf "$$stage/dse-modelc-python.tar.gz" -C "$$stage" python; \
	mkdir -p dist; \
	rm -rf dist/python; \
	mv "$$stage/python" dist/python; \
	mv "$$stage/dse-modelc-python.tar.gz" dist/dse-modelc-python.tar.gz

do-sync:
	@uv sync --quiet --all-packages --all-groups

test: test_pytest test_e2e

test_pytest: prepare-cache
	@$(PYTHON_RUN) $(PYTHON_IMAGE) $(MAKE) do-test-pytest TEST="$(TEST)"

do-test-pytest: do-sync
	@uv run --no-sync pytest -v $(TEST)

test_e2e: do-test_testscript-e2e

do-testscript-image:
	@docker build --quiet --build-arg PYTHON_IMAGE='$(PYTHON_IMAGE)' \
		--tag '$(TESTSCRIPT_PYTHON_IMAGE)' '$(CURDIR)/docker/testscript-python' >/dev/null

do-test_testscript-e2e: prepare-cache do-testscript-image
	@test -n '$(E2E_TESTS)' || { echo "No Python e2e fixtures selected"; exit 1; }
	@set -eu; \
	for t in $(patsubst $(REPO_DIR)/%,%,$(E2E_TESTS)); do \
		echo "Running E2E Test: $$t"; \
		workdir=$$(mktemp -d); \
		docker run -i --rm \
			--network=host \
			--user $$(id -u):$$(id -g) \
			--volume '$(REPO_DIR)':/repo:ro \
			--volume "$$workdir":/workdir \
			--volume '$(abspath $(UV_CACHE_DIR))':/uv-cache \
			--workdir /repo \
			--env HTTP_PROXY --env HTTPS_PROXY --env NO_PROXY \
			--env http_proxy --env https_proxy --env no_proxy \
			--env UV_INDEX_URL --env UV_EXTRA_INDEX_URL \
			$(TESTSCRIPT_PYTHON_IMAGE) $(TESTSCRIPT_E2E_LOG) $(TESTSCRIPT_E2E_SAVE) \
				-e HTTP_PROXY -e HTTPS_PROXY -e NO_PROXY \
				-e http_proxy -e https_proxy -e no_proxy \
				-e UV_INDEX_URL -e UV_EXTRA_INDEX_URL -e UV_OFFLINE=$(UV_OFFLINE) \
				-e UV_CACHE_DIR=/uv-cache -e UV_LINK_MODE=copy \
				-e REPODIR=/repo -e WORKDIR=/workdir \
				"$$t"; \
		if [ -z '$(TESTSCRIPT_E2E_SAVE)' ]; then rm -rf "$$workdir"; fi; \
	done

lint: prepare-cache
	@$(PYTHON_RUN) $(PYTHON_IMAGE) $(MAKE) do-lint

do-lint: do-sync
	uv run --no-sync ruff check --fix .
	uv run --no-sync ruff format .
	uv run --no-sync mypy
	uv run --no-sync pyright

clean:
	rm -rf build/python dist .pytest_cache .ruff_cache .mypy_cache

cleanall: clean
	@$(PYTHON_CLEAN_RUN) $(PYTHON_IMAGE) $(MAKE) do-cleanall
	@if [ -d '$(UV_CACHE_DIR)' ]; then \
		$(PYTHON_RUN) $(PYTHON_IMAGE) uv cache clean boschglobal-dse boschglobal-dse-simulation boschglobal-dse-fmpy; \
	elif [ -e '$(UV_CACHE_DIR)' ]; then \
		echo "Cache path is not a directory: $(UV_CACHE_DIR)" >&2; exit 1; \
	fi
	@set -eu; \
	image_id=$$(docker image ls --quiet '$(TESTSCRIPT_PYTHON_IMAGE)'); \
	if [ -n "$$image_id" ]; then docker image rm '$(TESTSCRIPT_PYTHON_IMAGE)'; fi

do-cleanall:
	rm -rf build
	rm -f uv.lock
	find . -maxdepth 1 -type d \( -name .venv -o -name '.venv-*' \) \
		-exec rm -rf {} +
	find packages -type d \( -name __pycache__ -o -name .pytest_cache \
		-o -name .ruff_cache -o -name .mypy_cache \) -prune -exec rm -rf {} +
	find packages -type f \( -name '*.pyc' -o -name '*.pyo' \) -delete
