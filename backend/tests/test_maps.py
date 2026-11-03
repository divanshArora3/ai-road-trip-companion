import httpx
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.api import maps


client = TestClient(app)


def test_map_config_does_not_expose_key_and_reports_disabled_when_missing(monkeypatch):
    monkeypatch.setattr(settings, "geoapify_api_key", "")
    response = client.get("/api/maps/config")
    assert response.status_code == 200
    assert response.json()["configured"] is False
    assert "apiKey" not in response.text
    assert response.json()["tiles_url_template"] is None


def test_map_tile_proxy_keeps_geoapify_key_on_backend(monkeypatch):
    monkeypatch.setattr(settings, "geoapify_api_key", "server-only-secret")
    observed = {}

    def fake_get(url, *, params, timeout):
        observed.update(url=url, params=params, timeout=timeout)
        return httpx.Response(200, content=b"png-bytes", headers={"content-type": "image/png"})

    monkeypatch.setattr(maps.httpx, "get", fake_get)
    response = client.get("/api/maps/tiles/2/1/1.png")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.content == b"png-bytes"
    assert observed["params"] == {"apiKey": "server-only-secret"}
    assert "server-only-secret" not in response.text


def test_map_tile_proxy_validates_xyz_tile_bounds():
    response = client.get("/api/maps/tiles/2/4/1.png")
    assert response.status_code == 404
