"""Unit tests for trace backends (src/trace_lens/backend.py).

Tests parsing functions directly with in-memory dicts so no network or
running Jaeger/Tempo instance is required.
"""

from typing import Any

import pytest

from trace_lens.backend import (
    get_backend_type,
    get_backend_url,
    parse_jaeger_trace,
    parse_tempo_trace,
)

# ---------------------------------------------------------------------------
# Jaeger parsing
# ---------------------------------------------------------------------------

JAEGER_TRACE: dict[str, Any] = {
    "data": [
        {
            "traceID": "trace-abc-123",
            "spans": [
                {
                    "traceID": "trace-abc-123",
                    "spanID": "span-root",
                    "operationName": "GET /recommend",
                    "processID": "p1",
                    "references": [],
                    "startTime": 1_000_000,
                    "duration": 500_000,
                    "tags": [
                        {"key": "http.status_code", "type": "int64", "value": 200},
                        {"key": "http.method", "type": "string", "value": "GET"},
                    ],
                    "logs": [],
                },
                {
                    "traceID": "trace-abc-123",
                    "spanID": "span-db",
                    "operationName": "redis.get",
                    "processID": "p2",
                    "parentSpanID": "span-root",
                    "references": [{"refType": "CHILD_OF", "spanID": "span-root"}],
                    "startTime": 1_050_000,
                    "duration": 200_000,
                    "tags": [{"key": "db.system", "type": "string", "value": "redis"}],
                    "logs": [],
                },
            ],
            "processes": {
                "p1": {"serviceName": "api-gateway"},
                "p2": {"serviceName": "cache-svc"},
            },
        }
    ]
}


def test_parse_jaeger_trace_normalizes_spans():
    spans = parse_jaeger_trace(JAEGER_TRACE)

    assert len(spans) == 2

    root = spans[0]
    assert root.trace_id == "trace-abc-123"
    assert root.span_id == "span-root"
    assert root.parent_span_id is None
    assert root.service_name == "api-gateway"
    assert root.operation_name == "GET /recommend"
    assert root.start == 1_000_000
    assert root.duration == 500_000
    assert root.status == "OK"
    assert root.tags["http.status_code"] == 200
    assert root.tags["http.method"] == "GET"

    child = spans[1]
    assert child.span_id == "span-db"
    assert child.parent_span_id == "span-root"
    assert child.service_name == "cache-svc"
    assert child.tags["db.system"] == "redis"


def test_parse_jaeger_trace_derives_error_from_tags():
    payload = dict(JAEGER_TRACE)
    span = payload["data"][0]["spans"][0]
    span["tags"] = [
        {"key": "error", "type": "bool", "value": True},
        {"key": "otel.status_code", "type": "string", "value": "ERROR"},
    ]
    spans = parse_jaeger_trace(payload)

    assert spans[0].status == "ERROR"


def test_parse_jaeger_trace_derives_error_from_logs():
    payload = dict(JAEGER_TRACE)
    span = payload["data"][0]["spans"][0]
    span["logs"] = [
        {
            "fields": [
                {"key": "event", "value": {"stringValue": "exception"}},
                {"key": "exception.message", "value": {"stringValue": "boom"}},
            ]
        }
    ]
    spans = parse_jaeger_trace(payload)

    assert spans[0].status == "ERROR"
    # _extract_log_errors stores the raw value dict, not the unwrapped scalar
    assert spans[0].tags["exception.message"] == {"stringValue": "boom"}


def test_parse_jaeger_trace_no_data_raises():
    with pytest.raises(ValueError, match="No trace data found"):
        parse_jaeger_trace({"data": []})


# ---------------------------------------------------------------------------
# Tempo parsing
# ---------------------------------------------------------------------------

TEMPO_TRACE: dict[str, Any] = {
    "resourceSpans": [
        {
            "resource": {
                "attributes": [
                    {"key": "service.name", "value": {"stringValue": "tempo-svc"}}
                ]
            },
            "scopeSpans": [
                {
                    "spans": [
                        {
                            "traceId": "0123456789abcdef0123456789abcdef",
                            "spanId": "abcdef0123456789",
                            "name": "POST /items",
                            "startTimeUnixNano": "1000000000",
                            "endTimeUnixNano": "1500000000",
                            "status": {"code": "STATUS_CODE_OK"},
                            "attributes": [
                                {
                                    "key": "http.route",
                                    "value": {"stringValue": "/items"},
                                }
                            ],
                        }
                    ]
                }
            ],
        }
    ]
}


def test_parse_tempo_trace_normalizes_otlp():
    spans = parse_tempo_trace(TEMPO_TRACE)

    assert len(spans) == 1
    s = spans[0]
    assert s.trace_id == "0123456789abcdef0123456789abcdef"
    assert s.span_id == "abcdef0123456789"
    assert s.parent_span_id is None
    assert s.service_name == "tempo-svc"
    assert s.operation_name == "POST /items"
    # nanoseconds converted to microseconds
    assert s.start == 1_000_000
    assert s.duration == 500_000
    assert s.status == "OK"
    assert s.tags["http.route"] == "/items"


def test_parse_tempo_trace_error_status():
    payload = dict(TEMPO_TRACE)
    span = payload["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
    span["status"] = {"code": 2, "message": "invalid argument"}
    spans = parse_tempo_trace(payload)

    assert spans[0].status == "ERROR"
    assert spans[0].tags["otel.status_description"] == "invalid argument"


def test_parse_tempo_trace_trace_v2_wrapper():
    payload = {
        "trace": {
            "batches": TEMPO_TRACE["resourceSpans"],
        }
    }
    spans = parse_tempo_trace(payload)
    assert len(spans) == 1


def test_parse_tempo_trace_no_batches_raises():
    with pytest.raises(ValueError, match="No span batches found"):
        parse_tempo_trace({})


# ---------------------------------------------------------------------------
# Backend configuration from environment
# ---------------------------------------------------------------------------


def test_get_backend_type_defaults_to_jaeger(monkeypatch):
    monkeypatch.delenv("TRACE_BACKEND", raising=False)
    assert get_backend_type() == "jaeger"


def test_get_backend_type_tempo(monkeypatch):
    monkeypatch.setenv("TRACE_BACKEND", "tempo")
    assert get_backend_type() == "tempo"


def test_get_backend_type_invalid(monkeypatch):
    monkeypatch.setenv("TRACE_BACKEND", "zipkin")
    with pytest.raises(ValueError, match="Unsupported TRACE_BACKEND"):
        get_backend_type()


def test_get_backend_url_explicit_env_wins(monkeypatch):
    monkeypatch.setenv("TRACE_BACKEND_URL", "http://custom:9999")
    assert get_backend_url("jaeger") == "http://custom:9999"
    assert get_backend_url("tempo") == "http://custom:9999"


def test_get_backend_url_defaults(monkeypatch):
    monkeypatch.delenv("TRACE_BACKEND_URL", raising=False)
    monkeypatch.delenv("JAEGER_URL", raising=False)
    monkeypatch.delenv("TEMPO_URL", raising=False)
    assert get_backend_url("jaeger") == "http://127.0.0.1:16686"
    assert get_backend_url("tempo") == "http://127.0.0.1:3200"
