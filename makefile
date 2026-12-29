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

run-dev: export UV_PROJECT_ENVIRONMENT := .venv-win
	uv run mcp dev src/trace_lens/server.py

run:
	uv run python -m trace_lens.server

.PHONY: sync sync-win sync-linux run-dev run run-jaeger run-tempo health build publish mcp-publish

run-jaeger:
	docker rm -f jaeger 2>/dev/null || true
	docker run -d --name jaeger \
	-p 16686:16686 \
	-p 4317:4317 \
	-p 4318:4318 \
	jaegertracing/all-in-one:1.76.0

run-tempo:
	printf '%s\n' \
		'server:' \
		'  http_listen_port: 3200' \
		'' \
		'distributor:' \
		'  receivers:' \
		'    otlp:' \
		'      protocols:' \
		'        http:' \
		'          endpoint: 0.0.0.0:4318' \
		'        grpc:' \
		'          endpoint: 0.0.0.0:4317' \
		'' \
		'storage:' \
		'  trace:' \
		'    backend: local' \
		'    local:' \
		'      path: /tmp/tempo/blocks' \
		'    wal:' \
		'      path: /tmp/tempo/wal' \
		> /tmp/tempo.yaml

	docker rm -f tempo 2>/dev/null || true
	docker run -d --name tempo \
	-v /tmp/tempo.yaml:/etc/tempo.yaml \
	-p 3200:3200 \
	-p 14317:4317 \
	-p 14318:4318 \
	grafana/tempo:3.0.0 -config.file=/etc/tempo.yaml

start-jaeger:
	docker start jaeger

start-tempo:
	docker start tempo

health:
	curl -s "http://127.0.0.1:16686/api/services" && echo ""
	curl -s "http://127.0.0.1:3200/ready" && echo ""

build:
	uv build

publish: build
	uv publish

mcp-publish:
	mcp-publisher validate
	mcp-publisher login github
	mcp-publisher publish
