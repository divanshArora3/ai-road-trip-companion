from datetime import date, timedelta

import httpx
import pytest

from app.agents import nodes
from app.agents.graph import build_trip_graph
from app.main import app
from app.services.places import (
    GeoapifyPlacesProvider,
    GooglePlacesProvider,
    MockPlacesProvider,
    OpenStreetMapProvider,
    PlacesRateLimitError,
    PlacesTimeoutError,
)
from app.services.weather import OpenMeteoProvider, WeatherRateLimitError, WeatherTimeoutError
from fastapi.testclient import TestClient


def test_mock_places_provider_is_repeatable_and_offline():
    provider = MockPlacesProvider()

    first = provider.search(["attractions near Bengaluru"])
    second = provider.search(["attractions near Bengaluru"])

    assert [place.name for place in first] == [place.name for place in second]
    assert all(place.data_status == "mock_example" for place in first)
    assert all(place.provider == "mock" for place in first)


def test_google_places_adapter_validates_fields_and_source_link():
    def respond(request):
        assert request.headers["X-Goog-Api-Key"] == "test-key"
        assert "places.location" in request.headers["X-Goog-FieldMask"]
        return httpx.Response(200, json={
            "places": [{
                "id": "place-1",
                "displayName": {"text": "Waterfall Viewpoint"},
                "location": {"latitude": 12.3, "longitude": 76.4},
                "formattedAddress": "Example address",
                "primaryTypeDisplayName": {"text": "Tourist attraction"},
                "types": ["tourist_attraction"],
                "rating": 4.6,
                "userRatingCount": 120,
                "googleMapsUri": "https://maps.google.com/?cid=place-1",
                "attributions": [{"provider": "Sample Data", "providerUri": "https://example.com/source"}],
            }]
        })

    client = httpx.Client(transport=httpx.MockTransport(respond))
    places = GooglePlacesProvider("test-key", client=client).search(["waterfalls near Bengaluru"])

    assert len(places) == 1
    assert places[0].name == "Waterfall Viewpoint"
    assert (places[0].latitude, places[0].longitude) == (12.3, 76.4)
    assert places[0].rating == 4.6
    assert str(places[0].source_url) == "https://maps.google.com/?cid=place-1"
    assert places[0].attributions[0].provider == "Sample Data"
    assert places[0].retrieved_at is not None
    assert places[0].data_status == "provider_result"


def test_google_places_adapter_handles_empty_results():
    client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, json={"places": []})))
    assert GooglePlacesProvider("test-key", client=client).search(["no match"]) == []


def test_google_places_adapter_maps_rate_limit_and_timeout():
    limited = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(429)))
    with pytest.raises(PlacesRateLimitError):
        GooglePlacesProvider("test-key", client=limited).search(["query"])

    def timeout(request):
        raise httpx.ReadTimeout("timed out", request=request)

    timed_out = httpx.Client(transport=httpx.MockTransport(timeout))
    with pytest.raises(PlacesTimeoutError):
        GooglePlacesProvider("test-key", client=timed_out).search(["query"])


def test_google_places_adapter_maps_provider_error():
    client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(503)))
    from app.services.places import PlacesProviderError

    with pytest.raises(PlacesProviderError, match="HTTP 503"):
        GooglePlacesProvider("test-key", client=client).search(["query"])


def test_openstreetmap_adapter_returns_validated_attributed_places():
    def respond(request):
        if request.method == "GET":
            assert request.headers["User-Agent"].startswith("RoadwiseTripPlanner/")
            return httpx.Response(200, json=[{"lat": "12.3", "lon": "76.4"}])
        assert request.url.host == "overpass-api.de"
        return httpx.Response(200, json={"elements": [{
            "type": "node", "id": 77, "lat": 12.31, "lon": 76.41,
            "tags": {"name": "Hill Viewpoint", "tourism": "viewpoint", "website": "https://example.org"},
        }]})

    client = httpx.Client(transport=httpx.MockTransport(respond))
    places = OpenStreetMapProvider(client=client).search(["tourist attractions near Mysuru"])

    assert len(places) == 1
    assert places[0].provider == "openstreetmap"
    assert places[0].name == "Hill Viewpoint"
    assert (places[0].latitude, places[0].longitude) == (12.31, 76.41)
    assert places[0].rating is None
    assert places[0].types == ["tourism=viewpoint"]
    assert str(places[0].source_url) == "https://www.openstreetmap.org/node/77"
    assert places[0].attributions[0].provider == "© OpenStreetMap contributors"


