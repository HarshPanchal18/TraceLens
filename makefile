ifeq ($(OS),Windows_NT)
sync: sync-win
run-dev: export UV_PROJECT_ENVIRONMENT := .venv-win
else
sync: sync-linux
run-dev: export UV_PROJECT_ENVIRONMENT := .venv-linux
endif

sync-win: export UV_PROJECT_ENVIRONMENT := .venv-win
sync-win:
	uv sync

sync-linux: export UV_PROJECT_ENVIRONMENT := .venv-linux
sync-linux:
	uv sync

run-dev:
	uv run mcp dev src/trace_lens/server.py

.PHONY: sync sync-win sync-linux run-dev