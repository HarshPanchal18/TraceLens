# Trace Lens MCP

Distributed trace DAG analyzer and bottleneck extractor MCP server

## Which child has took longer span from the start to end of a unit process regardless of any compute described in `sample_spans.json`? (v0.1.0)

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

## Critical Path Walk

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

### One Edge Case to Keep in Mind

Right now, `extract_critical_path` assumes a parent waits synchronously until its latest child finishes (`max(kids, key=lambda c: c.end)`).

Later, if you analyze asynchronous **fire-and-forget** spans (like publishing to Kafka where a consumer processes it 5 seconds after the HTTP response already returned),
we can filter candidate children to `c.end <= current.end + clock_skew_tolerance` so background workers don't hijack the synchronous request's critical path.

## Jaeger setup

Install requirements:

  ```bash
  curl -LsSf https://astral.sh/uv/install.sh | sh  # install uv
  uv init --package # only for a new project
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

## Preview of All service's tracings

![traces.png](./assets/traces.png)

- In waterfall, Hover over the black middle strip of the trace which is identified as **critical-path** by saying `A segment on the critical path of the overall trace/request/workflow`.

- `api-gateway` (`POST /recommend`): The black line runs from `0µs` to `~550ms` while the gateway is actively working. Once `embedding-svc` starts at `~550ms`, the black line disappears from `api-gateway` (because it is now sitting idle waiting) and reappears as a tiny sliver at the very end (`~1.41s` $\rightarrow$ `1.46s`) for response serialization.
- `feature-store` (`redis.get`, `200.47ms`): Solid brown bar with no black strip - Jaeger visually confirms it ran concurrently and never blocked the request.
- `embedding-svc` (`onnx.encode`, `853.81ms`): The black strip runs from `~550ms` until `1.28s` (its own self-time), pauses while waiting on `vector-db`, and resumes briefly after `qdrant.search` finishes.
- `vector-db` (`qdrant.search`, `120.31ms`): Black strip runs across the entire bar because it is a leaf span on the critical path.

### Why total duration is 1.46s instead of 1.0s?

`SimpleSpanProcessor` exports each span synchronously over HTTP when its with block exits, so the first run incurred `~450ms` of cold HTTP connection setup.
