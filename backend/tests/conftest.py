import pytest

from app.config import settings


@pytest.fixture(autouse=True)
def use_offline_providers(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "mock")
    monkeypatch.setattr(settings, "places_provider", "mock")
    monkeypatch.setattr(settings, "weather_provider", "none")
    monkeypatch.setattr(settings, "route_provider", "none")
