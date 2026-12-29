<!-- mcp-name: io.github.HarshPanchal18/TraceLens -->
# TraceLens MCP

Distributed trace DAG analyzer and critical-path bottleneck extractor for Jaeger and Grafana Tempo.

**TraceLens** @[mcprush.com](https://mcprush.com/harshpanchal18/tracelens-mcp)

[![Tracelens MCP server](https://mcprush.com/badge/tracelens-mcp/card.svg)](https://mcprush.com/to/tracelens-mcp?ref=badge)

## Quick Start

### MCP Client Configuration

Run directly from PyPI with `uvx`:

```json
{
  "mcpServers": {
    "trace-lens": {
      "type": "stdio",
      "command": "uvx",
      "args": ["trace-lens-mcp"],
      "env": {
        "TRACE_BACKEND": "tempo",
        "TRACE_BACKEND_URL": "http://127.0.0.1:3200"
      }
    }
  }
}
```

Or run from a local checkout:

```json
{
  "mcpServers": {
    "trace-lens": {
      "type": "stdio",
      "command": "uv",
      "args": [
        "run",
        "--directory",
        "~/trace-lens",
        "python",
        "-m",
        "trace_lens.server"
      ],
      "env": {
        "TRACE_BACKEND": "tempo",
        "TRACE_BACKEND_URL": "http://127.0.0.1:3200"
      }
    }
  }
}
```

### Configuration

| Variable | Required | Description |
|---|---|---|
| `TRACE_BACKEND` | No | `auto` (default), `jaeger`, or `tempo`. When `auto`, the backend is detected from `TRACE_BACKEND_URL`. |
| `TRACE_BACKEND_URL` | Yes | Base URL of the Jaeger or Tempo Query API |

Default ports when running both backends side by side:

| Backend | Query / UI | OTLP HTTP | OTLP gRPC | `TRACE_BACKEND_URL` |
|---|---|---|---|---|
| Jaeger | 16686 | 4318 | 4317 | `http://<HOST_IP>:16686` |
| Tempo | 3200 | 14318 | 14317 | `http://<HOST_IP>:3200` |

## Local Verification

1. Start the backends:

    ```bash
    make run-jaeger   # Jaeger UI/Query on 16686, OTLP HTTP on 4318
    make run-tempo    # Tempo Query on 3200, OTLP HTTP on 14318
    ```

2. Verify they are reachable:

    ```bash
    curl -s "http://${HOST_IP}:16686/api/services" && echo ""
    curl -s "http://${HOST_IP}:3200/ready" && echo ""
    ```

3. Emit a sample trace. Set the OTLP endpoint in `src/trace_lens/emit_tracer.py`
    (`http://<HOST_IP>:4318/v1/traces` for Jaeger, `:14318` for Tempo), then:

    ```bash
    uv run python -m trace_lens.emit_tracer
    ```

4. Run the server against the same backend:

    ```bash
    TRACE_BACKEND=jaeger TRACE_BACKEND_URL="http://${HOST_IP}:16686" \
      uv run mcp dev src/trace_lens/server.py
    ```

   Or use `make run-dev` for interactive MCP development.

## MCP Tools

| Tool | Parameters | Behavior |
|---|---|---|
| `search_slow_traces` | `service`, `min_duration_ms=500`, `lookback_minutes=60`, `limit=10` | Finds recent slow traces for a service |
| `analyze_trace` | `trace_id` | Fetches a trace from the configured backend and ranks critical-path bottlenecks |
| `analyze_trace_files` | `file_path` | Analyzes a local JSON array of flat span objects |

## Publishing

TraceLens is published as the PyPI package `trace-lens-mcp` and listed in the
[MCP Registry](https://registry.modelcontextprotocol.io) via `server.json`.

1. Update the version in `pyproject.toml` and `server.json` (keep the `mcp-name` marker at the top of this README matching `server.json`'s `name`).
2. Publish to PyPI:

    ```bash
    make publish   # or: uv build && UV_PUBLISH_TOKEN="pypi-..." uv publish
    ```

    Pushing a version tag matching `pyproject.toml` (e.g. `v0.5.0`) runs `.github/workflows/publish.yaml`, which builds the package and publishes it to **PyPI** using trusted publishing.

3. Publish the registry entry:

    ```bash
    make mcp-publish   # mcp-publisher validate && login github && publish
    ```

Verify at [pypi.org/project/trace-lens-mcp](https://pypi.org/project/trace-lens-mcp/) and by searching `trace-lens-mcp` in the MCP Registry or VS Code MCP gallery.
