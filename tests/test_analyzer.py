"""Unit tests for the bottleneck analyzer (src/trace_lens/analyzer.py)."""

from tests.conftest import make_span
from trace_lens.analyzer import (
    _merged_children_duration,
    extract_critical_path,
    find_bottlenecks,
)


def test_empty_span_list_returns_empty_result():
    result = find_bottlenecks([])

    assert result == {"bottlenecks": [], "critical_path": []}


def test_single_span_is_its_own_bottleneck(simple_trace):
    result = find_bottlenecks(simple_trace)

    bottlenecks = result["bottlenecks"]
    assert len(bottlenecks) == 1
    assert bottlenecks[0]["span_id"] == "root"
    assert bottlenecks[0]["self_time_ms"] == 500.0
    assert bottlenecks[0]["total_time_ms"] == 500.0
    assert bottlenecks[0]["on_critical_path"] is True
    assert bottlenecks[0]["status"] == "OK"
    assert result["critical_path"] == ["svc::op (500.0 ms)"]


def test_bottlenecks_ranked_by_self_time_descending(linear_trace):
    result = find_bottlenecks(linear_trace)
    bottlenecks = result["bottlenecks"]

    # grandchild: 500ms self time (no children) -> top
    assert bottlenecks[0]["span_id"] == "grandchild"
    assert bottlenecks[0]["self_time_ms"] == 500.0

    # root: 1000ms - 700ms merged child = 300ms self time -> second
    assert bottlenecks[1]["span_id"] == "root"
    assert bottlenecks[1]["self_time_ms"] == 300.0

    # child: 700ms - 500ms merged child = 200ms self time -> third
    assert bottlenecks[2]["span_id"] == "child"
    assert bottlenecks[2]["self_time_ms"] == 200.0


def test_merged_children_duration_no_overlap():
    children = [
        make_span("c1", start=0, duration=100_000),  # 0-100 ms
        make_span("c2", start=200_000, duration=100_000),  # 200-300 ms
    ]
    assert _merged_children_duration(children) == 200_000


def test_merged_children_duration_with_overlap():
    children = [
        make_span("c1", start=0, duration=200_000),  # 0-200 ms
        make_span("c2", start=100_000, duration=200_000),  # 100-300 ms (overlaps c1)
    ]
    # Union of intervals is 0-300 ms
    assert _merged_children_duration(children) == 300_000


def test_merged_children_duration_nested():
    children = [
        make_span("c1", start=0, duration=300_000),  # 0-300 ms
        make_span("c2", start=100_000, duration=100_000),  # 100-200 ms (inside c1)
    ]
    assert _merged_children_duration(children) == 300_000


def test_critical_path_follows_latest_ending_child(branched_trace):
    path = extract_critical_path(branched_trace)

    assert [s.span_id for s in path] == ["root", "child_b"]


def test_critical_path_stops_at_leaf():
    spans = [
        make_span("root", duration=1_000_000),
        make_span("leaf", parent_span_id="root", duration=600_000),
    ]
    path = extract_critical_path(spans)

    assert [s.span_id for s in path] == ["root", "leaf"]


def test_error_status_and_diagnostic_tags_preserved():
    spans = [
        make_span(
            "root",
            status="ERROR",
            tags={
                "http.status_code": 500,
                "http.method": "POST",
                "db.system": "postgres",
            },
        )
    ]
    result = find_bottlenecks(spans)

    entry = result["bottlenecks"][0]
    assert entry["status"] == "ERROR"
    assert entry["tags"]["http.status_code"] == 500
    assert entry["tags"]["http.method"] == "POST"
    assert entry["tags"]["db.system"] == "postgres"


def test_non_diagnostic_tags_are_filtered():
    spans = [
        make_span(
            "root",
            tags={
                "http.status_code": 200,
                "otel.library.name": "opentelemetry",
                "foo": "bar",
            },
        )
    ]
    result = find_bottlenecks(spans)

    entry = result["bottlenecks"][0]
    assert "http.status_code" in entry["tags"]
    assert "otel.library.name" not in entry["tags"]
    assert "foo" not in entry["tags"]
