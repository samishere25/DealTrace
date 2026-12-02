"""OpenTelemetry tracing and structlog JSON logging with redaction (spec 13.5, 14.1)."""

from __future__ import annotations

import logging
import re
import sys
from collections.abc import Iterator, Mapping, MutableMapping
from contextlib import contextmanager
from typing import Any

import structlog
from opentelemetry import trace
from opentelemetry.sdk.resources import SERVICE_NAME, Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

REDACTED = "[REDACTED]"
_SENSITIVE_EXACT = {"authorization", "cookie", "set-cookie", "x-api-key", "password", "refresh_token"}
_SENSITIVE_SUFFIX = re.compile(r"(_key|_secret|-key|-secret)$", re.IGNORECASE)
_URL_PASSWORD = re.compile(
    r"(?P<scheme>[a-z][a-z0-9+.-]*://)(?P<user>[^:/@\s]+):(?P<pw>[^@\s]+)@", re.IGNORECASE
)

_tracing_configured = False


def is_sensitive_key(key: str) -> bool:
    k = key.lower()
    return k in _SENSITIVE_EXACT or bool(_SENSITIVE_SUFFIX.search(k))


def redact(value: Any, key: str | None = None) -> Any:
    """Return a copy with secrets replaced. Keys named like secrets are hidden; URL passwords are masked."""
    if key is not None and is_sensitive_key(key):
        return REDACTED
    if isinstance(value, Mapping):
        return {k: redact(v, str(k)) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return type(value)(redact(v) for v in value)
    if isinstance(value, str):
        return _URL_PASSWORD.sub(lambda m: f"{m['scheme']}{m['user']}:{REDACTED}@", value)
    return value


def redaction_processor(_: Any, __: str, event_dict: MutableMapping[str, Any]) -> MutableMapping[str, Any]:
    return {k: redact(v, k) for k, v in event_dict.items()}


def add_trace_ids(_: Any, __: str, event_dict: MutableMapping[str, Any]) -> MutableMapping[str, Any]:
    ctx = trace.get_current_span().get_span_context()
    if ctx.is_valid:
        event_dict["trace_id"] = format(ctx.trace_id, "032x")
        event_dict["span_id"] = format(ctx.span_id, "016x")
    return event_dict


def configure_logging(level: int = logging.INFO) -> None:
    """JSON logs with request_id (bound via contextvars), trace_id, span_id and redaction."""
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            add_trace_ids,
            structlog.processors.format_exc_info,
            redaction_processor,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.PrintLoggerFactory(file=sys.stdout),
        cache_logger_on_first_use=True,
    )


def configure_tracing(service_name: str, otlp_endpoint: str) -> TracerProvider | None:
    """Export spans over OTLP gRPC to Jaeger. Does nothing when no endpoint is set (tests, CLI)."""
    global _tracing_configured
    if _tracing_configured or not otlp_endpoint:
        return None
    from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter

    provider = TracerProvider(resource=Resource.create({SERVICE_NAME: service_name}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=otlp_endpoint, insecure=True)))
    trace.set_tracer_provider(provider)
    _instrument_libraries()
    _tracing_configured = True
    return provider


def _instrument_libraries() -> None:
    from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
    from opentelemetry.instrumentation.redis import RedisInstrumentor

    HTTPXClientInstrumentor().instrument()
    RedisInstrumentor().instrument()


def tracing_enabled() -> bool:
    return _tracing_configured


def instrument_sqlalchemy(engine: Any) -> None:
    """Trace queries on one engine (pass AsyncEngine.sync_engine for async engines)."""
    if not _tracing_configured:
        return
    from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

    SQLAlchemyInstrumentor().instrument(engine=engine)


@contextmanager
def span(name: str, **attributes: Any) -> Iterator[Any]:
    """A custom span (spec 14.1). Attribute values that are None are left out; it is a no-op without a provider."""
    tracer = trace.get_tracer("dealtrace")
    with tracer.start_as_current_span(name) as sp:
        for k, v in attributes.items():
            if v is not None:
                sp.set_attribute(k, v if isinstance(v, str | bool | int | float) else str(v))
        yield sp
