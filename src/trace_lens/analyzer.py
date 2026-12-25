from collections import defaultdict

from .models import Span


def _merged_children_duration(children: list[Span]) -> int:
    """
    Sorts and merges overlapping child [start, end] intervals
    so concurrent child spans are not double-counted when subtracting child duration from a parent span's total duration
    """

    if not children:
        return 0

    # sort duration pair chronologically from earliest start to latest start
    intervals = sorted((child.start, child.end) for child in children)

    # put very first child as active time block, using a list so we can stretch its 'end'
    merged = [list(intervals[0])]

    # compare each next child against the last merged block (merged[-1])
    for start, end in intervals[1:]:
        last_end = merged[-1][1]

        # the new child started before the previous child finished.
        # instead of adding a new block, merge them by stretching merged[-1][1] to max(last_end, end)
        if start <= last_end:
            merged[-1][1] = max(last_end, end)
        # the previous child already finished before new child began, so adding a brand-new time block
        else:
            merged.append([start, end])

    # clean sum, non overlaping blocks
    return sum(end - start for start, end in merged)


def extract_critical_path(spans: list[Span]) -> list[Span]:
    """Walks from the root span down to the leaf that finished latest."""

    if not spans:
        return []

    span_by_id = {s.span_id: s for s in spans}
    children_by_parent: dict[str, list[Span]] = defaultdict(list)
    roots: list[Span] = []

    for span in spans:
        if span.parent_span_id and span.parent_span_id in span_by_id:
            # if child span
            children_by_parent[span.parent_span_id].append(span)
        else:
            # else root span
            roots.append(span)

    # start at the root span that finished latest
    current: Span | None = max(roots, key=lambda r: r.end)
    path: list[Span] = []

    while current is not None:
        path.append(current)
        kids = children_by_parent.get(current.span_id, [])
        if not kids:
            break

        # follow whichever child blocked the parent the longest (latest end timestamp)
        current = max(kids, key=lambda c: c.end)

    return path


def find_bottlenecks(spans: list[Span]) -> dict:
    """
    Ranks spans by exclusive self-time (total-duration minus merged-child-duration)
    """

    if not spans:
        return {"bottlenecks": [], "critical_path": []}

    # Group children under their parent_span_id
    children_by_parent: dict[str, list[Span]] = defaultdict(list)
    for span in spans:
        if span.parent_span_id:
            children_by_parent[span.parent_span_id].append(span)

    critical_spans = extract_critical_path(spans)
    critical_ids = {s.span_id for s in critical_spans}
    trace_start = min(s.start for s in spans)

    results = []

    for span in spans:
        kids = children_by_parent.get(span.span_id, [])
        children_time = _merged_children_duration(kids)
        self_time = max(span.duration - children_time, 0)

        # a curated filter so only domain-relevant attributes appear in the bottleneck JSON
        diagnostic_tags = _filter_diagnostic_tags(span.tags)

        entry = {
            "service": span.service_name,
            "operation": span.operation_name,
            "span_id": span.span_id,
            "parent_span_id": span.parent_span_id,
            "offset_ms": round((span.start - trace_start) / 1000, 2),
            "self_time_ms": round(self_time / 1000, 2),
            "total_time_ms": round(span.duration / 1000, 2),
            "on_critical_path": span.span_id in critical_ids,
            "status": span.status,
        }

        if diagnostic_tags:
            entry["tags"] = diagnostic_tags

        results.append(entry)

    # sort slowest self-time first
    ranked = sorted(results, key=lambda item: item["self_time_ms"], reverse=True)

    return {
        "critical_path": [
            f"{s.service_name}::{s.operation_name} ({round(s.duration / 1000, 2)} ms)"
            for s in critical_spans
        ],
        "bottlenecks": ranked,
    }


DIAGNOSTIC_TAG_KEYS = {
    "http.method",
    "http.route",
    "http.status_code",
    "rpc.grpc.status_code",
    "db.system",
    "db.operation",
    "db.statement",
    "model.name",
    "error",
    "otel.status_description",
}

DIAGNOSTIC_TAG_PREFIXES = (
    "exception.",
    "error.",
)


def _filter_diagnostic_tags(tags: dict) -> dict:
    # Keep only high-signal attributes to avoid bloating the MCP response with SDK boilerplate
    return {
        k: v
        for k, v in tags.items()
        if k in DIAGNOSTIC_TAG_KEYS or k.startswith(DIAGNOSTIC_TAG_PREFIXES)
    }
