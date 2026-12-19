# Trace Lens MCP

Distributed trace DAG analyzer and bottleneck extractor MCP server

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

## Project Evaluotions over time

### Which child has took longer span from the start to end of a unit process regardless of any compute described in `sample_spans.json`? (v0.1.0)

```json
{
  "result": [
    {
      "service": "embedding-svc",
      "operation": "onnx.encode",
      "span_id": "embed",
      "self_time_ms": 730.0,
      "total_time_ms": 850.0
    },
    {
      "service": "feature-store",
      "operation": "redis.get",
      "span_id": "feat",
      "self_time_ms": 200.0,
      "total_time_ms": 200.0
    },
    {
      "service": "vector-db",
      "operation": "qdrant.search",
      "span_id": "qdrant",
      "self_time_ms": 120.0,
      "total_time_ms": 120.0
    },
    {
      "service": "api-gateway",
      "operation": "POST /recommend",
      "span_id": "root",
      "self_time_ms": 100.0,
      "total_time_ms": 1000.0
    }
  ]
}
```

The `find_bottlenecks` measures unexplained _wall-clock duration_ inside each span, purely from start-to-end timestamps, completely agnostic to why that time passed (CPU compute, locks, sleep, or uninstrumented network waits).

Every span is treated like a **black-box** stopwatch:

$$\text{Self Time} = \text{Total Stopwatch Time} - \text{Time Sub-Stopwatches Were Running}$$

Because we are strictly analyzing timestamp geometry right now, any time a span's stopwatch is ticking while none of its recorded child stopwatches are ticking gets attributed to that span as `self_time` regardless of whether it was burning 100% CPU or sitting completely idle waiting on a lock

---

### Critical Path Walk

```json
{
  "result": {
      "critical_path": [  // The exact synchronous chain that dictated the 1000ms response time
      "api-gateway::POST /recommend (1000.0 ms)",
      "embedding-svc::onnx.encode (850.0 ms)",
      "vector-db::qdrant.search (120.0 ms)"
    ],
    "bottlenecks": [
      {
        "service": "embedding-svc",
        "operation": "onnx.encode",
        "span_id": "embed",
        "parent_span_id": "root",
        "offset_ms": 100.0,       // ran from 100ms to 950ms
        "self_time_ms": 730.0,    // spent 730ms doing its own work, handed off 120ms to vector-db
        "total_time_ms": 850.0,   // spent 850ms total
        "on_critical_path": true  // fixing this service would give the biggest latency drop
      },
      {
        "service": "feature-store",
        "operation": "redis.get",
        "span_id": "feat",
        "parent_span_id": "root",
        "offset_ms": 50.0,      // ran from 50ms to 250ms
        "self_time_ms": 200.0,  // took 200ms of its own, no children, ran concurrently with embedding-svc
        "total_time_ms": 200.0,
        "on_critical_path": false
      },
      {
        "service": "vector-db",
        "operation": "qdrant.search",
        "span_id": "qdrant",
        "parent_span_id": "embed",
        "offset_ms": 800.0,       // ran from 800ms to 920ms
        "self_time_ms": 120.0,
        "total_time_ms": 120.0,
        "on_critical_path": true  // critical leaf, called by embedding-svc
      },
      {
        "service": "api-gateway",
        "operation": "POST /recommend",
        "span_id": "root",
        "parent_span_id": null,
        "offset_ms": 0.0,
        "self_time_ms": 100.0,  // + 900ms spent waiting on its parallel children
        "total_time_ms": 1000.0,
        "on_critical_path": true
      }
    ]
  }
}
```

