"""Liveness and database readiness health endpoints."""

from fastapi import APIRouter, Depends, Response, status

from app.core.config import Settings, get_settings
from app.db.session import check_db_ready
from app.schemas.api import HealthResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
async def health(settings: Settings = Depends(get_settings)) -> HealthResponse:
    """Basic application health summary."""
    return HealthResponse(
        status="ok",
        service=settings.app_name,
        version=settings.app_version,
    )


@router.get("/health/live", response_model=HealthResponse)
async def liveness(settings: Settings = Depends(get_settings)) -> HealthResponse:
    """Kubernetes/container liveness probe."""
    return HealthResponse(
        status="alive",
        service=settings.app_name,
        version=settings.app_version,
    )


@router.get("/health/ready", response_model=HealthResponse)
async def readiness(
    response: Response,
    settings: Settings = Depends(get_settings),
) -> HealthResponse:
    """Database readiness probe returning 503 if PostgreSQL is unreachable."""
    ready, err = await check_db_ready()
    if not ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return HealthResponse(
            status="not_ready",
            service=settings.app_name,
            version=settings.app_version,
            database=f"unavailable ({err})" if err else "unavailable",
        )
    return HealthResponse(
        status="ready",
        service=settings.app_name,
        version=settings.app_version,
        database="ok",
    )
