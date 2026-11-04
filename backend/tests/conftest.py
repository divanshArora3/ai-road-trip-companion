import pytest

from app.config import settings
from app.db import Base, get_engine
from app import models  # noqa: F401


@pytest.fixture(autouse=True)
def use_offline_providers(monkeypatch, tmp_path):
    database_url = f"sqlite:///{tmp_path / 'trips.sqlite3'}"
    monkeypatch.setattr(settings, "database_url", database_url)
    monkeypatch.setattr(settings, "observability_log_path", str(tmp_path / "agent_runs.jsonl"))
    monkeypatch.setattr(settings, "rate_limit_requests", 10_000)
    get_engine.cache_clear()
    Base.metadata.create_all(get_engine())
    monkeypatch.setattr(settings, "llm_provider", "mock")
    monkeypatch.setattr(settings, "places_provider", "mock")
    monkeypatch.setattr(settings, "weather_provider", "none")
    monkeypatch.setattr(settings, "route_provider", "none")
