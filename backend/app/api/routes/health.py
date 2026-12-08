from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Response, status
from sqlalchemy import text

from app.config import settings
from app.core.logging import get_logger
from app.db.session import SessionLocal
from app.services.storage import get_storage

router = APIRouter(tags=["health"])
log = get_logger(__name__)


@router.get("/health")
def health() -> dict[str, str]:
    """Liveness. Deliberately touches nothing — a dependency outage must not make
    the platform kill a process that is running fine."""
    return {"status": "ok", "version": settings.APP_VERSION, "env": settings.APP_ENV}


@router.get("/health/ready")
def ready(response: Response) -> dict[str, Any]:
    """Readiness. Checks database, queue and storage; 503 if any is down."""
    checks: dict[str, str] = {}

    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as exc:
        log.warning("readiness_db_failed", error=str(exc))
        checks["database"] = "unavailable"

    if settings.QUEUE_BACKEND == "inline":
        checks["queue"] = "inline"
    else:
        try:
            import redis

            redis.Redis.from_url(settings.REDIS_URL, socket_connect_timeout=2).ping()
            checks["queue"] = "ok"
        except Exception as exc:
            log.warning("readiness_redis_failed", error=str(exc))
            checks["queue"] = "unavailable"

    try:
        checks["storage"] = "ok" if get_storage().healthy() else "unavailable"
    except Exception as exc:
        log.warning("readiness_storage_failed", error=str(exc))
        checks["storage"] = "unavailable"

    ok = all(v in ("ok", "inline") for v in checks.values())
    if not ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"status": "ready" if ok else "degraded", "version": settings.APP_VERSION, **checks}
