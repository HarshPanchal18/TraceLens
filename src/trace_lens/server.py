from mcp.server.mcpserver import MCPServer
from trace_lens.models import Span
from trace_lens.analyzer import find_bottlenecks
from pathlib import Path
import json
import sys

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
    Loads a JSON file containing a list of spans, calculates exclusive self-time
    (accounting for overlapping child spans), and returns ranked bottlenecks.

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


def main() -> None:
    print("[trace-lens] Starting Tracelens MCP Server...", file=sys.stderr)
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
