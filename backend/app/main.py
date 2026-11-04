from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi import Request
from fastapi.exceptions import RequestValidationError
import logging

from app.api.health import router as health_router
from app.api.trips import router as trips_router
from app.api.maps import router as maps_router
from app.config import settings
from app.middleware import RequestGuardMiddleware


logger = logging.getLogger("roadwise.api")

app = FastAPI(
    title="AI Road Trip Companion API",
    version="0.1.0",
    description="Agentic road-trip planning MVP. Demo data is illustrative, not live travel data.",
    docs_url=None if settings.app_env == "production" else "/docs",
    redoc_url=None if settings.app_env == "production" else "/redoc",
    openapi_url=None if settings.app_env == "production" else "/openapi.json",
)

# CORS wraps the guard so browser clients receive CORS headers on 413/429 replies.
app.add_middleware(
    RequestGuardMiddleware,
    settings=settings,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in settings.frontend_origin.split(",") if origin.strip()],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Accept"],
)

app.include_router(health_router, prefix="/api")
app.include_router(trips_router, prefix="/api")
app.include_router(maps_router, prefix="/api")


@app.get("/")
def root():
    return {"name": "AI Road Trip Companion API", "docs": "/docs" if settings.app_env != "production" else None}


@app.exception_handler(Exception)
async def safe_unhandled_error(request: Request, exc: Exception):
    logger.error("Unhandled API error on %s (%s)", request.url.path, type(exc).__name__)
    return JSONResponse(status_code=500, content={"detail": "An internal error occurred."})


@app.exception_handler(RequestValidationError)
async def safe_validation_error(_request: Request, exc: RequestValidationError):
    # Omit Pydantic's `input` and `ctx` values so submitted content is not echoed.
    errors = [{key: value for key, value in error.items() if key in ("loc", "msg", "type")} for error in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})
