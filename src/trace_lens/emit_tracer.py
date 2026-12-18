import logging
import time
from concurrent.futures import ThreadPoolExecutor
from opentelemetry import context, trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor

OLTP_ENDPOINT = "http://172.18.106.160:14318/v1/traces"
# OLTP_ENDPOINT = "http://172.18.106.160:3200/v1/traces"
providers: list[TracerProvider] = []
logging.basicConfig(level=logging.WARNING)


# build a separate Trace Provider per service (in a real cluster, each microservice runs in its own container with its own tracer setup)
def make_tracer(service_name: str) -> trace.Tracer:
    # stamp every span with its service name
    # without separate 'Resource' object, Jaeger would combine all spans under one service
    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))

    # Registers a new SpanProcessor for this TracerProvider.
    # The span processors are invoked in the same order they are registered
    # SimpleSpanProcessor - Passes ended span imedieately to the given 'span_exporter' endpoint | use 'BatchSpanProcessor' to buffer spans asynchronously (in prod)
    provider.add_span_processor(SimpleSpanProcessor(OTLPSpanExporter(endpoint=OLTP_ENDPOINT)))

    providers.append(provider)
    return provider.get_tracer(service_name)

gateway_tracer = make_tracer("api-gateway")
feature_tracer = make_tracer("feature-store")
embed_tracer = make_tracer("embedding-svc")
qdrant_tracer = make_tracer("vector-db")


def call_feature_store(parent_ctx: context.Context) -> None:
    with feature_tracer.start_as_current_span("redis.get", context=parent_ctx) as span:
        span.set_attribute("db.system","redis")
        time.sleep(0.20)    # 200ms


def call_embedding_pipeline(parent_ctx: context.Context) -> None:
    time.sleep(0.05)    # stagger start by 50ms
    with embed_tracer.start_as_current_span("onnx.encode", context=parent_ctx) as embed_span:
        embed_span.set_attribute("model.name", "bge-small-en")
        time.sleep(0.73)    # 730ms of self-work

        child_ctx = trace.set_span_in_context(embed_span)
        with qdrant_tracer.start_as_current_span("qdrant.search",context=child_ctx) as db_span:
            db_span.set_attribute("db.system","qdrant")
            time.sleep(0.12)    # 120ms


def run_request() -> str:
    with gateway_tracer.start_as_current_span("POST /recommend") as root_span:
        root_span.set_attribute("http.method", "POST")
        root_span.set_attribute("status.code", 200)
        time.sleep(0.50)    # 50ms gateway pre-processing

        ctx = trace.set_span_in_context(root_span)
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(call_feature_store, ctx)
            f2 = pool.submit(call_embedding_pipeline, ctx)
            f1.result()
            f2.result()

        time.sleep(
            0.05
        )  # 50ms response serialization which made total to 1000ms after embedding-svc + vector-db finishing at 950ms

        # Jaeger UI & REST API expects a 32-char lowercase Hexa string
        # you can paste this hexa converted ID into http://localhost:16686/trace/<id>
        return format(root_span.get_span_context().trace_id, "032x")

if __name__=="__main__":
    trace_id = run_request()
    for p in providers:
        p.shutdown()    # flush pending n/w requests and close its HTTP session cleanly before Python terminates

    print(f"Sent trace_id: {trace_id}")
    print(f"UI URL:  http://172.18.106.160:16686/trace/{trace_id}")
    print(f"API URL: http://172.18.106.160:16686/api/traces/{trace_id}")
