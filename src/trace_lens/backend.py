import base64
import os
import time
from typing import Any

import httpx

try:
    from .models import Span
except ImportError:
    from trace_lens.models import Span

DEFAULT_JAEGER_URL = "http://127.0.0.1:16686"
DEFAULT_TEMPO_URL = "http://127.0.0.1:3200"


# Backend auto-detection cache (avoids re-probing on every call)
_detected_backend: str | None = None


def reset_backend_cache() -> None:
    """Clear the auto-detection cache. Used by tests."""
    global _detected_backend
    _detected_backend = None


def detect_backend_type(base_url: str) -> str:
    """
    Probe the backend URL to detect whether it is Jaeger or Tempo.

    Jaeger exposes GET /api/services returning {"data": [...]}
    Tempo exposes GET /ready returning 200 OK
    """
    global _detected_backend
    if _detected_backend is not None:
        return _detected_backend

    base_url = base_url.rstrip("/")

    # Probe Jaeger
    try:
        with httpx.Client(timeout=5.0) as client:
            response = client.get(f"{base_url}/api/services")
            if response.status_code == 200:
                payload = response.json()
                if isinstance(payload, dict) and "data" in payload:
                    _detected_backend = "jaeger"
                    return "jaeger"
    except Exception:
        pass

    # Probe Tempo
    try:
        with httpx.Client(timeout=5.0) as client:
            response = client.get(f"{base_url}/ready")
            if response.status_code == 200:
                _detected_backend = "tempo"
                return "tempo"
    except Exception:
        pass

    # Fallback to Jaeger
    _detected_backend = "jaeger"
    return "jaeger"


def get_backend_type() -> str:
    backend = os.getenv(key="TRACE_BACKEND", default="auto").strip().lower()

    if backend in {"jaeger", "tempo"}:
        return backend

    if backend == "auto":
        base_url = os.getenv("TRACE_BACKEND_URL")
        if not base_url:
            return "jaeger"
        return detect_backend_type(base_url)

    raise ValueError(
        f"Unsupported TRACE_BACKEND '{backend}'. Expected 'jaeger', 'tempo', or 'auto'."
    )


def get_backend_url(backend: str):
    explicit_url = os.getenv("TRACE_BACKEND_URL")
    if explicit_url:
        return explicit_url.rstrip("/")

    if backend == "tempo":
        return os.getenv("TEMPO_URL", DEFAULT_TEMPO_URL).rstrip("/")

    return os.getenv("JAEGER_URL", DEFAULT_JAEGER_URL).rstrip("/")


# Jaeger Normalization & Client


def __extract_parent_id(references: list[dict[str, Any]]) -> str | None:
    """
    Jaeger stores parent-child links inside a list of reference dicts rather than a direct parent key.
    This method finds the CHILD_OF parent spanID from Jaeger's references list.
    """

    for ref in references:
        # only bind direct synchronous CHILD_OF parents, ignore FOLLOWS_FROM
        if ref.get("refType") == "CHILD_OF" and ref.get("spanID"):
            return ref["spanID"]

    return None


def __extract_tags(raw_tags: list[dict[str, Any]]) -> tuple[dict[str, Any], str]:
    """Converts Jaeger's [{key,value}] tag list into a flat dict and derives status"""

    tags: dict[str, Any] = {}
    status = "OK"

    # Jaeger encodes span attributes as a list of {"key": ..., "type": ..., "value": ...} objects
    for item in raw_tags:
        key = item.get("key")
        val = item.get("value")

        # skip malformed tag entries lacking a key name
        if not key:
            continue

        tags[key] = val

        # Derive a unified error state across OpenTracing ('error'),
        # OpenTelemetry ('otel.status_code'), and HTTP semantic conventions ('http.status_code')
        if key == "error" and val is True:
            status = "ERROR"
        elif key == "otel.status_code" and str(val).upper() == "ERROR":
            status = "ERROR"
        elif key == "http.status_code" and isinstance(val, int) and val >= 500:
            status = "ERROR"

    return tags, status


