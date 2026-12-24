<!-- mcp-name: io.github.HarshPanchal18/TraceLens -->
# TraceLens MCP

Distributed trace DAG analyzer and critical-path bottleneck extractor for Jaeger and Grafana Tempo.

**TraceLens** @[mcprush.com](https://mcprush.com/harshpanchal18/tracelens-mcp)

[![Tracelens MCP server](https://mcprush.com/badge/tracelens-mcp/card.svg)](https://mcprush.com/to/tracelens-mcp?ref=badge)

## MCP Server Setup with local build

```json
{
  "mcpServers": {
    "trace-lens": {
      "type": "stdio",
      "command": "uv",
      "args": [
        "run",
        "--directory",
        "~/Desktop/trace-lens",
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

## MCP Server Setup referring GitHub repo

```json
{
  "mcpServers": {
    "trace-lens": {
      "type": "stdio",
      "command": "uvx",
      "args": [
        "--from",
        "git+https://github.com/HarshPanchal18/TraceLens.git",
      ],
      "env": {
        "TRACE_BACKEND": "tempo",
        "TRACE_BACKEND_URL": "<YOUR_OTLP_ADDRESS>"
      }
    }
  }
}
```

## Configuration & Local Verification

### Port Allocation Matrix

Assign standard OTLP ports (4317/4318) to Jaeger and 14317/14318 to Tempo so both containers run side-by-side without port collisions:

| Backend| UI / Query API Port| OTLP HTTP Ingest| OTLP gRPC Ingest| TRACE_BACKEND| TRACE_BACKEND_URL|
| ---| --- | --- | --- | --- | --- |
| Jaeger | 16686 | 4318 | 4317 | jaeger | http://<HOST_IP>:16686 |
| Tempo | 3200 | 14318 | 14317 | tempo | http://<HOST_IP>:3200 |

1. Start Both Tracing Backends

    Clean up any unmapped containers and start both with explicit host port bindings:

    ```bash
    # start Jaeger All-in-One (UI/Query: 16686, OTLP HTTP: 4318)
    make run-jaeger

    # start Tempo (Query: 3200, OTLP HTTP: 14318)
    make run-tempo
    ```

    Verify both containers are listening:

    ```bash
    curl -s "http://${HOST_IP}:16686/api/services" && echo ""
    curl -s "http://${HOST_IP}:3200/ready" && echo ""
    ```

2. Emit Traces Without Editing Code

    Update `OTLP_ENDPOINT` in emit_trace.py once to read from the environment:

    ```Python
    import os
    OTLP_ENDPOINT = os.getenv("OTLP_ENDPOINT", "<http://localhost:4318/v1/traces>")
    ```

    Switch ingestion targets via a single environment variable:

    - Send trace to Jaeger (:4318):

    ```Bash
    OTLP_ENDPOINT="http://${HOST_IP}:4318/v1/traces" \
      uv run --with opentelemetry-sdk --with opentelemetry-exporter-otlp-proto-http python emit_trace.py
    ```

    - Send trace to Tempo (:14318):

    ```Bash
    OTLP_ENDPOINT="http://${HOST_IP}:14318/v1/traces" \
      uv run --with opentelemetry-sdk --with opentelemetry-exporter-otlp-proto-http python emit_trace.py
    ```

    - Launch TraceLens Against Either Backend

      - Query Jaeger (:16686):

      ```Bash
      TRACE_BACKEND=jaeger TRACE_BACKEND_URL="http://${HOST_IP}:16686" \
        uv run --with "mcp[cli]" mcp dev trace_lens.server:mcp
      ```

      - Query Tempo (:3200):

      ```Bash
      TRACE_BACKEND=tempo TRACE_BACKEND_URL="http://${HOST_IP}:3200" \
        uv run --with "mcp[cli]" mcp dev trace_lens.server:mcp
      ```

## Publishing MCP

Publishing **TraceLens** to the official MCP Registry (registry.modelcontextprotocol.io) is a two-stage process: the registry only stores `server.json` discovery metadata, while the executable package itself lives on PyPI so any MCP client (VS Code, Claude Desktop, Cursor) can pull and run it on demand via `uvx`.

### Step 1: Prepare pyproject.toml and README.md for PyPI Ownership Verification

Before the MCP Registry will accept your entry, it verifies that you own the underlying PyPI package by scanning your PyPI **README.md** for an exact mcp-name: marker matching your reverse-DNS server name.

Add the ownership marker to **README.md** (an HTML comment keeps it invisible on GitHub and PyPI while satisfying the registry validator):

```Markdown
<!-- mcp-name: io.github.HarshPanchal18/trace-lens-mcp -->
# TraceLens MCP

Distributed trace DAG analyzer and critical-path bottleneck extractor for Jaeger and Grafana Tempo.
```

Ensure pyproject.toml exposes a CLI entry point and points to README.md:Ini,

```TOML[project]
name = "trace-lens-mcp"
version = "0.1.0"
description = "Distributed trace DAG analyzer and bottleneck extractor for Jaeger and Tempo"
readme = "README.md"
requires-python = ">=3.11"
dependencies = [
    "mcp>=2.0.0",
    "httpx>=0.27.0",
]

[project.scripts]
trace-lens-mcp = "trace_lens.server:main"

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"
```

Verify locally that `uvx --from . trace-lens-mcp` starts cleanly before publishing.

### Step 2: Build and Publish the Package to PyPI

Create an API token on `pypi.org` under Account Settings → API tokens.Build the wheel/sdist and upload with uv:

```Bash
uv build
UV_PUBLISH_TOKEN="pypi-..." uv publish
```

Verification: Confirm [https://pypi.org/project/trace-lens-mcp/](https://pypi.org/project/trace-lens-mcp/) loads and `uvx trace-lens-mcp` resolves cleanly from any directory.

### Step 3: Install `mcp-publisher` and Create `server.json`

1. Install the official registry CLI:

    ```Bash
    curl -L "https://github.com/modelcontextprotocol/registry/releases/latest/download/mcp-publisher_$(uname -s | tr '[:upper:]' '[:lower:]')_$(uname -m | sed 's/x86_64/amd64/;s/aarch64/arm64/').tar.gz" | tar xz mcp-publisher && sudo mv mcp-publisher /usr/local/bin/
    ```

    Verification: Run `mcp-publisher --help` to confirm the CLI is on your PATH.

2. Create `server.json` in your repository root (note that description must be 100 characters or fewer to pass schema validation, and name must use your io.github.<github-username>/... namespace):

```JSON
{
  "$schema": "https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json",
  "name": "io.github.HarshPanchal18/trace-lens-mcp",
  "description": "Analyze Jaeger and Grafana Tempo distributed traces to find critical-path bottlenecks.",
  "repository": {
    "url": "https://github.com/HarshPanchal18/trace-lens-mcp",
    "source": "github"
  },
  "version": "0.1.0",
  "packages": [
    {
      "registryType": "pypi",
      "identifier": "trace-lens-mcp",
      "version": "0.1.0",
      "transport": {
        "type": "stdio"
      },
      "environmentVariables": [
        {
          "name": "TRACE_BACKEND",
          "description": "Tracing backend type: 'jaeger' or 'tempo' (default: jaeger)",
          "isRequired": false,
          "isSecret": false
        },
        {
          "name": "TRACE_BACKEND_URL",
          "description": "Base URL of Jaeger (:16686) or Tempo (:3200) Query API",
          "isRequired": true,
          "isSecret": false
        }
      ]
    }
  ]
}
```

### Step 4: Validate, Authenticate, and Publish to the MCP Registry

1. Validate `server.json` against the schema:

    ```Bash
    $ mcp-publisher validate
    Validating against https://registry.modelcontextprotocol.io...
    ✅ server.json is valid
    ```

2. Authenticate via GitHub (proves ownership of the io.github.HarshPanchal18/* namespace):

    ```Bash
    mcp-publisher login github
    ```

3. Publish the metadata entry:

    ```Bash
    mcp-publisher publish
    ```

Verification: Query [https://registry.modelcontextprotocol.io/v0/servers?search=trace-lens-mcp](https://registry.modelcontextprotocol.io/v0/servers?search=trace-lens-mcp) or search for `trace-lens-mcp` in VS Code's MCP server gallery (@mcp in Extensions).

### Step 5: Configure Anywhere Once Published

Once on PyPI and the MCP Registry, neither you nor anyone else needs to clone the repository. Any machine with `uv` installed can run it globally in `mcp.json`:

```json
{
  "servers": {
    "trace-lens": {
      "command": "uvx",
      "args": ["trace-lens-mcp"],
      "env": {
        "TRACE_BACKEND": "jaeger",
        "TRACE_BACKEND_URL": "http://localhost:16686"
      }
    }
  }
}
```

## MCP Tool Reference

| Tool | Parameters | Behavior |
|---|---|---|
| search_slow_traces | service: str <br> min_duration_ms: int = 500 <br> lookback_minutes: int = 60 <br> limit: int = 10 | Queries /api/traces for a target service and returns traces sorted by root duration descending (trace_id ,  duration_ms ,  span_count ,  services ,  has_errors). |
| analyze_trace | trace_id: str | Fetches /api/traces/{trace_id}, normalizes spans via parse_jaeger_trace,  and returns critical_path plus spans ranked by `self_time_ms`. |
| analyze_trace_file | file_path: str | Runs the same find_bottlenecks engine against a local JSON array of flat span objects. |