def test_openstreetmap_adapter_maps_overpass_rate_limit():
    def respond(request):
        if request.method == "GET":
            return httpx.Response(200, json=[{"lat": "12.3", "lon": "76.4"}])
        return httpx.Response(429)

    client = httpx.Client(transport=httpx.MockTransport(respond))
    with pytest.raises(PlacesRateLimitError):
        OpenStreetMapProvider(client=client).search(["tourist attractions near Mysuru"])


def test_geoapify_adapter_geocodes_origin_and_returns_validated_places():
    def respond(request):
        assert request.headers["x-api-key"] == "geo-test-key"
        if request.url.path == "/v1/geocode/search":
            assert request.url.params["text"] == "Mysuru"
            return httpx.Response(200, json={"results": [{"lat": 12.3, "lon": 76.4}]})
        assert request.url.path == "/v2/places"
        assert request.url.params["categories"] == GeoapifyPlacesProvider.categories
        assert request.url.params["filter"] == "circle:76.4,12.3,50000"
        return httpx.Response(200, json={"features": [{
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [76.41, 12.31]},
            "properties": {
                "place_id": "geo-place-1",
                "name": "Hill Viewpoint",
                "lat": 12.31,
                "lon": 76.41,
                "formatted": "Hill Viewpoint, Mysuru",
                "categories": ["tourism.attraction.viewpoint"],
                "website": "https://example.org",
                "datasource": {"raw": {"osm_type": "n", "osm_id": 77}},
            },
        }]})

    client = httpx.Client(transport=httpx.MockTransport(respond))
    places = GeoapifyPlacesProvider("geo-test-key", client=client).search(
        ["tourist attractions near Mysuru"], max_results=10
    )

    assert len(places) == 1
    assert places[0].provider == "geoapify"
    assert places[0].name == "Hill Viewpoint"
    assert (places[0].latitude, places[0].longitude) == (12.31, 76.41)
    assert places[0].types == ["tourism.attraction.viewpoint"]
    assert str(places[0].source_url) == "https://www.openstreetmap.org/node/77"
    assert [item.provider for item in places[0].attributions] == [
        "Powered by Geoapify", "© OpenStreetMap contributors"
    ]
    assert places[0].retrieved_at is not None


def test_geoapify_adapter_requires_key_and_handles_empty_and_rate_limit():
    from app.services.places import PlacesProviderError

    with pytest.raises(PlacesProviderError, match="GEOAPIFY_API_KEY"):
        GeoapifyPlacesProvider("")

    empty = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json={"results": []})
    ))
    assert GeoapifyPlacesProvider("geo-test-key", client=empty).search(
        ["tourist attractions near Nowhere"]
    ) == []

    def limited(request):
        if request.url.path == "/v1/geocode/search":
            return httpx.Response(200, json={"results": [{"lat": 12.3, "lon": 76.4}]})
        return httpx.Response(429)

    client = httpx.Client(transport=httpx.MockTransport(limited))
    with pytest.raises(PlacesRateLimitError):
        GeoapifyPlacesProvider("geo-test-key", client=client).search(
            ["tourist attractions near Mysuru"]
        )


def test_open_meteo_adapter_returns_validated_forecasts():
    trip_date = date.today() + timedelta(days=2)

    def respond(request):
        assert request.url.params["latitude"] == "12.3"
        assert request.url.params["daily"] == "temperature_2m_max,precipitation_probability_max,precipitation_sum,weather_code"
        return httpx.Response(200, json={
            "latitude": 12.3,
            "longitude": 76.4,
            "daily": {
                "time": [trip_date.isoformat()],
                "temperature_2m_max": [29.2],
                "precipitation_probability_max": [20],
                "precipitation_sum": [0.1],
                "weather_code": [2],
            },
        })

    client = httpx.Client(transport=httpx.MockTransport(respond))
    result = OpenMeteoProvider(client=client).forecast(
        latitude=12.3,
        longitude=76.4,
        start_date=trip_date,
        duration_days=1,
    )

    assert result.status == "available"
    assert result.daily[0].temperature_max_c == 29.2
    assert result.daily[0].weather_code == 2
    assert str(result.source_url) == "https://open-meteo.com/"