def parse_jaeger_trace(payload: dict[str, Any]) -> list[Span]:
    """Normalizes a Jaeger /api/traces/{trace_id} response into Span objects."""

    traces = payload.get("data") or []
    if not traces:
        raise ValueError("No trace data found in Jaeger response.")

    trace_obj = traces[0]

    # Service metadata is normalized into a separate process map (e.g. {"p1": {"serviceName": "..."}})
    processes: dict[str, dict[str, Any]] = trace_obj.get("processes", {})
    raw_spans: list[dict[str, Any]] = trace_obj.get("spans", [])

    spans: list[Span] = []

    for raw in raw_spans:
        # Resolve the span's processID pointer back to its actual microservice name
        proc_id = raw.get("processID", "")
        service_name = processes.get(proc_id, {}).get("serviceName", "unknown-service")

        # Flatten tag list into a dict and infer OK/ERROR status in a single pass
        tags, status = __extract_tags(raw.get("tags", []))

        # merge any exception events recorded in Jaeger span logs
        status = _extract_log_errors(raw.get("logs", []), tags, status)

        spans.append(
            Span(
                trace_id=raw["traceID"],
                span_id=raw["spanID"],
                parent_span_id=__extract_parent_id(raw.get("references", [])),
                service_name=service_name,
                operation_name=raw["operationName"],
                start=int(raw["startTime"]),  # Cast timestamps explicitly
                duration=int(raw["duration"]),
                status=status,
                tags=tags,
            )
        )

    return spans


async def fetch_jaeger_trace(trace_id: str, base_url: str) -> list[Span]:
    """Fetches a trace by ID from Jaeger and returns normalized Span objects."""

    url = f"{base_url}/api/traces/{trace_id.strip()}"

    async with httpx.AsyncClient(timeout=15.0) as client:
        response = await client.get(url)

        # Convert Jaeger's 404 into a clean ValueError so the MCP tool returns a readable message
        if response.status_code == 404:
            raise ValueError(f"Trace {trace_id} not found in Jaeger")

        response.raise_for_status()

        return parse_jaeger_trace(response.json())


async def search_jaeger_traces(
    service: str,
    base_url: str,
    min_duration_ms: int = 500,
    lookback_minutes: int = 60,
    limit: int = 10,
) -> list[dict[str, Any]]:
    """Queries Jaeger for slow traces matching a service and returns compact summaries."""

    # Jaeger's /api/traces endpoint expects start/end bounds in epoch microseconds
    end_us = int(time.time() * 1_000_000)
    start_us = end_us - (lookback_minutes * 60 * 1_000_000)

    url = f"{base_url}/api/traces"
    params = {
        "service": service,
        "minDuration": f"{min_duration_ms}ms",
        "start": start_us,
        "end": end_us,
        "limit": limit,
    }

    async with httpx.AsyncClient(timeout=15.0) as client:
        response = await client.get(url, params=params)
        response.raise_for_status()
        payload = response.json()

    summaries: list[dict[str, Any]] = []

    # Each item in payload["data"] is a full trace object containing its own spans and processes map
    for trace_obj in payload.get("data") or []:
        # Wrap the single trace_obj in {"data": [...]} to reuse parse_jaeger_trace normalization
        spans = parse_jaeger_trace({"data": [trace_obj]})
        if not spans:
            continue

        by_id = {s.span_id: s for s in spans}
        roots = [
            s for s in spans if not s.parent_span_id or s.parent_span_id not in by_id
        ]

        # Pick the longest root span as the trace entry point else fall back to spans[0]
        root = max(roots, key=lambda s: s.duration) if roots else spans[0]

        summaries.append({
            "trace_id": root.trace_id,
            "root_service": root.service_name,
            "root_operation": root.operation_name,
            "duration_ms": round(root.duration / 1000, 2),
            "span_count": len(spans),
            "services": sorted({
                s.service_name for s in spans
            }),  # Deduplicate service names across all spans in the trace for quick overview
            "has_errors": any(s.status == "ERROR" for s in spans),
        })

    # Sort slowest traces first regardless of Jaeger's internal return order
    return sorted(summaries, key=lambda t: t["duration_ms"], reverse=True)


def _extract_log_errors(
    raw_logs: list[dict[str, Any]], tags: dict[str, Any], status: str
) -> str:
    # OpenTelemetry stores span.record_exception() payloads inside Jaeger's 'logs' array

    for entry in raw_logs:
        fields = {
            f["key"]: f["value"]
            for f in entry.get("fields", [])
            if "key" in f and "value" in f
        }

        if fields.get("event") == "exception" or "exception.message" in fields:
            status = "ERROR"

            if "exception.type" in fields:
                tags["exception.type"] = fields["exception.type"]

            if "exception.message" in fields:
                tags["exception.message"] = fields["exception.message"]

    return status


