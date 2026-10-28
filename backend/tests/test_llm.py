from datetime import date, timedelta
from types import SimpleNamespace

from pydantic import BaseModel, Field
from fastapi.testclient import TestClient

from app.agents.graph import build_trip_graph
from app.agents import nodes
from app.agents.nodes import DestinationRanking, GeneratedItinerary
from app.main import app
from app.schemas.trip import TripPlanResponse
def test_mock_graph_runs_without_api_configuration(monkeypatch):
    monkeypatch.setattr(nodes.settings, "llm_provider", "mock")
    request = {
        "origin": "Bengaluru",
        "start_date": (date.today() + timedelta(days=30)).isoformat(),
        "duration_days": 3,
        "travelers": 2,
        "budget_inr": 20000,
        "interests": ["photography", "food"],
        "max_driving_hours_per_day": 5,
        "vehicle_mileage_kmpl": 15,
        "fuel_price_inr_per_litre": 105,
    }

    result = build_trip_graph().invoke({"request": request, "issues": []})

    assert result["response"]["data_mode"] == "demo"
    assert len(result["response"]["itinerary"]) == 3
    assert result["response"]["expenses"]["total_inr"] > 0


def test_groq_graph_uses_validated_rank_and_itinerary_outputs(monkeypatch):
    monkeypatch.setattr(nodes.settings, "llm_provider", "groq")
    calls = []

    def fake_generate(output_model, **kwargs):
        calls.append((output_model, kwargs["payload"]))
        if output_model is DestinationRanking:
            return DestinationRanking(ranked_destinations=[
                {"name": "Sakleshpur", "reason": "Best fit for scenery.", "match_score": 98},
                {"name": "Mysuru", "reason": "Strong food and culture fit.", "match_score": 80},
                {"name": "Chikkamagaluru", "reason": "Good mountain option.", "match_score": 75},
            ])
        assert output_model is GeneratedItinerary
        return GeneratedItinerary(days=[
            {"day": 1, "title": "Drive to Sakleshpur", "plan": "Explore the supplied scenic candidate."},
            {"day": 2, "title": "Local day", "plan": "Enjoy a flexible nature-focused day."},
            {"day": 3, "title": "Return to Bengaluru", "plan": "Make the return journey."},
        ])

    monkeypatch.setattr(nodes, "generate_structured", fake_generate)
    request = {
        "origin": "Bengaluru",
        "start_date": (date.today() + timedelta(days=30)).isoformat(),
        "duration_days": 3,
        "travelers": 2,
        "budget_inr": 20000,
        "interests": ["scenic drives", "photography"],
        "max_driving_hours_per_day": 6,
        "vehicle_mileage_kmpl": 15,
        "fuel_price_inr_per_litre": 105,
    }

    result = build_trip_graph().invoke({"request": request, "issues": []})["response"]

    assert len(calls) == 2
    assert calls[0][0] is DestinationRanking
    assert calls[1][0] is GeneratedItinerary
    assert result["data_mode"] == "groq_demo"
    assert result["itinerary"][0]["stops"][0]["name"] == "Sakleshpur"
    assert result["itinerary"][0]["stops"][0]["reason"] == "Explore the supplied scenic candidate."
    assert result["expenses"]["total_inr"] > 0
    assert result["validation"]["call_counts"]["model_calls"] == 2


def test_model_failure_falls_back_to_deterministic_plan_with_advisory(monkeypatch):
    monkeypatch.setattr(nodes.settings, "llm_provider", "groq")

    def failed_call(*args, **kwargs):
        raise TimeoutError("simulated model timeout")

    monkeypatch.setattr(nodes, "generate_structured", failed_call)
    response = build_trip_graph().invoke({"request": {
        "origin": "Bengaluru",
        "start_date": (date.today() + timedelta(days=10)).isoformat(),
        "duration_days": 2,
        "travelers": 2,
        "budget_inr": 50000,
        "interests": ["food"],
        "max_driving_hours_per_day": 6,
        "vehicle_mileage_kmpl": 15,
        "fuel_price_inr_per_litre": 100,
    }, "issues": []})["response"]

    assert response["data_mode"] == "demo"
    assert len(response["itinerary"]) == 2
    assert response["validation"]["call_counts"]["model_calls"] <= 3
    assert any("model failed" in warning.lower() for warning in response["warnings"])


def test_plan_api_returns_mock_response_without_model_key(monkeypatch):
    monkeypatch.setattr(nodes.settings, "llm_provider", "mock")
    client = TestClient(app)
    response = client.post("/api/trips/plan", json={
        "origin": "Bengaluru",
        "start_date": (date.today() + timedelta(days=30)).isoformat(),
        "duration_days": 2,
        "travelers": 2,
        "budget_inr": 20000,
        "interests": ["food"],
        "max_driving_hours_per_day": 6,
    })

    assert response.status_code == 200
    assert response.json()["data_mode"] == "demo"


def test_mock_and_llm_modes_return_same_trip_response_schema(monkeypatch):
    request = {
        "origin": "Bengaluru",
        "start_date": (date.today() + timedelta(days=30)).isoformat(),
        "duration_days": 2,
        "travelers": 2,
        "budget_inr": 20000,
        "interests": ["food", "photography"],
        "max_driving_hours_per_day": 6,
    }
    client = TestClient(app)
    monkeypatch.setattr(nodes.settings, "llm_provider", "mock")
    mock_response = client.post("/api/trips/plan", json=request)

    def fake_generate(output_model, **kwargs):
        if output_model is DestinationRanking:
            return DestinationRanking(ranked_destinations=[
                {"name": "Mysuru", "reason": "Strong fit for food and photography.", "match_score": 95},
                {"name": "Sakleshpur", "reason": "Good scenic option.", "match_score": 75},
                {"name": "Chikkamagaluru", "reason": "Good mountain option.", "match_score": 70},
            ])
        return GeneratedItinerary(days=[
            {"day": 1, "title": "Explore Mysuru", "plan": "Visit cultural sights and local food areas."},
            {"day": 2, "title": "Return to Bengaluru", "plan": "Return to the supplied origin."},
        ])

    monkeypatch.setattr(nodes.settings, "llm_provider", "groq")
    monkeypatch.setattr(nodes, "generate_structured", fake_generate)
    llm_response = client.post("/api/trips/plan", json=request)

    assert mock_response.status_code == llm_response.status_code == 200
    mock_data, llm_data = mock_response.json(), llm_response.json()
    TripPlanResponse.model_validate(mock_data)
    TripPlanResponse.model_validate(llm_data)

    def response_shape(value):
        if isinstance(value, dict):
            return {key: response_shape(item) for key, item in sorted(value.items())}
        if isinstance(value, list):
            return [response_shape(value[0])] if value else []
        return type(value).__name__

    assert response_shape(mock_data) == response_shape(llm_data)
