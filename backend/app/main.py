from __future__ import annotations

import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_router
from app.config import settings
from app.core.errors import install_error_handlers
from app.core.logging import configure_logging, get_logger, new_request_id

configure_logging(json_output=settings.is_production, level="INFO")
log = get_logger("attest.api")


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    log.info(
        "api_starting",
        env=settings.APP_ENV,
        version=settings.APP_VERSION,
        storage=settings.STORAGE_BACKEND,
        queue=settings.QUEUE_BACKEND,
        llm_provider=settings.LLM_PROVIDER,
    )
    yield
    log.info("api_stopped")


app = FastAPI(
    title="Attest API",
    version=settings.APP_VERSION,
    description=(
        "Converts business documents into structured data that carries its own "
        "evidence: every value has a confidence score, a source snippet and a "
        "bounding box on the page it came from."
    ),
    lifespan=lifespan,
    docs_url="/docs",
    openapi_url="/openapi.json",
)

# Explicit origins. A wildcard would be wrong the first time anyone adds a
# credentialed request, and this is the sort of thing nobody revisits.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
    expose_headers=["X-Request-Id", "Content-Disposition"],
)


@app.middleware("http")
async def request_context(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    rid = request.headers.get("x-request-id") or new_request_id()
    started = time.perf_counter()
    response = await call_next(request)
    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    response.headers["X-Request-Id"] = rid
    if not request.url.path.startswith("/health"):
        log.info(
            "request",
            method=request.method,
            path=request.url.path,
            status=response.status_code,
            duration_ms=elapsed_ms,
        )
    return response


install_error_handlers(app)
app.include_router(api_router)
