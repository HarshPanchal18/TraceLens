from dataclasses import dataclass, field
from typing import Any


@dataclass
class Span:  # the raw telemetry unit
    # global ID shared by evry span belonging to the same end-to-end request, to group span into one trace
    trace_id: str

    # uid for this specific step inside the trace
    span_id: str

    # the span_id of the caller that triggered this step, if it is None, this span is root span
    parent_span_id: str | None

    # the microservice that executed the work
    service_name: str

    # the endpoint (REST, RPC method, or task name)
    operation_name: str

    # epoch timestamp in ms when the operation began, using int to avoid floating-point drift when subtracting durations
    start: int

    # total wall-clock duration in ms from when this operation started until it returned
    duration: int

    # OK or ERROR - output of the span
    status: str = "OK"

    # KV metadata attached to the span for context when inspecting bottleneck
    tags: dict[str, Any] = field(default_factory=dict)

    # computed helper representing the exact ms this span finished
    @property
    def end(self) -> int:
        return self.start + self.duration


@dataclass
class SpanMetrics:  # computed-analysis-wrapper, once a Span is finished with DAG and interval math, this wraps that Span inside SpanMetrics so the raw telemetry stays untouched along side its calculated scores

    # A ref back to the original Span object so we still have access to its properties when formatting the final report
    span: Span

    # exclusive time(duration - children-wall) to rank bottlenecks - how many ms this span spent doing its own CPU/IO work
    self_time: int

    # total merged wall-clock ms covered by this span's direct child spans
    children_wall: int

    # % of the entire end-to-end trace duration this span's self_time consumed
    pct_of_trace: float

    is_on_critical_path: bool = (
        False  # False - if it ran in parallel and finished early without delaying the parent
        # True - if this span lies on the continuous chain of blocking spans from thr root to leaf
    )