def test_open_meteo_marks_out_of_horizon_forecast_unavailable_without_request():
    def fail_if_called(request):
        raise AssertionError("weather endpoint must not be called for unsupported dates")

    client = httpx.Client(transport=httpx.MockTransport(fail_if_called))
    result = OpenMeteoProvider(client=client).forecast(
        latitude=12.3,
        longitude=76.4,
        start_date=date.today() + timedelta(days=17),
        duration_days=2,
    )

    assert result.status == "unavailable"
    assert "16-day" in result.reason


def test_open_meteo_adapter_maps_rate_limit_and_timeout():
    trip_date = date.today() + timedelta(days=1)
    limited = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(429)))
    with pytest.raises(WeatherRateLimitError):
        OpenMeteoProvider(client=limited).forecast(
            latitude=12.3, longitude=76.4, start_date=trip_date, duration_days=1
        )

    def timeout(request):
        raise httpx.ReadTimeout("timed out", request=request)

    timed_out = httpx.Client(transport=httpx.MockTransport(timeout))
    with pytest.raises(WeatherTimeoutError):
        OpenMeteoProvider(client=timed_out).forecast(
            latitude=12.3, longitude=76.4, start_date=trip_date, duration_days=1
        )


def test_plan_api_reports_no_places_without_substituting_mock_results(monkeypatch):
    class EmptyProvider:
        provider_name = "google_places"

        def search(self, queries, *, max_results=10):
            return []

    monkeypatch.setattr(nodes, "get_places_provider", lambda *args: EmptyProvider())
    request = {
        "origin": "Bengaluru",
        "start_date": (date.today() + timedelta(days=2)).isoformat(),
        "duration_days": 2,
        "travelers": 2,
        "budget_inr": 20000,
        "interests": ["waterfalls"],
        "max_driving_hours_per_day": 5,
    }

    response = TestClient(app).post("/api/trips/plan", json=request)

    assert response.status_code == 404
    assert "No matching places" in response.json()["detail"]


def test_live_places_flow_returns_provider_data_without_fabricating_routes(monkeypatch):
    class FixedProvider:
        provider_name = "google_places"

        def search(self, queries, *, max_results=10):
            from app.services.places import PlaceResult

            return [PlaceResult(
                provider="google_places",
                provider_id="place-1",
                name="Waterfall Viewpoint",
                latitude=12.3,
                longitude=76.4,
                source_url="https://maps.google.com/?cid=place-1",
                retrieved_at="2026-10-27T00:00:00Z",
                data_status="provider_result",
            )]

    monkeypatch.setattr(nodes, "get_places_provider", lambda *args: FixedProvider())
    monkeypatch.setattr(nodes.settings, "weather_provider", "none")
    monkeypatch.setattr(nodes, "generate_structured", lambda *args, **kwargs: pytest.fail("Google Places data must not be sent to Groq"))
    monkeypatch.setattr(nodes.settings, "llm_provider", "groq")
    request = {
        "origin": "Bengaluru",
        "start_date": (date.today() + timedelta(days=2)).isoformat(),
        "duration_days": 2,
        "travelers": 2,
        "budget_inr": 20000,
        "interests": ["waterfalls"],
        "max_driving_hours_per_day": 5,
        "vehicle_mileage_kmpl": 15,
        "fuel_price_inr_per_litre": 105,
    }

    response = build_trip_graph().invoke({"request": request, "issues": []})["response"]

    assert response["data_mode"] == "google_places"
    assert response["destinations"][0]["name"] == "Waterfall Viewpoint"
    assert response["destinations"][0]["source_url"] == "https://maps.google.com/?cid=place-1"
    assert response["expenses"]["fuel_inr"] is None
    assert response["expenses"]["total_inr"] is None
    assert response["itinerary"][0]["estimated_driving_hours"] is None
    assert response["weather"]["status"] == "unavailable"
