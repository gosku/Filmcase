VENV    := .venv
PYTHON  := $(VENV)/bin/python
PIP     := $(VENV)/bin/pip
PYTEST  := $(VENV)/bin/pytest
CELERY  := $(VENV)/bin/celery

ENV_FILE := src/config/env

# Suppress GNU Make's "Entering/Leaving directory" notices for recursive makes
# (e.g. `start` calling `run`); they name the same directory and only add noise.
MAKEFLAGS += --no-print-directory

.PHONY: setup-lite setup-full setup-docker docker-up docker-down docker-logs docker-update env env-lite update start run worker test test-js help

##
## Installation modes:
##
##   setup-lite   — SQLite, sequential processing. No OS services required.
##                  Simpler setup, slower import. Best for personal use.
##
##   setup-full   — PostgreSQL + Celery. Run ./setup.sh first to install OS
##                  dependencies (PostgreSQL, RabbitMQ). Parallel processing.
##                  Best for development and large collections.
##
##   setup-docker — Everything in containers, served over HTTPS. Installs
##                  nothing on the host. Best for a NAS or an always-on box.
##

## setup-lite  — install lite stack (SQLite, no broker/worker required)
setup-lite: $(VENV)/.deps-installed env-lite
	@echo "[setup] Running database migrations..."
	@$(PYTHON) manage.py migrate
	@echo ""
	@echo "Done. Run 'make start' to sync your library and start the server."

## setup-full  — install full stack (PostgreSQL + Celery); run ./setup.sh first for OS deps
setup-full: $(VENV)/.deps-installed env
	@echo "[setup] Running database migrations..."
	@$(PYTHON) manage.py migrate
	@echo ""
	@echo "Done. Start the Celery worker with 'make worker', then run 'make start' to sync your library and start the server."

## setup-docker  — configure the containerised install (writes .env and the compose override)
setup-docker:
	@./setup.sh docker

## docker-up     — build and start the container stack
docker-up:
	@docker compose up -d --build

## docker-down   — stop the container stack, keeping all volumes
docker-down:
	@docker compose down

## docker-logs   — follow the web server log
docker-logs:
	@docker compose logs -f web

## docker-update — pull latest changes, rebuild the image and restart
docker-update:
	@echo "[update] Pulling latest changes..."
	@git pull origin main
	@echo "[update] Rebuilding and restarting..."
	@docker compose up -d --build
	@echo ""
	@echo "Done. The rebuild installed any new dependencies, and migrations were applied"
	@echo "as the web container started."

## env         — generate src/config/env from settings defaults (skips if already exists)
env:
	@if [ ! -f $(ENV_FILE) ]; then \
		echo "[env] Generating $(ENV_FILE) from settings defaults..."; \
		python3 -c "$$GENERATE_ENV"; \
		echo "[env] $(ENV_FILE) written — edit it to customise your installation"; \
	else \
		echo "[skip] $(ENV_FILE) already exists"; \
	fi

## env-lite    — write src/config/env configured for SQLite, sequential processing
env-lite:
	@if [ ! -f $(ENV_FILE) ]; then \
		echo "[env] Writing SQLite/lite env to $(ENV_FILE)..."; \
		printf 'DB_ENGINE=django.db.backends.sqlite3\nDB_NAME=db.sqlite3\nUSE_ASYNC_TASKS=False\n' > $(ENV_FILE); \
		echo "[env] $(ENV_FILE) written — edit it to customise your installation"; \
	else \
		echo "[skip] $(ENV_FILE) already exists"; \
	fi

define GENERATE_ENV
import re
content = open("src/config/settings.py").read()
pattern = r'env\.\w+\(\s*"(\w+)"\s*,\s*default=([^)]+)\)'
lines = []
for name, raw in re.findall(pattern, content):
    val = raw.strip().strip('"')
    lines.append(name + "=" + val)
open("src/config/env", "w").write("\n".join(lines) + "\n")
endef
export GENERATE_ENV

