import json

from trace_lens.analyzer import find_bottlenecks
from trace_lens.models import Span

spans = [
    Span(
        trace_id       = "t1",
        span_id        = "root",
        parent_span_id = None,
        service_name   = "api-gateway",
        operation_name = "POST /recommend",
        start          = 1_000_000,
        duration       = 1_000_000,
    ),
    Span(
        trace_id       = "t1",
        span_id        = "feat",
        parent_span_id = "root",
        service_name   = "feature-store",
        operation_name = "redis.get",
        start          = 1_050_000,     # 1050ms
        duration       = 200_000,       # 1250ms
    ),
    Span(
        trace_id       = "t1",
        span_id        = "embed",
        parent_span_id = "root",
        service_name   = "embedding-svc",
        operation_name = "onnx.encode",
        start          = 1_100_000,     # 1100ms, overlapping root by 150ms
        duration       = 850_000,       # 1950ms
    ),
    Span(
        trace_id       = "t1",
        span_id        = "qdrant",
        parent_span_id = "embed",
        service_name   = "vector-db",
        operation_name = "qdrant.search",
        start          = 1_800_000,     # 1800ms
        duration       = 120_000,       # 1920ms
    ),
]


print(json.dumps(find_bottlenecks(spans), indent=2))
