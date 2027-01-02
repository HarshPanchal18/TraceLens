<!-- mcp-name: io.github.HarshPanchal18/TraceLens -->
# TraceLens MCP

<center>
<img src="https://raw.githubusercontent.com/HarshPanchal18/TraceLens/refs/heads/main/assets/logo.svg" alt="TraceLens MCP Logo" width="120" height="120" />
<br>
Distributed trace <b>DAG analyzer and critical-path bottleneck extractor</b> for Jaeger and Grafana Tempo.
<br>
</center>

## Introduction

TraceLens MCP gives your AI assistant direct access to your observability backend. As an MCP (Model Context Protocol) server, it lets Claude, Cursor, Windsurf, Gemini CLI, and any MCP client query OpenTelemetry traces from your LLM/GenAI applications and reason about them — find expensive calls, debug errors, compare model performance, track token usage — without copy-pasting trace JSON into a chat window.

---
<!-- ![PyPI Downloads](https://img.shields.io/pypi/dd/trace-lens-mcp) | -->
![PyPI Downloads](https://img.shields.io/pypi/dw/trace-lens-mcp?style=plastic&label=PyPi%20Downloads)
<!-- ![PyPI Downloads](https://img.shields.io/pypi/dm/trace-lens-mcp) -->
[![Tracelens MCP server](https://mcprush.com/badge/tracelens-mcp/card.svg)](https://mcprush.com/to/tracelens-mcp)
[![TraceLens MCP MCP server – quality and maintenance score on Glama](https://glama.ai/mcp/servers/HarshPanchal18/TraceLens/badges/card.svg)](https://glama.ai/mcp/servers/HarshPanchal18/TraceLens)
<!-- [![TraceLens MCP MCP server – quality and maintenance score on Glama](https://glama.ai/mcp/servers/HarshPanchal18/TraceLens/badges/score.svg)](https://glama.ai/mcp/servers/HarshPanchal18/TraceLens) -->

## FAQs

### What can you do with the server?

TraceLens MCP analyzes distributed traces from Jaeger/Tempo and local trace files to identify critical-path bottlenecks.

- Search recent slow traces for a service with duration, lookback, and limit filters.
- Fetch and analyze a live trace by trace_id to rank critical-path bottlenecks and exclusive self-time.
- Analyze a local JSON array of flat span objects with the same bottleneck engine.

### Which integrations are available for this server?

- Queries **Grafana Tempo**'s Query API to search slow traces and analyze trace DAGs, critical paths, and bottlenecks.
- Queries **Jaeger**'s trace Query API to search slow traces and analyze trace DAGs, critical paths, and bottlenecks.

### How do I use this server?

1. See [installation](https://mcprush.com/harshpanchal18/tracelens-mcp#install) instructions for PyPI or local checkout.
2. Wait a few minutes for the server to deploy.
3. In the chat, type @ followed by the MCP server name and your instructions, e.g., `@TraceLens MCP Find the slowest traces from the last hour and show the top critical-path bottlenecks`

That's it! The server will respond to your query, and you can continue using it as needed.

---

## Preview

> Analyze the Jaeger trace at `schema/demo-jaeger-trace.json`. Which service is the bottleneck, what is the critical path, and why did the checkout return HTTP **500**?

I'm tracing the span durations and parent-child relationships from the supplied Jaeger JSON to identify the slowest service, the end-to-end path, and the 500 error source.

Analyzed `demo-jaeger-trace.json`.

- **Bottleneck:** `inventory-svc`, operation `reserve.stock`
  - Duration: **2,200 ms**, compared with payment’s 1,800 ms.
  - The 500 ms inventory statement is visible in `lines 38–52`.

- **Critical path:** `web-api::POST /checkout` → `inventory-svc::reserve.stock`
  - Inventory starts later and finishes last, at 3,500 ms from the trace start.

- **HTTP 500 cause:** The root checkout span explicitly records `http.status_code = 500` in `line 17`.
  - The trace contains no exception or downstream error log identifying the underlying cause. It confirms the HTTP failure but does not prove which service produced it.

---

> Analyze the Tempo trace at `schema/demo-tempo-trace.json`. Compare self-time vs total time across spans, identify the error span, and explain what caused the thumbnail generation to fail.

I'm reading the Tempo resource attributes and span hierarchy, then applying the analyzer’s exclusive-duration calculation to separate processing time from child latency.

Analyzed `demo-tempo-trace.json`:

| Span | Service | Total time | Child time | Self-time |
|---|---|---:|---:|---:|
| `POST /upload` | `video-gateway` | 4,000 ms | 3,000 ms | **1,000 ms** |
| `transcode.video` | `video-gateway` | 3,000 ms | 0 ms | **3,000 ms** |
| `thumbnails.generate` | `video-gateway` | 1,500 ms | 0 ms | **1,500 ms** |

- The bottleneck by self-time is `transcode.video` at 3,000 ms.
- The critical path is `POST /upload` → `transcode.video`, because transcode finishes at 8.5 seconds while thumbnail generation finishes earlier at 7.5 seconds.
- The error span is `thumbnails.generate`: its Tempo status is `ERROR` (`code: 2`), and it reports S3 `AccessDenied`.

Thumbnail generation failed because an S3 `PutObject` operation was blocked by the bucket policy. The exception message is: **“bucket policy blocks PutObject.”** This is independent of the longer video transcoding work.

---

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
