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
