import logging

from fastapi import FastAPI
from fastapi import HTTPException
from fastapi.middleware.cors import CORSMiddleware
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.api.v1.endpoints.auth import router as auth_router
from app.api.v1.endpoints.users import router as users_router
from app.api.v1.endpoints.asha import router as asha_router
from app.api.v1.endpoints.patients import router as patient_router
from app.api.v1.endpoints.clinical import router as clinical_router
from app.api.v1.endpoints.admin import router as admin_router
from app.api.v1.endpoints.ai_agent import router as ai_agent_router
from app.api.v1.endpoints.locations import router as locations_router
from app.core.config import settings
from app.database.session import engine

logger = logging.getLogger(__name__)

app = FastAPI(
    title="Community Healthcare Platform API",
    description="Backend API for ASHA Workers, Doctors and Patients",
    version="1.0.0",
    docs_url=None if settings.APP_ENV == "production" else "/docs",
    redoc_url=None if settings.APP_ENV == "production" else "/redoc",
    openapi_url=None if settings.APP_ENV == "production" else "/openapi.json",
)


def _cors_configuration(
    app_environment: str,
    allowed_origins: str,
) -> dict[str, object]:
    origins = [origin.strip() for origin in allowed_origins.split(",") if origin.strip()]
    if "*" in origins:
        raise ValueError("CORS_ALLOWED_ORIGINS must not contain a wildcard origin")
    local_origin_regex = (
        r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$"
        if app_environment in {"development", "test"}
        else None
    )
    return {
        "allow_origins": origins,
        "allow_origin_regex": local_origin_regex,
        "allow_credentials": False,
        "allow_methods": ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        "allow_headers": ["Accept", "Authorization", "Content-Type"],
    }

app.add_middleware(
    CORSMiddleware,
    **_cors_configuration(settings.APP_ENV, settings.CORS_ALLOWED_ORIGINS),
)


@app.get("/")
def home():
    return {
        "message": "Healthcare Backend is Running",
        "status": "success"
    }


@app.get("/health")
def health_check():
    return {
        "status": "healthy"
    }


def _check_database_ready() -> None:
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))


def _check_redis_ready() -> None:
    client = Redis.from_url(
        settings.REDIS_URL,
        socket_connect_timeout=settings.REDIS_SOCKET_TIMEOUT_SECONDS,
        socket_timeout=settings.REDIS_SOCKET_TIMEOUT_SECONDS,
    )
    try:
        client.ping()
    finally:
        client.close()


@app.get("/ready")
def readiness_check():
    checks = {"database": "ready", "redis": "ready"}
    try:
        _check_database_ready()
    except SQLAlchemyError as error:
        logger.warning(
            "Readiness dependency unavailable: database (%s)",
            type(error).__name__,
        )
        checks["database"] = "unavailable"

    try:
        _check_redis_ready()
    except (RedisError, OSError, ValueError) as error:
        logger.warning(
            "Readiness dependency unavailable: redis (%s)",
            type(error).__name__,
        )
        checks["redis"] = "unavailable"

    if any(value != "ready" for value in checks.values()):
        raise HTTPException(
            status_code=503,
            detail={"status": "unavailable", "dependencies": checks},
        )
    return {"status": "ready", "dependencies": checks}


app.include_router(auth_router, prefix="/api/v1")
app.include_router(users_router, prefix="/api/v1")
app.include_router(asha_router, prefix="/api/v1")
app.include_router(patient_router,prefix="/api/v1")
app.include_router(clinical_router, prefix="/api/v1")
app.include_router(admin_router, prefix="/api/v1")
app.include_router(ai_agent_router, prefix="/api/v1")
app.include_router(locations_router, prefix="/api/v1")