# Re-run pip only when requirements.txt changes (sentinel file tracks this).
$(VENV)/.deps-installed: requirements.txt $(VENV)/bin/activate
	@echo "[setup] Installing Python dependencies..."
	@$(PIP) install --quiet -r requirements.txt
	@touch $@

$(VENV)/bin/activate:
	@echo "[setup] Creating virtual environment..."
	@python3 -m venv $(VENV) || { \
		echo ""; \
		echo "Failed to create a virtual environment."; \
		echo "Run ./setup.sh (or ./setup.sh lite) to install all prerequisites,"; \
		echo "or install the missing package manually and retry:"; \
		echo "  sudo apt install python3-venv"; \
		echo ""; \
		exit 1; \
	}

## update      — pull latest changes, install new dependencies, and run migrations
update:
	@if [ ! -x "$(PYTHON)" ]; then \
		echo "[update] No virtualenv found at $(VENV)/."; \
		echo "[update] A Docker install has no virtualenv: use 'make docker-update' instead."; \
		exit 1; \
	fi
	@echo "[update] Pulling latest changes..."
	@git pull origin main
	@echo "[update] Installing dependencies..."
	@$(PIP) install --quiet -r requirements.txt
	@touch $(VENV)/.deps-installed
	@echo "[update] Running database migrations..."
	@$(PYTHON) manage.py migrate
	@echo ""
	@echo "Done. Run 'make start' to sync your library and start the server."

## import PATH=…  — import images from a directory (e.g. make import PATH=~/Pictures/Fujifilm)
import:
	@$(PYTHON) manage.py process_images $(PATH)

## start       — sync library then start the Django development server
start:
	@$(PYTHON) manage.py sync_library
	@$(MAKE) run

## run         — start the Django development server
run:
	@git fetch origin main --quiet 2>/dev/null; \
	BEHIND=$$(git rev-list --count main..origin/main 2>/dev/null); \
	if [ "$$BEHIND" -gt 0 ] 2>/dev/null; then \
		printf '\n\033[1;33m[update] %s new commit(s) available. Run '"'"'make update'"'"' to get the latest changes.\033[0m\n\n' "$$BEHIND"; \
	else \
		printf '\n\033[1;32mYou are on the latest version.\033[0m\n\n'; \
	fi
	@$(PYTHON) manage.py runserver

## worker      — start a Celery worker (full stack only; requires RabbitMQ)
worker:
	$(CELERY) -A src.config worker --loglevel=info --concurrency=8

## beat        — start the Celery beat scheduler for periodic library sync (full stack only)
beat:
	$(CELERY) -A src.config beat --scheduler django_celery_beat.schedulers:DatabaseScheduler --loglevel=info

## test        — run the test suite
test:
	$(PYTEST)

## test-js     — run the browser-side camera tests (needs Node, see .nvmrc)
test-js:
	@command -v node >/dev/null 2>&1 || { \
		echo ""; \
		echo "Node is not installed. It is needed only to run the browser-side"; \
		echo "camera tests, not to run Filmcase."; \
		echo ""; \
		echo "  nvm install        # reads .nvmrc, no sudo"; \
		echo "  sudo apt install nodejs   # may be older than .nvmrc asks for"; \
		echo ""; \
		echo "See docs/contributing.md."; \
		echo ""; \
		exit 1; \
	}
	@REQUIRED=$$(cat .nvmrc); \
	ACTUAL=$$(node -p "process.versions.node.split('.')[0]"); \
	if [ "$$ACTUAL" -lt "$$REQUIRED" ]; then \
		echo ""; \
		echo "Node $$ACTUAL is too old: the tests are run with $$REQUIRED (.nvmrc)."; \
		echo "The test runner does not accept a glob before 22, so this would look"; \
		echo "like a missing module rather than a version problem."; \
		echo ""; \
		echo "  nvm install        # reads .nvmrc"; \
		echo ""; \
		exit 1; \
	fi
	node --test "tests/js/**/*.test.js"

## help        — list available targets
help:
	@grep -E '^## ' Makefile | sed 's/^## //'