# Grafana Tempo (OTLP JSON) Normalization & Client


def _normalize_otlp_id(raw_id: str) -> str:
    # Tempo's HTTP API usually returns lowercase hex IDs, but standard OTLP Protobuf-JSON
    # exporters encode 16-byte trace IDs (24 chars) and 8-byte span IDs (12 chars) in Base64

    cleaned = raw_id.strip()
    if not cleaned:
        return ""

    try:
        # if it is already valid hexadecimal, normalize casing and return directly
        int(cleaned, base=16)
        return cleaned.lower()
    except ValueError:
        # decode Base64 bytes into lowercase hex so parent/child ID lookups match consistently
        return base64.b64decode(cleaned).hex()


def _unwrap_otlp_value(value_obj: dict[str, Any]) -> Any:
    # Support both standard OTLP camelCase ('stringValue') and Tempo snake_case ('string_value')

    for key in ("stringValue", "string_value"):
        if key in value_obj:
            return value_obj[key]
    for key in ("intValue", "int_value"):
        if key in value_obj:
            return int(value_obj[key])
    for key in ("doubleValue", "double_value"):
        if key in value_obj:
            return float(value_obj[key])
    for key in ("boolValue", "bool_value"):
        if key in value_obj:
            return bool(value_obj[key])
    for key in ("arrayValue", "array_value"):
        if key in value_obj:
            values = value_obj[key].get("values", [])
            return [_unwrap_otlp_value(v) for v in values]

    return str(value_obj)


def _extract_otlp_attributes(raw_attrs: list[dict[str, Any]]) -> dict[str, Any]:
    attrs: dict[str, Any] = {}

    for item in raw_attrs:
        key = item.get("key")
        value = item.get("value")

        # skip incomplete attribute entries lacking either a key or typed value dict
        if not key or not isinstance(value, dict):
            continue

        attrs[key] = _unwrap_otlp_value(value)

    return attrs


def _extract_otlp_events(
    raw_events: list[dict[str, Any]], tags: dict[str, Any], status: str
) -> str:
    # OTLP records span.record_exception() calls inside the span's 'events' list

    for event in raw_events:
        event_attrs = _extract_otlp_attributes(event.get("attributes", []))

        if event.get("name") == "exception" or "exception.message" in event_attrs:
            status = "ERROR"

            if "exception.type" in event_attrs:
                tags["exception.type"] = event_attrs["exception.type"]

            if "exception.message" in event_attrs:
                tags["exception.message"] = event_attrs["exception.message"]

    return status


