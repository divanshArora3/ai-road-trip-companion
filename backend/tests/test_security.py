from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import Settings
from app.main import app
from app.middleware import RequestGuardMiddleware
from app.schemas.trip import TripPlanRequest


def test_request_schema_trims_and_bounds_text_and_rejects_unknown_fields():
    payload = {
        "origin": "  Bengaluru  ",
        "start_date": (date.today() + timedelta(days=2)).isoformat(),
        "duration_days": 2,
        "travelers": 2,
        "budget_inr": 20000,
        "interests": [" photography "],
        "max_driving_hours_per_day": 5,
        "unexpected": "ignored data must not be accepted",
    }
    with pytest.raises(ValidationError):
        TripPlanRequest.model_validate(payload)
    payload.pop("unexpected")
    request = TripPlanRequest.model_validate(payload)
    assert request.origin == "Bengaluru"
    assert request.interests == ["photography"]


def test_production_settings_require_explicit_public_cors_postgres_and_provider_keys():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, app_env="production", frontend_origin="http://localhost:5173", llm_provider="mock", places_provider="mock", route_provider="none")
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            app_env="production",
            frontend_origin="https://roadwise.example",
            database_url="postgresql+psycopg://user:pass@db.example/roadwise",
            llm_provider="mock",
            places_provider="geoapify",
            route_provider="none",
        )
    configured = Settings(
        _env_file=None,
        app_env="production",
        frontend_origin="https://roadwise.example,https://www.roadwise.example",
        database_url="postgresql+psycopg://user:pass@db.example/roadwise",
        llm_provider="mock",
        places_provider="geoapify",
        geoapify_api_key="test-key",
        route_provider="none",
    )
    assert configured.app_env == "production"


def test_cors_allows_only_configured_frontend_origin():
    cors_app = FastAPI()
    cors_app.add_middleware(CORSMiddleware, allow_origins=["https://portfolio.example"], allow_credentials=False, allow_methods=["GET"], allow_headers=["Accept"])
    client = TestClient(cors_app)
    allowed = client.options("/", headers={"Origin": "https://portfolio.example", "Access-Control-Request-Method": "GET"})
    blocked = client.options("/", headers={"Origin": "https://other.example", "Access-Control-Request-Method": "GET"})
    assert allowed.headers.get("access-control-allow-origin") == "https://portfolio.example"
    assert blocked.headers.get("access-control-allow-origin") is None


def _guarded_app(*, request_limit=10, body_limit=1024):
    guarded = FastAPI()
    config = SimpleNamespace(
        rate_limit_requests=request_limit,
        rate_limit_window_seconds=60,
        max_request_body_bytes=body_limit,
    )
    guarded.add_middleware(RequestGuardMiddleware, settings=config)

    @guarded.post("/api/trips/plan")
    async def plan(request: Request):
        return {"length": len(await request.body())}

    return guarded


def test_request_guard_limits_post_body_size():
    response = TestClient(_guarded_app(body_limit=1024)).post("/api/trips/plan", content=b"x" * 1025)
    assert response.status_code == 413
    assert response.json() == {"detail": "Request body is too large."}


def test_request_guard_rate_limits_planning_requests():
    client = TestClient(_guarded_app(request_limit=1))
    assert client.post("/api/trips/plan", content=b"{}").status_code == 200
    response = client.post("/api/trips/plan", content=b"{}")
    assert response.status_code == 429
    assert response.headers["retry-after"]
    assert response.json() == {"detail": "Request rate limit exceeded. Please retry later."}


def test_health_endpoint_checks_database_readiness():
    response = TestClient(app).get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_validation_errors_do_not_echo_submitted_values():
    marker = "SENSITIVE-INPUT-DO-NOT-ECHO"
    response = TestClient(app).post("/api/trips/plan", json={"origin": marker})
    assert response.status_code == 422
    assert marker not in response.text
    assert "input" not in response.text
