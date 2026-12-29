"""Shared fixtures for TraceLens test suite."""

import pytest

from trace_lens.backend import reset_backend_cache
from trace_lens.models import Span


def make_span(
    span_id: str,
    parent_span_id: str | None = None,
    service: str = "svc",
    operation: str = "op",
    start: int = 0,
    duration: int = 100_000,
    status: str = "OK",
    tags: dict | None = None,
    trace_id: str = "trace-1",
) -> Span:
    """Factory for building Span test objects (start/duration in microseconds)."""
    return Span(
        trace_id=trace_id,
        span_id=span_id,
        parent_span_id=parent_span_id,
        service_name=service,
        operation_name=operation,
        start=start,
        duration=duration,
        status=status,
        tags=tags or {},
    )


@pytest.fixture
def simple_trace():
    """Root span with no children."""
    return [make_span("root", duration=500_000)]


@pytest.fixture
def linear_trace():
    """root -> child -> grandchild, each blocking the next."""
    return [
        make_span("root", duration=1_000_000),
        make_span("child", parent_span_id="root", duration=700_000),
        make_span("grandchild", parent_span_id="child", duration=500_000),
    ]


@pytest.fixture
def branched_trace():
    """Root with two children; child_b finishes later so it is on critical path."""
    return [
        make_span("root", duration=1_000_000),
        make_span("child_a", parent_span_id="root", start=100_000, duration=400_000),
        make_span("child_b", parent_span_id="root", start=200_000, duration=900_000),
    ]


@pytest.fixture(autouse=True)
def _reset_backend_cache():
    """Auto-reset backend detection cache before every test."""
    reset_backend_cache()
