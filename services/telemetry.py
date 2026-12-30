"""OpenTelemetry inside each service: metrics (Prometheus collects them) and traces (sent to Tempo)."""
import os

# use the stable names, e.g. http.server.request.duration in seconds (must be set before the imports below)
os.environ.setdefault("OTEL_SEMCONV_STABILITY_OPT_IN", "http,database")

from fastapi import FastAPI, Response
from opentelemetry import metrics, trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.exporter.prometheus import PrometheusMetricReader
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.instrumentation.psycopg import PsycopgInstrumentor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from psycopg_pool import ConnectionPool


def current_trace_id() -> str:
    """The id of the trace we are in, for the logs: it connects a log line with its trace in Tempo."""
    context = trace.get_current_span().get_span_context()
    return trace.format_trace_id(context.trace_id) if context.is_valid else "-"


def setup_telemetry(app: FastAPI, service: str, pool: ConnectionPool) -> None:
    resource = Resource.create({"service.name": service})
    metrics.set_meter_provider(MeterProvider(resource=resource, metric_readers=[PrometheusMetricReader()]))

    # traces are sent from a background thread, so a slow or dead Tempo cannot slow down an order
    tracing = TracerProvider(resource=resource)
    if os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
        tracing.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(tracing)

    # metrics + one span for each step, without touching the endpoints
    FastAPIInstrumentor.instrument_app(          # requests that come in
        app, excluded_urls="/health,/metrics", exclude_spans=["send", "receive"]
    )
    HTTPXClientInstrumentor().instrument()       # calls to other services, passes the trace id on
    PsycopgInstrumentor().instrument()           # SQL queries (the text with %s, never the values)

    # our own metrics: the functions run each time Prometheus asks
    def in_use(_options):
        stats = pool.get_stats()
        yield metrics.Observation(stats["pool_size"] - stats["pool_available"])

    def waiting(_options):
        yield metrics.Observation(pool.get_stats().get("requests_waiting", 0))

    meter = metrics.get_meter("shop")
    meter.create_observable_gauge("db_pool_in_use", [in_use], description="Database connections not free now")
    meter.create_observable_gauge("db_pool_waiting", [waiting], description="Requests waiting for a connection")

    @app.get("/metrics", include_in_schema=False)
    def read_metrics():
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