def parse_tempo_trace(payload: dict[str, Any]) -> list[Span]:
    # Tempo v1 returns top-level 'batches', while raw OTLP exports use 'resourceSpans', and Tempo v2 wraps under 'trace'

    trace = payload.get("trace")
    root = trace if isinstance(trace, dict) else payload

    batches = (
        root.get("batches")
        or root.get("resourceSpans")
        or root.get("resource_spans")
        or []
    )
    if not batches:
        raise ValueError("No span batches found in Tempo OTLP response")

    spans: list[Span] = []

    # each batch groups spans emitted by a single service/resource. outer loop
    for batch in batches:
        resource_attrs = _extract_otlp_attributes(
            batch.get("resource", {}).get("attributes", [])
        )

        # service identity lives inside resource.attributes['service.name']
        service_name = str(resource_attrs.get("service.name", "unknown-service"))

        # instrumentation scope (formerly instrumentationLibrarySpans). middle loop
        scope_span_list = (
            batch.get("scopeSpans")
            or batch.get("scope_spans")
            or batch.get("instrumentation_library_spans")
            or batch.get("instrumentationLibrarySpans")
            or []
        )

        for scope_block in scope_span_list:
            # individual spans belonging to this service and instrumentation scope. inner loop
            for raw in scope_block.get("spans", []):
                tags = _extract_otlp_attributes(raw.get("attributes", []))

                # OTLP encodes status as {"code": "STATUS_CODE_ERROR" | 2, "message": "..."}
                status_obj = raw.get("status", {})
                raw_code = status_obj.get("code")

                is_error = (
                    raw_code in {"STATUS_CODE_ERROR", 2}
                    or tags.get("error") is True
                    or (
                        isinstance(tags.get("http.status_code"), int)
                        and tags["http.status_code"] >= 500
                    )
                )

                status = "ERROR" if is_error else "OK"

                if status_obj.get("message"):
                    tags["otel.status_description"] = status_obj["message"]

                # extract any exception events attached to this span
                status = _extract_otlp_events(raw.get("events", []), tags, status)

                # OTLP stores timestamps as stringified nanoseconds; convert to integer microseconds
                start_ns = int(
                    raw["startTimeUnixNano"] or raw.get("start_time_unix_nano") or 0
                )
                end_ns = int(
                    raw.get("endTimeUnixNano")
                    or raw.get("end_time_unix_nano")
                    or start_ns
                )
                start_us = start_ns // 1000
                duration_us = max((end_ns - start_ns) // 1000, 0)

                # Root spans omit parentSpanId or set it to an empty string
                raw_parent = raw.get("parentSpanId") or raw.get("parent_span_id") or ""
                parent_id = _normalize_otlp_id(raw_parent) if raw_parent else None

                raw_trace_id = raw["traceId"] or raw["trace_id"] or ""
                raw_span_id = raw["spanId"] or raw["span_id"] or ""

                spans.append(
                    Span(
                        trace_id=_normalize_otlp_id(raw_trace_id),
                        span_id=_normalize_otlp_id(raw_span_id),
                        parent_span_id=parent_id or None,
                        service_name=service_name,
                        operation_name=raw["name"],
                        start=start_us,
                        duration=duration_us,
                        status=status,
                        tags=tags,
                    )
                )

    if not spans:
        sample_keys = list(batches[0].keys()) if batches else []
        raise ValueError(
            f"Tempo trace contained zero spans (batch keys: {sample_keys})."
        )

    return spans


async def fetch_tempo_trace(trace_id: str, base_url: str) -> list[Span]:
    url = f"{base_url}/api/traces/{trace_id.strip()}"

    async with httpx.AsyncClient(timeout=15.0) as client:
        response = await client.get(url)

        if response.status_code == 404:
            raise ValueError(f"Trace '{trace_id}' not found in Tempo")

        response.raise_for_status()

        return parse_tempo_trace(response.json())


async def search_tempo_traces(
    service: str,
    base_url: str,
    min_duration_ms: int = 500,
    lookback_minutes: int = 60,
    limit: int = 10,
) -> list[dict[str, Any]]:

    # Tempo's /api/search endpoint expects epoch seconds (unlike Jaeger's microseconds)
    end_sec = int(time.time())
    start_sec = end_sec - (lookback_minutes * 60)

    # build a TraceQL selector matching the target service and min duration threshold
    traceql_query = (
        f'{{resource.service.name = "{service}" && duration >= {min_duration_ms}ms }}'
    )
    url = f"{base_url}/api/search"
    params = {"q": traceql_query, "start": start_sec, "end": end_sec, "limit": limit}

    async with httpx.AsyncClient(timeout=15.0) as client:
        response = await client.get(url, params=params)
        response.raise_for_status()
        payload = response.json()

    summaries: list[dict[str, Any]] = []

    # Tempo's search response returns pre-aggregated trace metadata under 'traces'
    for trace in payload.get("traces") or []:
        trace_id = _normalize_otlp_id(trace.get("traceID", ""))
        if not trace_id:
            continue

        summaries.append({
            "trace_id": trace_id,
            "root_service": trace.get("rootServiceName", service),
            "root_operation": trace.get("rootTraceName", "unknown-operation"),
            "duration_ms": round(float(trace.get("durationMs", 0)), 2),
        })

    return sorted(summaries, key=lambda t: t["duration_ms"], reverse=True)


# Unified Backend Dispatchers


async def fetch_trace(trace_id: str) -> list[Span]:
    backend = get_backend_type()
    base_url = get_backend_url(backend)

    if backend == "tempo":
        return await fetch_tempo_trace(trace_id, base_url)
    return await fetch_jaeger_trace(trace_id, base_url)


async def search_traces(
    service: str,
    min_duration_ms: int = 500,
    lookback_minutes: int = 60,
    limit: int = 10,
) -> list[dict[str, Any]]:
    backend = get_backend_type()
    base_url = get_backend_url(backend)

    if backend == "tempo":
        return await search_tempo_traces(
            service=service,
            base_url=base_url,
            min_duration_ms=min_duration_ms,
            lookback_minutes=lookback_minutes,
            limit=limit,
        )

    return await search_jaeger_traces(
        service=service,
        base_url=base_url,
        min_duration_ms=min_duration_ms,
        lookback_minutes=lookback_minutes,
        limit=limit,
    )
