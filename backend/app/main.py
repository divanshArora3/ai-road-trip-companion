from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.health import router as health_router
from app.api.trips import router as trips_router
from app.api.maps import router as maps_router
from app.config import settings

app = FastAPI(
    title="AI Road Trip Companion API",
    version="0.1.0",
    description="Agentic road-trip planning MVP. Demo data is illustrative, not live travel data.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health_router, prefix="/api")
app.include_router(trips_router, prefix="/api")
app.include_router(maps_router, prefix="/api")


@app.get("/")
def root():
    return {"name": "AI Road Trip Companion API", "docs": "/docs"}
