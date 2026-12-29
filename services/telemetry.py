"""Metrics: OpenTelemetry measures inside each service, Prometheus collects them from /metrics."""
import os

# use the stable metric names: http.server.request.duration, in seconds (must be set before the imports below)
os.environ.setdefault("OTEL_SEMCONV_STABILITY_OPT_IN", "http")

from fastapi import FastAPI, Response
from opentelemetry import metrics
from opentelemetry.exporter.prometheus import PrometheusMetricReader
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.resources import Resource
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from psycopg_pool import ConnectionPool


def setup_metrics(app: FastAPI, service: str, pool: ConnectionPool) -> None:
    metrics.set_meter_provider(MeterProvider(
        resource=Resource.create({"service.name": service}),
        metric_readers=[PrometheusMetricReader()],
    ))

    # HTTP metrics without touching the endpoints: count, status and duration of every request
    FastAPIInstrumentor.instrument_app(app, excluded_urls="/health,/metrics")   # requests that come in
    HTTPXClientInstrumentor().instrument()                                      # calls to other services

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
