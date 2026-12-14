"""FastAPI application: "DealTrace API" (spec sections 3, 13)."""

from __future__ import annotations

import re
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core import health
from app.core.cache import close_redis
from app.core.config import APP_VERSION, get_settings
from app.core.db import dispose_engines
from app.core.errors import install_error_handlers
from app.core.middleware import BodySizeLimitMiddleware, SecurityHeadersMiddleware
from app.core.otel import configure_logging, configure_tracing

REQUEST_ID_HEADER = "x-request-id"
_SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

log = structlog.get_logger(__name__)


class RequestIdMiddleware:
    """Reuses a safe incoming X-Request-ID or creates one, binds it to logs and echoes it back."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        incoming = dict(scope.get("headers") or []).get(REQUEST_ID_HEADER.encode(), b"").decode("latin-1")
        request_id = incoming if _SAFE_REQUEST_ID.match(incoming) else str(uuid.uuid4())
        scope.setdefault("state", {})["request_id"] = request_id

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.append((REQUEST_ID_HEADER.encode(), request_id.encode()))
                message["headers"] = headers
            await send(message)

        structlog.contextvars.bind_contextvars(request_id=request_id)
        try:
            await self.app(scope, receive, send_with_id)
        finally:
            structlog.contextvars.unbind_contextvars("request_id")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    log.info("api_started", version=APP_VERSION)
    yield
    await dispose_engines()
    await close_redis()


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging()
    configure_tracing(settings.otel_service_name, settings.otel_exporter_otlp_endpoint)

    app = FastAPI(title="DealTrace API", version=APP_VERSION, lifespan=lifespan)
    install_error_handlers(app)

    from app.agentguard.router import router as agentguard_router
    from app.analysis.router import router as analysis_router
    from app.assistant.router import router as assistant_router
    from app.audit.router import router as audit_router
    from app.auth.router import router as auth_router
    from app.conversation.router import router as conversation_router
    from app.customer.router import router as customer_router
    from app.dms_sim.router import router as synthetic_router
    from app.events.router import router as events_router
    from app.evidence.router import router as evidence_router
    from app.ml.api import router as ml_router
    from app.ops.router import router as ops_router
    from app.presign.router import router as presign_router
    from app.regwatch.inbox import router as inbox_router
    from app.regwatch.router import router as regwatch_router
    from app.review.router import router as review_router
    from app.review.stream import router as stream_router
    from app.rules.api import router as rules_router
    from app.rules.versions_api import router as versions_router
    from app.tenancy.router import router as tenancy_router
    from app.timemachine.router import router as timemachine_router
    from app.ui.extras import router as ui_extras_router
    from app.ui.router import router as ui_router
    from app.ui.sandbox import router as ui_sandbox_router

    api = APIRouter(prefix="/api/v1")
    api.include_router(health.router)
    api.include_router(auth_router)
    api.include_router(tenancy_router)
    api.include_router(events_router)
    api.include_router(analysis_router)
    api.include_router(review_router)
    api.include_router(rules_router)
    api.include_router(versions_router)
    api.include_router(stream_router)
    api.include_router(audit_router)
    api.include_router(ml_router)
    api.include_router(ops_router)
    api.include_router(ui_router)
    api.include_router(ui_extras_router)
    api.include_router(ui_sandbox_router)
    api.include_router(assistant_router)
    api.include_router(synthetic_router)
    api.include_router(regwatch_router)
    api.include_router(inbox_router)
    api.include_router(presign_router)
    api.include_router(agentguard_router)
    api.include_router(evidence_router)
    api.include_router(customer_router)
    api.include_router(timemachine_router)
    api.include_router(conversation_router)
    app.include_router(api)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=["X-Request-ID"],
    )
    app.add_middleware(RequestIdMiddleware)
    app.add_middleware(BodySizeLimitMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)

    if settings.otel_exporter_otlp_endpoint:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        FastAPIInstrumentor.instrument_app(app)
    return app


app = create_app()
