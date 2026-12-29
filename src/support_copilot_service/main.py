import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import uuid4

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from .api.routes import router
from .clients.embedding_client import OpenAICompatibleEmbeddingClient
from .clients.llm_client import OpenAICompatibleLLMClient
from .config import AppSettings, get_settings
from .exceptions import (
    InvalidRefundRequestError,
    LLMRateLimitError,
    LLMSchemaValidationError,
    LLMServiceError,
    LLMTimeoutError,
    LLMUpstreamError,
    OrderNotFoundError,
    SupportCopilotError,
    TicketNotFoundError,
)
from .logging_config import setup_logging

logger = logging.getLogger(__name__)


def create_app(settings: AppSettings | None = None) -> FastAPI:
    settings = settings or get_settings()
    setup_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        pool = AsyncConnectionPool(
            conninfo=settings.database_url,
            open=False,
            kwargs={"row_factory": dict_row},
        )
        async with httpx.AsyncClient(
            timeout=settings.llm_timeout_seconds
        ) as http_client:
            app.state.llm_http_client = http_client
            app.state.llm_client = OpenAICompatibleLLMClient(http_client, settings)
            app.state.embedding_client = OpenAICompatibleEmbeddingClient(
                http_client, settings
            )
            try:
                await pool.open()
                app.state.db_pool = pool
                yield
            finally:
                await pool.close()

    app = FastAPI(lifespan=lifespan)
    app.state.settings = settings
    app.include_router(router)

    def llm_error_response(
        request: Request, status_code: int, message: str
    ) -> JSONResponse:
        request_id = request.state.request_id
        return JSONResponse(
            status_code=status_code,
            content={"error": message, "request_id": request_id},
            headers={"X-Request-ID": request_id},
        )

    @app.exception_handler(LLMRateLimitError)
    async def llm_rate_limit_handler(
        request: Request, exc: LLMRateLimitError
    ) -> JSONResponse:
        return llm_error_response(request, 429, "LLM provider rate limit exceeded")

    @app.exception_handler(LLMTimeoutError)
    async def llm_timeout_handler(
        request: Request, exc: LLMTimeoutError
    ) -> JSONResponse:
        return llm_error_response(request, 504, "LLM provider timed out")

    @app.exception_handler(LLMUpstreamError)
    async def llm_upstream_handler(
        request: Request, exc: LLMUpstreamError
    ) -> JSONResponse:
        return llm_error_response(request, 502, "LLM provider error")

    @app.exception_handler(LLMSchemaValidationError)
    async def llm_schema_validation_handler(
        request: Request, exc: LLMSchemaValidationError
    ) -> JSONResponse:
        return llm_error_response(request, 502, "LLM provider returned an invalid response")

    @app.exception_handler(LLMServiceError)
    async def llm_service_handler(
        request: Request, exc: LLMServiceError
    ) -> JSONResponse:
        return llm_error_response(request, 502, "LLM service error")

    @app.exception_handler(TicketNotFoundError)
    @app.exception_handler(OrderNotFoundError)
    async def not_found_handler(
        request: Request, exc: TicketNotFoundError | OrderNotFoundError
    ) -> JSONResponse:
        request_id = request.state.request_id
        return JSONResponse(
            status_code=404,
            content={"error": str(exc), "request_id": request_id},
            headers={"X-Request-ID": request_id},
        )

    @app.exception_handler(InvalidRefundRequestError)
    @app.exception_handler(SupportCopilotError)
    async def bad_request_handler(
        request: Request, exc: SupportCopilotError
    ) -> JSONResponse:
        request_id = request.state.request_id
        return JSONResponse(
            status_code=400,
            content={"error": str(exc), "request_id": request_id},
            headers={"X-Request-ID": request_id},
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(
        request: Request, exc: Exception
    ) -> JSONResponse:
        request_id = request.state.request_id
        logger.exception(
            "unhandled_exception",
            extra={"request_id": request_id},
        )
        return JSONResponse(
            status_code=500,
            content={"error": "Internal server error", "request_id": request_id},
            headers={"X-Request-ID": request_id},
        )

    @app.middleware("http")
    async def log_request(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or str(uuid4())
        request.state.request_id = request_id
        start_time = time.perf_counter()
        status_code = 500

        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
            logger.info(
                "request_completed",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "status": status_code,
                    "duration_ms": duration_ms,
                    "request_id": request_id,
                },
            )

    return app
