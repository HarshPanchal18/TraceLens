import os
import httpx
from typing import Any

try:
    from .models import Span
except ImportError:
    from trace_lens.models import Span

DEFAULT_JAEGER_URL = "http://172.18.106.160:4318"

type JsonDict = dict[str, Any]


def get_jaeger_url() -> str:
    return os.getenv("JAEGER_URL", DEFAULT_JAEGER_URL).rstrip("/")


def __extract_parent_id(references: list[JsonDict]) -> str | None:
    """Finds the CHILD_OF parent spanID from Jaeger's references list."""

    for ref in references:
        if ref.get("refType") == "CHILD_OF" and ref.get("spanID"):
            return ref["spanID"]

    return None


def __extract_tags(raw_tags: list[dict[str, Any]]) -> tuple[dict[str, Any], str]:
    """Converts Jaeger's [{key,value}] tag list into a flat dict and derives status"""

    tags: dict[str, Any] = {}
    status = "OK"

    for item in raw_tags:
        key = item.get("key")
        val = item.get("value")
        if not key:
            continue

        tags[key] = val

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

    processes: dict[str, JsonDict] = trace_obj.get("processes", {})
    raw_spans: list[JsonDict] = trace_obj.get("spans", [])

    spans: list[Span] = []

    for raw in raw_spans:
        proc_id = raw.get("processID", "")
        service_name = processes.get(proc_id, {}).get("serviceName", "unknown-service")
        tags, status = __extract_tags(raw.get("tags", []))

        spans.append(
            Span(
                trace_id=raw["traceID"],
                span_id=raw["spanID"],
                parent_span_id=__extract_parent_id(raw.get("references", [])),
                service_name=service_name,
                operation_name=raw["operationName"],
                start=int(raw["startTime"]),
                duration=int(raw["duration"]),
                status=status,
                tags=tags,
            )
        )

    return spans


async def fetch_jaeger_trace(trace_id: str) -> list[Span]:
    """Fetches a trace by ID from Jaeger and returns normalized Span objects."""

    url = f"{get_jaeger_url()}/api/traces/{trace_id.strip()}"

    async with httpx.AsyncClient(timeout=15.0) as client:
        response = await client.get(url)
        if response.status_code == 404:
            raise ValueError(f"Trace {trace_id}")

        response.raise_for_status()

        return parse_jaeger_trace(response.json())


async def search_jaeger_traces(
    service: str, min_duration_ms: int = 500, limit: int = 10
) -> list[JsonDict]:
    """Queries Jaeger for slow traces matching a service and returns compact summaries."""

    url = f"{get_jaeger_url()}/api/traces"
    params = {"service": service, "minDuration": f"{min_duration_ms}ms", "limit": limit}

    async with httpx.AsyncClient(timeout=15.0) as client:
        response = await client.get(url, params=params)
        response.raise_for_status()
        payload = response.json()

    summaries: list[JsonDict] = []

    for trace_obj in payload.get("data") or []:
        spans = parse_jaeger_trace({"data": [trace_obj]})
        if not spans:
            continue

        by_id = {s.span_id for s in spans}
        roots = [
            s for s in spans if not s.parent_span_id or s.parent_span_id not in by_id
        ]

        root = max(roots, key=lambda s: s.duration) if roots else spans[0]

        summaries.append(
            {
                "trace_id": root.trace_id,
                "root_service": root.service_name,
                "root_operation": root.operation_name,
                "duration_ms": round(root.duration / 1000, 2),
                "span_count": len(spans),
                "services": sorted({s.service_name for s in spans}),
                "has_errors": any(s.status == "ERROR" for s in spans),
            }
        )

    return sorted(summaries, key=lambda t: t["duration_ms"], reverse=True)