Even though `feature-store` spent `200ms` of self-time (more than `vector-db`'s 120 ms),
optimizing `feature-store` wouldn't shave a single millisecond off the user's request because it ran in **parallel** and finished 700ms before `embedding-svc`!

That distinction (`self_time_ms` + `on_critical_path`) is what makes trace analysis actionable.

Because both have the same **parent_span_id** ("root") and embedding-svc started at 100 ms—before feature-store finished at 250 ms—their time windows [50, 250] and [100, 950] overlap between 100 ms and 250 ms.
That proves they executed in parallel rather than waiting for one to finish before starting the other.

(Contrast that with `vector-db`, whose **parent_span_id** is `embed` and **offset_ms** is `800.0` - it started inside **embedding-svc**'s [100, 950] window as a _nested child call_, not a parallel sibling.)

#### One Edge Case to Keep in Mind

Right now, `extract_critical_path` assumes a parent waits synchronously until its latest child finishes (`max(kids, key=lambda c: c.end)`).

Later, if you analyze asynchronous **fire-and-forget** spans (like publishing to Kafka where a consumer processes it 5 seconds after the HTTP response already returned),
we can filter candidate children to `c.end <= current.end + clock_skew_tolerance` so background workers don't hijack the synchronous request's critical path.

### Jaeger setup

Install requirements:

  ``````bash
  curl -LsSf https://astral.sh/uv/install.sh | sh  # install uv
  uv init --package # only for a new project
```

  uv add opentelemetry-sdk
  uv add opentelemetry-exporter-otlp-proto-http
  uv sync
  ```

Start Docker container of Jaeger to trace our 4 services:

  ```bash
  docker run -d --name jaeger \
    -p 16686:16686 \
    -p 4317:4317 \
    -p 4318:4318 \
    jaegertracing/all-in-one:latest
  ```

Open `http://localhost:16686` to verify the UI loads (the Service dropdown will be empty until a trace arrives).

### Preview of All service's tracings

![traces.png](./assets/traces.png)

- In waterfall, Hover over the black middle strip of the trace which is identified as **critical-path** by saying `A segment on the critical path of the overall trace/request/workflow`.

- `api-gateway` (`POST /recommend`): The black line runs from `0µs` to `~550ms` while the gateway is actively working. Once `embedding-svc` starts at `~550ms`, the black line disappears from `api-gateway` (because it is now sitting idle waiting) and reappears as a tiny sliver at the very end (`~1.41s` $\rightarrow$ `1.46s`) for response serialization.
- `feature-store` (`redis.get`, `200.47ms`): Solid brown bar with no black strip - Jaeger visually confirms it ran concurrently and never blocked the request.
- `embedding-svc` (`onnx.encode`, `853.81ms`): The black strip runs from `~550ms` until `1.28s` (its own self-time), pauses while waiting on `vector-db`, and resumes briefly after `qdrant.search` finishes.
- `vector-db` (`qdrant.search`, `120.31ms`): Black strip runs across the entire bar because it is a leaf span on the critical path.

#### Why total duration is 1.46s instead of 1.0s?

`SimpleSpanProcessor` exports each span synchronously over HTTP when its with block exits, so the first run incurred `~450ms` of cold HTTP connection setup.

### End-to-end live analysis against Jaeger

1. Start Jaeger
2. Start MCP Server, Connect the server
3. Emit Traces to the Jaeger (`python3 emit_tracer.py`)
4. Search Jaeger for recent slow traces involving a target service (e.x. `api-gateway`) so you can pick a `trace_id` to inspect with `analyze_trace`

    ```json
    [
      {
        "trace_id": "3301fc12a95ac936747445f7fc98fe3d",
        "root_service": "api-gateway",
        "root_operation": "POST /recommend",
        "duration_ms": 1492.89,
        "span_count": 4,
        "services": ["api-gateway", "embedding-svc", "feature-store", "vector-db"],
        "has_errors": false
      }
    ]
    ```

5. After getting `trace_id` from emitter, pass it under `analyze_trace` tool to get result similar to:

    ```json
    {
      "critical_path": [
        "api-gateway::POST /recommend (1508.36 ms)",
        "embedding-svc::onnx.encode (873.39 ms)",
        "vector-db::qdrant.search (134.88 ms)"
      ],
      "bottlenecks": [
        {
          "service": "embedding-svc",
          "operation": "onnx.encode",
          "span_id": "5b591f5ce0e42649",
          "parent_span_id": "5974d1c3c6b7a117",
          "offset_ms": 551.99,
          "self_time_ms": 738.51,
          "total_time_ms": 873.39,
          "on_critical_path": true
        },
        {
          "service": "api-gateway",
          "operation": "POST /recommend",
          "span_id": "5974d1c3c6b7a117",
          "parent_span_id": null,
          "offset_ms": 0.0,
          "self_time_ms": 584.02,
          "total_time_ms": 1508.36,
          "on_critical_path": true
        },
        {
          "service": "feature-store",
          "operation": "redis.get",
          "span_id": "0ea8b6f0b2027b74",
          "parent_span_id": "5974d1c3c6b7a117",
          "offset_ms": 501.04,
          "self_time_ms": 200.47,
          "total_time_ms": 200.47,
          "on_critical_path": false
        },
        {
          "service": "vector-db",
          "operation": "qdrant.search",
          "span_id": "105d57b43d368d0c",
          "parent_span_id": "5b591f5ce0e42649",
          "offset_ms": 1282.63,
          "self_time_ms": 134.88,
          "total_time_ms": 134.88,
          "on_critical_path": true
        }
      ]
    }
    ```

>`search_slow_traces` $\rightarrow$ `fetch_jaeger_trace` $\rightarrow$ `parse_jaeger_trace` $\rightarrow$ `find_bottlenecks`

#### What this live output shows

- **Critical Path Verified**: `api-gateway` (1508.36 ms) $\rightarrow$ `embedding-svc` (873.39 ms) $\rightarrow$ `vector-db` (134.88 ms) matches Jaeger's waterfall down to the millisecond.

- **Parallelism Confirmed via Coordinates**: Both `feature-store` (offset_ms: 501.04, ends at 701.51 ms) and `embedding-svc` (offset_ms: 551.99, ends at 1425.38 ms) share parent_span_id: "5974d1c3c6b7a117", overlap between 551.99 ms and 701.51 ms, and `feature-store` is accurately flagged `"on_critical_path": false`.

- **Real Instrumentation Overhead Caught**: Notice how `api-gateway` jumped from 100 ms in your synthetic JSON to 584.02 ms of self-time here. Because `emit_trace.py` uses **SimpleSpanProcessor** (which blocks synchronously on HTTP export), trace-lens caught the ~480 ms spent opening HTTP connections to Jaeger while `POST /recommend` was still open.

---

#### _(Optional quick test)_

If you want to verify error surfacing, temporarily add `**db_span.record_exception(TimeoutError("Qdrant search timed out after 120ms"))**` inside `emit_trace.py`'s `qdrant.search` block, emit a trace, and inspect it.

E.x.

```python
def call_embedding_pipeline(parent_ctx: context.Context) -> None:
    time.sleep(0.05)    # stagger start by 50ms
    with embed_tracer.start_as_current_span("onnx.encode", context=parent_ctx) as embed_span:
        embed_span.set_attribute("model.name", "bge-small-en")
        time.sleep(0.73)    # 730ms of self-work

        child_ctx = trace.set_span_in_context(embed_span)
        with qdrant_tracer.start_as_current_span("qdrant.search",context=child_ctx) as db_span:
            db_span.set_attribute("db.system","qdrant")
            db_span.record_exception(
                TimeoutError("Qdrant search timed out after 120ms")
            )  # Records an exception as a span event.
            time.sleep(0.12)    # 120ms
```

`vector-db` will flip to **"status": "ERROR"** with **"exception.type": "TimeoutError"** and **"exception.message": "Qdrant search timed out after 120ms"**.

```json
{
  "critical_path": [
    "api-gateway::POST /recommend (1466.73 ms)",
    "embedding-svc::onnx.encode (854.34 ms)",
    "vector-db::qdrant.search (120.87 ms)"
  ],
  "bottlenecks": [
    {
      "service": "embedding-svc",
      "operation": "onnx.encode",
      "span_id": "2d09ddde1d159827",
      "parent_span_id": "af77383581fd99a9",
      "offset_ms": 558.85,
      "self_time_ms": 733.47,
      "total_time_ms": 854.34,
      "on_critical_path": true,
      "status": "OK",
      "tags": { "model.name": "bge-small-en" }
    },
    {
      "service": "api-gateway",
      "operation": "POST /recommend",
      "span_id": "af77383581fd99a9",
      "parent_span_id": null,
      "offset_ms": 0.0,
      "self_time_ms": 561.25,
      "total_time_ms": 1466.73,
      "on_critical_path": true,
      "status": "OK",
      "tags": { "http.method": "POST" }
    },
    {
      "service": "feature-store",
      "operation": "redis.get",
      "span_id": "a7fe28c006d6810b",
      "parent_span_id": "af77383581fd99a9",
      "offset_ms": 507.71,
      "self_time_ms": 200.19,
      "total_time_ms": 200.19,
      "on_critical_path": false,
      "status": "OK",
      "tags": { "db.system": "redis" }
    },
    {
      "service": "vector-db",
      "operation": "qdrant.search",
      "span_id": "b050a41bc2f15d10",
      "parent_span_id": "2d09ddde1d159827",
      "offset_ms": 1289.19,
      "self_time_ms": 120.87,
      "total_time_ms": 120.87,
      "on_critical_path": true,
      "status": "ERROR",
      "tags": {
        "db.system": "qdrant",
        "exception.type": "TimeoutError",
        "exception.message": "Qdrant search timed out after 120ms"
      }
    }
  ]
}
```

### MCP Tool Reference

| Tool | Parameters | Behavior |
|---|---|---|
| search_slow_traces | service: str <br> min_duration_ms: int = 500 <br> lookback_minutes: int = 60 <br> limit: int = 10 | Queries /api/traces for a target service and returns traces sorted by root duration descending (trace_id ,  duration_ms ,  span_count ,  services ,  has_errors). |
| analyze_trace | trace_id: str | Fetches /api/traces/{trace_id}, normalizes spans via parse_jaeger_trace,  and returns critical_path plus spans ranked by `self_time_ms`. |
| analyze_trace_file | file_path: str | Runs the same find_bottlenecks engine against a local JSON array of flat span objects. |
