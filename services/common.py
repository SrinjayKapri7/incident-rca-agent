"""Shared by the 3 services: JSON logs, request id, database pool, metrics and traces."""
import json
import logging
import os
import re
import sys
import time
import uuid
from contextvars import ContextVar

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from services.telemetry import LokiHandler, current_trace_id, setup_telemetry

request_id: ContextVar[str] = ContextVar("request_id", default="-")
SAFE_ID = re.compile(r"[A-Za-z0-9-]{1,64}")
log = logging.getLogger("shop")


class JsonFormatter(logging.Formatter):
    """One JSON object per line, so the logs can be searched by field."""

    def __init__(self, service: str):
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        line = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)) + f".{int(record.msecs):03d}Z",
            "level": record.levelname,
            "service": self.service,
            "request_id": request_id.get(),
            "trace_id": current_trace_id(),
            "msg": record.getMessage(),
            **getattr(record, "data", {}),
        }
        if record.exc_info:
            line["error"] = self.formatException(record.exc_info)
        return json.dumps(line, default=str)


def make_pool() -> ConnectionPool:
    return ConnectionPool(
        os.environ["DATABASE_URL"],
        min_size=1,
        max_size=int(os.getenv("DB_POOL_MAX", "5")),
        timeout=1,                       # wait at most 1 s for a free connection
        kwargs={
            "row_factory": dict_row,
            "connect_timeout": 3,
            # Postgres cancels a query after 1.5 s. Together 2.5 s, less than the caller's 3 s limit,
            # so a query cannot succeed after the caller has already given up.
            "options": "-c statement_timeout=1500",
        },
        open=False,
    )


def make_app(service: str, lifespan, pool: ConnectionPool) -> FastAPI:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(service))
    log.handlers = [handler]
    log.setLevel(logging.INFO)
    log.propagate = False

    if os.getenv("OTEL_EXPORTER_OTLP_LOGS_ENDPOINT"):
        loki = LokiHandler(service)
        loki.setFormatter(JsonFormatter(service))
        log.addHandler(loki)
        logging.getLogger("uvicorn.error").addHandler(loki)     # start, stop and startup errors

    app = FastAPI(title=service, lifespan=lifespan)

    @app.middleware("http")
    async def log_request(request: Request, call_next):
        # keep the caller's id only if it looks like an id: a header is untrusted text
        incoming = request.headers.get("x-request-id", "")
        rid = incoming if SAFE_ID.fullmatch(incoming) else uuid.uuid4().hex
        request_id.set(rid)
        start = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            log.exception("unhandled error")
            response = JSONResponse({"detail": "internal error"}, status_code=500)
        response.headers["x-request-id"] = rid
        if request.url.path not in ("/health", "/metrics"):
            level = logging.ERROR if response.status_code >= 500 else logging.INFO
            log.log(level, "request", extra={"data": {
                "method": request.method,
                "path": request.url.path,
                "status": response.status_code,
                "ms": round((time.perf_counter() - start) * 1000, 1),
            }})
        return response

    @app.get("/health")
    def health():
        return {"service": service, "status": "ok"}

    setup_telemetry(app, service, pool)
    return app
