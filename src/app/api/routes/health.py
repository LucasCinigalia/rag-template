"""Health check: usado por load balancers e orquestradores (ECS, Kubernetes, Docker)."""

import asyncio
from http import HTTPStatus
from typing import Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel

from app import __version__
from app.api.dependencies import CacheDep, DatabaseDep, SettingsDep
from app.core.config import Environment
from app.domain.ports import Cache, Database

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    version: str
    environment: Environment


@router.get("/health")
async def health(settings: SettingsDep) -> HealthResponse:
    """Liveness: o processo está de pé e respondendo."""
    return HealthResponse(version=__version__, environment=settings.environment)


CheckStatus = Literal["ok", "unavailable", "disabled"]


class ReadinessResponse(BaseModel):
    # degraded    = atende, mas sem algo opcional (ex.: cache fora: respostas vêm todas do LLM).
    # unavailable = não atende: uma dependência crítica está fora (vai com HTTP 503).
    status: Literal["ok", "degraded", "unavailable"]
    checks: dict[str, CheckStatus]


@router.get(
    "/health/ready",
    responses={HTTPStatus.SERVICE_UNAVAILABLE: {"model": ReadinessResponse}},
)
async def readiness(
    cache: CacheDep, database: DatabaseDep, response: Response
) -> ReadinessResponse:
    """Readiness: a instância está pronta para receber tráfego?

    O banco é CRÍTICO: sem ele não há busca, então 503 e o load balancer para de mandar tráfego.
    O cache é OPCIONAL (fail open): sem ele a aplicação só fica mais lenta e cara, então 200
    "degraded" — um 503 tiraria todas as réplicas do ar por uma dependência dispensável.
    """
    # Em paralelo: o tempo da resposta é o da verificação mais lenta, não a soma.
    database_status, cache_status = await asyncio.gather(_check(database), _check(cache))

    status: Literal["ok", "degraded", "unavailable"] = "ok"
    if database_status != "ok":
        status = "unavailable"
        response.status_code = HTTPStatus.SERVICE_UNAVAILABLE
    elif cache_status == "unavailable":
        status = "degraded"
    return ReadinessResponse(
        status=status, checks={"database": database_status, "cache": cache_status}
    )


async def _check(dependency: Cache | Database | None) -> CheckStatus:
    if dependency is None:
        return "disabled"
    return "ok" if await dependency.ping() else "unavailable"
