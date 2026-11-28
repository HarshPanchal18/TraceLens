from dataclasses import dataclass, field
from typing import Any

@dataclass
class Span:
    trace_id: str
    span_id: str
    parent_span_id: str | None
    service_name: str
    operation_name: str
    start_us: int       # start timestamp in ms, avoiding floating-point drift when subtracting durations
    duration_us: int    # total wall-clock duration in ms
    status: str = "OK"  # OK or ERROR
    tags: dict[str, Any] = field(default_factory=dict)

    @property
    def end_us(self) -> int:
        return self.start_us + self.duration_us

@dataclass
class SpanMetrics:
    span: Span
    self_time_us: int
    children_wall_us: int
    pct_of_trace: float
    is_on_critical_path: bool = False
