import json
import sys
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from trace_lens.analyzer import find_bottlenecks
from trace_lens.models import Span

try:
    from .analyzer import find_bottlenecks
    from .backend import fetch_trace, search_traces
    from .models import Span
except ImportError:
    from trace_lens.analyzer import find_bottlenecks
    from trace_lens.backend import fetch_trace, search_traces
    from trace_lens.models import Span

mcp = MCPServer("TraceLens")


def _spans_from_dict(raw_spans: list[dict]) -> list[Span]:
    """Converts a list of flat span dictionaries into Span dataclass objects."""
    return [
        Span(
            trace_id=item.get("trace_id", "unknown-trace"),
            span_id=item["span_id"],
            parent_span_id=item.get("parent_span_id"),
            service_name=item["service_name"],
            operation_name=item["operation_name"],
            start=int(item["start"]),
            duration=int(item["duration"]),
            status=item.get("status", "OK"),
            tags=item.get("tags", {}),
        )
        for item in raw_spans
    ]


@mcp.tool()
def analyze_trace_files(file_path: str) -> str:
    """
    Runs the same find_bottlenecks engine against a local JSON array of flat span objects.

    Args:
        file_path: Path to a JSON file containing a list of span objects.
    """

    path = Path(file_path).expanduser()
    if not path.is_file():
        return f"Error: Trace file not found at '{path}'"

    try:
        payload = json.loads(path.read_text("utf-8"))  # load the json
        spans = _spans_from_dict(payload)  # get all the spans
        ranked = find_bottlenecks(spans)  # sort accorgding to bottleneck
        return json.dumps(ranked, indent=2)
    except Exception as ex:
        print(f"[trace-lens] Error analyzing trace file: {ex}", file=sys.stderr)
        return f"Error analyzing trace file: {ex}"


@mcp.tool()
async def analyze_trace(trace_id: str) -> str:
    """
    Fetches a live trace by ID from the configured tracing backend (Jaeger or Tempo),
    computes the critical path and exclusive self-time per span,
    and returns ranked bottlenecks.
    """

    try:
        spans = await fetch_trace(trace_id)
        return json.dumps(find_bottlenecks(spans))
    except Exception as ex:
        print(f"[trace-lens] Error analyzing trace '{trace_id}': {ex}", file=sys.stderr)
        return f"Error analyzing trace '{trace_id}': {ex}"


@mcp.tool()
async def search_slow_traces(
    service: str,
    min_duration_ms: int = 500,
    lookback_minutes: int = 60,
    limit: int = 10,
) -> str:
    """
    Searches Trace backend for recent slow traces involving a target service so you can
    pick a trace_id to inspect with analyze_trace.

    Args:
        service: Service name in Trace backend (e.g., 'api-gateway', 'embedding-svc').
        min_duration_ms: Minimum trace duration threshold in milliseconds.
        limit: Maximum number of traces to return.
    """

    try:
        traces = await search_traces(
            service=service,
            min_duration_ms=min_duration_ms,
            lookback_minutes=lookback_minutes,
            limit=limit,
        )
        return json.dumps(traces, indent=2)
    except Exception as ex:
        print(
            f"[trace-lens] Error searching traces for '{service}': {ex}",
            file=sys.stderr,
        )
        return f"Error searching traces for '{service}': {ex}"


def main() -> None:
    print("[trace-lens] Starting Tracelens MCP Server...", file=sys.stderr)
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
