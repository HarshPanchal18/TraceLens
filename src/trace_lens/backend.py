import os
import time
import httpx
import base64
from typing import Any

try:
    from .models import Span
except ImportError:
    from trace_lens.models import Span

type JsonDict = dict[str, Any]

DEFAULT_JAEGER_URL = "http://172.18.106.160:16686"
DEFAULT_TEMPO_URL = "http://172.18.106.160:3200"


def get_backend_type() -> str:
    backend = os.getenv("TRACE_BACKEND", "jaeger").strip().lower()

    if backend not in {"jaeger", "tempo"}:
        raise ValueError(
            f"Unsupported TRACE_BACKEND '{backend}'. Expected 'jaeger' or 'tempo'."
        )

    return backend


def get_backend_url(backend: str):
    explicit_url = os.getenv("TRACE_BACKEND_URL")
    if explicit_url:
        return explicit_url.rstrip("/")

    if backend == "tempo":
        return os.getenv("TEMPO_URL", DEFAULT_TEMPO_URL).rstrip("/")

    return os.getenv("JAEGER_URL", DEFAULT_JAEGER_URL).rstrip("/")


# --------------------------------
# Jaeger Normalization & Client
# --------------------------------

def __extract_parent_id(references: list[JsonDict]) -> str | None:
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


def parse_jaeger_trace(payload: JsonDict) -> list[Span]:
    """Normalizes a Jaeger /api/traces/{trace_id} response into Span objects."""

    traces = payload.get("data") or []
    if not traces:
        raise ValueError("No trace data found in Jaeger response.")

    trace_obj = traces[0]

    # Service metadata is normalized into a separate process map (e.g. {"p1": {"serviceName": "..."}})
    processes: dict[str, JsonDict] = trace_obj.get("processes", {})
    raw_spans: list[JsonDict] = trace_obj.get("spans", [])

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
) -> list[JsonDict]:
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

    summaries: list[JsonDict] = []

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

        summaries.append(
            {
                "trace_id": root.trace_id,
                "root_service": root.service_name,
                "root_operation": root.operation_name,
                "duration_ms": round(root.duration / 1000, 2),
                "span_count": len(spans),
                "services": sorted(
                    {s.service_name for s in spans}
                ),  # Deduplicate service names across all spans in the trace for quick overview
                "has_errors": any(s.status == "ERROR" for s in spans),
            }
        )

    # Sort slowest traces first regardless of Jaeger's internal return order
    return sorted(summaries, key=lambda t: t["duration_ms"], reverse=True)


def _extract_log_errors(raw_logs: list[JsonDict], tags: JsonDict, status: str) -> str:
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


# --------------------------------
# Grafana Tempo (OTLP JSON) Normalization & Client
# --------------------------------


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


def _unwrap_otlp_value(value_obj: JsonDict) -> Any:
    # OTLP wraps every attribute value in a single-key type envelope (e.g. {"intValue": "200"})

    if "stringValue" in value_obj:
        return value_obj["stringValue"]

    if "intValue" in value_obj:
        return int(value_obj["intValue"])

    if "floatValue" in value_obj:
        return float(value_obj["floatValue"])

    if "boolValue" in value_obj:
        return bool(value_obj["boolValue"])

    if "arrayValue" in value_obj:
        values = value_obj["arrayValue"].get("values", "")
        return [_unwrap_otlp_value(v) for v in values]

    return str(value_obj)


def _extract_otlp_attributes(raw_attrs: list[JsonDict]) -> JsonDict:
    attrs: JsonDict = {}

    for item in raw_attrs:
        key = item.get("key")
        value = item.get("value")

        # skip incomplete attribute entries lacking either a key or typed value dict
        if not key or not isinstance(value, dict):
            continue

        attrs[key] = value

    return attrs


def _extract_otlp_events(
    raw_events: list[JsonDict], tags: JsonDict, status: str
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
