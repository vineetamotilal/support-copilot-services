import asyncio
import json
import logging
from collections.abc import AsyncIterator
from typing import Annotated

import psycopg
from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse, StreamingResponse
from psycopg_pool import AsyncConnectionPool, PoolClosed

from ..db import get_db_pool
from ..repositories.postgres_ticket_repo import PostgresTicketRepository
from ..repositories.ticket_repo import TicketRepository
from ..schemas.tickets import CreateTicketRequest, TicketResponse
from ..schemas.triage import ClassifyResponse, ExtractResponse, TriageRequest
from ..services.ticket_service import TicketService
from ..services.triage_service import TriageService

logger = logging.getLogger(__name__)
router = APIRouter()


def get_ticket_repository(
    pool: Annotated[AsyncConnectionPool, Depends(get_db_pool)],
) -> TicketRepository:
    return PostgresTicketRepository(pool)


def get_ticket_service(
    request: Request,
    ticket_repository: Annotated[TicketRepository, Depends(get_ticket_repository)],
) -> TicketService:
    settings = request.app.state.settings
    return TicketService(
        ticket_repository,
        refund_approval_threshold=settings.refund_approval_threshold,
    )


def get_triage_service(request: Request) -> TriageService:
    return TriageService(
        request.app.state.llm_client,
        model=request.app.state.settings.llm_model,
    )


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/ready")
async def readiness(
    pool: Annotated[AsyncConnectionPool, Depends(get_db_pool)],
) -> JSONResponse:
    try:
        async with pool.connection() as connection:
            await connection.execute("SELECT 1")
    except (psycopg.Error, PoolClosed):
        logger.warning("database_readiness_check_failed", exc_info=True)
        return JSONResponse(
            status_code=503,
            content={"status": "unavailable"},
        )
    return JSONResponse(content={"status": "ok"})


@router.post("/tickets", response_model=TicketResponse, status_code=201)
async def create_ticket(
    request: CreateTicketRequest,
    service: Annotated[TicketService, Depends(get_ticket_service)],
) -> TicketResponse:
    return await service.open_ticket(request)


@router.get("/tickets/{ticket_id}", response_model=TicketResponse)
async def get_ticket(
    ticket_id: str,
    tenant_id: Annotated[str, Header(alias="X-Tenant-ID")],
    service: Annotated[TicketService, Depends(get_ticket_service)],
) -> TicketResponse:
    return await service.get_ticket(ticket_id, tenant_id)


@router.post("/classify", response_model=ClassifyResponse)
async def classify(
    request: TriageRequest,
    service: Annotated[TriageService, Depends(get_triage_service)],
) -> ClassifyResponse:
    return await service.classify(request)


@router.post("/extract", response_model=ExtractResponse)
async def extract(
    request: TriageRequest,
    service: Annotated[TriageService, Depends(get_triage_service)],
) -> ExtractResponse:
    return await service.extract(request)


async def _demo_events() -> AsyncIterator[str]:
    for chunk in ("Hello", "from", "the", "demo"):
        yield f"data: {json.dumps({'chunk': chunk})}\n\n"
        await asyncio.sleep(0.15)
    yield "data: [DONE]\n\n"


@router.get("/stream/demo")
async def stream_demo() -> StreamingResponse:
    return StreamingResponse(_demo_events(), media_type="text/event-stream")
