from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from pydantic import BaseModel, Field
from fastapi.testclient import TestClient

from app.agents.graph import build_trip_graph
from app.agents import nodes
from app.agents.nodes import DestinationRanking, GeneratedItinerary
from app.main import app
from app.schemas.trip import TripPlanResponse
from app.agents.llm import (
    LLMConfigurationError,
    LLMProviderError,
    LLMResponseError,
    generate_structured,
)
from app.config import Settings


class ModelOutput(BaseModel):
    message: str = Field(min_length=1)


class FakeResponses:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.response


class FakeClient:
    def __init__(self, response=None, error=None):
        self.responses = FakeResponses(response=response, error=error)


def openai_settings(**overrides):
    values = {
        "llm_provider": "openai",
        "openai_api_key": "test-key",
        "openai_model": "test-model",
    }
    values.update(overrides)
    return Settings(**values)


def test_generate_structured_returns_validated_pydantic_response():
    client = FakeClient(response=SimpleNamespace(output_parsed={"message": "ready"}))

    result = generate_structured(
        ModelOutput,
        system_prompt="Return one message.",
        payload={"origin": "Bengaluru"},
        config=openai_settings(),
        client=client,
    )

    assert result == ModelOutput(message="ready")
    call = client.responses.calls[0]
    assert call["model"] == "test-model"
    assert call["text_format"] is ModelOutput
    assert '"origin": "Bengaluru"' in call["input"][1]["content"]


def test_generate_structured_rejects_malformed_output():
    client = FakeClient(response=SimpleNamespace(output_parsed={"unexpected": True}))

    with pytest.raises(LLMResponseError, match="did not match the required schema"):
        generate_structured(
            ModelOutput,
            system_prompt="Return one message.",
            payload={},
            config=openai_settings(),
            client=client,
        )


def test_generate_structured_wraps_provider_failure_without_leaking_details():
    client = FakeClient(error=RuntimeError("provider internal detail"))

    with pytest.raises(LLMProviderError, match="provider request failed") as error:
        generate_structured(
            ModelOutput,
            system_prompt="Return one message.",
            payload={},
            config=openai_settings(),
            client=client,
        )
    assert "provider internal detail" not in str(error.value)


@pytest.mark.parametrize(
    "overrides, expected_message",
    [
        ({"openai_api_key": ""}, "OPENAI_API_KEY is required"),
        ({"openai_model": ""}, "OPENAI_MODEL is required"),
    ],
)
def test_generate_structured_requires_live_configuration(overrides, expected_message):
    with pytest.raises(LLMConfigurationError, match=expected_message):
        generate_structured(
            ModelOutput,
            system_prompt="Return one message.",
            payload={},
            config=openai_settings(**overrides),
            client=FakeClient(),
        )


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


def test_openai_graph_uses_validated_rank_and_itinerary_outputs(monkeypatch):
    monkeypatch.setattr(nodes.settings, "llm_provider", "openai")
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
    assert result["data_mode"] == "openai_demo"
    assert result["itinerary"][0]["stops"][0]["name"] == "Sakleshpur"
    assert result["itinerary"][0]["stops"][0]["reason"] == "Explore the supplied scenic candidate."
    assert result["expenses"]["total_inr"] > 0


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

    monkeypatch.setattr(nodes.settings, "llm_provider", "openai")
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
