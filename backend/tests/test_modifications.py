from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.agents import nodes
from app.main import app
from app.services.modifications import parse_modification
from app.services.places import PlaceResult
from app.services.trip_store import get_trip_revisions


client = TestClient(app)


def create_trip(**overrides):
    payload = {
        "origin": "Bengaluru",
        "start_date": (date.today() + timedelta(days=30)).isoformat(),
        "duration_days": 3,
        "travelers": 2,
        "budget_inr": 20000,
        "interests": ["scenic drives"],
        "max_driving_hours_per_day": 5,
        "vehicle_mileage_kmpl": 15,
        "fuel_price_inr_per_litre": 105,
    }
    payload.update(overrides)
    response = client.post("/api/trips/plan", json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def modify(current_trip, text):
    return client.post("/api/trips/modify", json={"trip_id": current_trip["trip_id"], "modification": text})


def test_budget_change_updates_snapshot_and_only_recalculates_budget(monkeypatch):
    monkeypatch.setattr(nodes.settings, "route_provider", "none")
    current = create_trip()
    response = modify(current, "Set the budget to ₹15,000.")
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["clarification_required"] is False
    assert result["trip"]["budget_inr"] == 15000
    assert result["trip"]["request_snapshot"]["budget_inr"] == 15000
    assert result["recalculated_steps"] == ["budget_calculation", "verification"]
    assert result["trip"]["hard_requirements"][3] == "Budget ceiling: ₹15000.0"
    reloaded = client.get(f"/api/trips/{current['trip_id']}")
    assert reloaded.status_code == 200
    assert reloaded.json()["budget_inr"] == 15000
    assert reloaded.json()["expenses"] == result["trip"]["expenses"]
    revision_response = client.get(f"/api/trips/{current['trip_id']}/revisions")
    assert revision_response.status_code == 200
    revisions = revision_response.json()
    assert len(revisions) == 1
    assert revisions[0]["previous_plan"]["budget_inr"] == current["budget_inr"]
    assert revisions[0]["changes"] == result["changes"]


def test_budget_overrun_recalculation_reports_activity_revision_and_itinerary_refresh(monkeypatch):
    monkeypatch.setattr(nodes.settings, "route_provider", "none")
    current = create_trip()
    response = modify(current, "Reduce the budget to ₹1,000.")
    result = response.json()
    assert response.status_code == 200
    assert result["trip"]["expenses"]["activities_inr"] == 0
    assert "itinerary_generation" in result["recalculated_steps"]
    assert any("activity allowance" in note for note in result["trip"]["validation"]["revision_history"])


def test_budget_revision_never_changes_an_explicit_activity_allowance(monkeypatch):
    monkeypatch.setattr(nodes.settings, "route_provider", "none")
    current = create_trip(activities_allowance_inr_per_person_per_day=400)
    response = modify(current, "Reduce the budget to ₹1,000.")
    result = response.json()
    assert response.status_code == 200
    assert result["trip"]["expenses"]["activities_inr"] == current["expenses"]["activities_inr"]
    assert not any("activity allowance" in note for note in result["trip"]["validation"]["revision_history"])


def test_driving_limit_change_reruns_route_budget_itinerary_and_verification(monkeypatch):
    monkeypatch.setattr(nodes.settings, "route_provider", "none")
    current = create_trip()
    response = modify(current, "Avoid driving more than three hours on any day.")
    result = response.json()
    assert response.status_code == 200
    assert result["trip"]["request_snapshot"]["max_driving_hours_per_day"] == 3
    assert set(result["recalculated_steps"]) == {"route_planning", "budget_calculation", "itinerary_generation", "verification"}


def test_destination_replacement_uses_a_new_provider_result(monkeypatch):
    monkeypatch.setattr(nodes.settings, "route_provider", "none")
    current = create_trip()

    class AlternativeProvider:
        provider_name = "mock"

        def search(self, queries, *, max_results=10):
            now = "2026-10-28T00:00:00Z"
            return [
                PlaceResult(provider="mock", name="Mysuru", retrieved_at=now, data_status="mock_example", round_trip_km=300),
                PlaceResult(provider="mock", name="Chikkamagaluru", retrieved_at=now, data_status="mock_example", round_trip_km=500),
                PlaceResult(provider="mock", name="Sakleshpur", retrieved_at=now, data_status="mock_example", round_trip_km=440),
                PlaceResult(provider="mock", name="Coorg Hills", latitude=12.4, longitude=75.7, retrieved_at=now, data_status="mock_example", round_trip_km=520),
            ]

    monkeypatch.setattr(nodes, "get_places_provider", lambda *args: AlternativeProvider())
    response = modify(current, "Replace the second destination with another nearby option.")
    result = response.json()
    assert response.status_code == 200, response.text
    assert result["clarification_required"] is False
    assert result["trip"]["destinations"][1]["name"] == "Coorg Hills"
    assert "destination_research" in result["recalculated_steps"]
    assert "route_planning" in result["recalculated_steps"]
    assert client.get(f"/api/trips/{current['trip_id']}").json()["destinations"][1]["name"] == "Coorg Hills"


def test_rain_alternative_updates_day_two_without_claiming_a_venue(monkeypatch):
    monkeypatch.setattr(nodes.settings, "route_provider", "none")
    current = create_trip()
    response = modify(current, "It may rain on day two; suggest an alternative.")
    result = response.json()
    assert response.status_code == 200
    day_two = result["trip"]["itinerary"][1]
    backup = next(stop for stop in day_two["stops"] if stop["name"] == "Weather contingency")
    assert "No specific indoor venue has been verified" in backup["reason"]
    assert result["recalculated_steps"] == ["weather_forecast", "itinerary_generation", "verification"]


def test_conflicting_budget_or_driving_limits_require_clarification():
    budget = parse_modification("Set the budget to ₹9,000 but require a minimum spend of ₹10,000.", duration_days=3, destination_count=3)
    driving = parse_modification("Avoid driving more than three hours, but drive at least five hours each day.", duration_days=3, destination_count=3)
    assert budget.clarification_required is True
    assert driving.clarification_required is True


def test_photography_preference_and_out_of_range_rain_day_are_structured():
    photo = parse_modification("Add more photography spots.", duration_days=3, destination_count=3)
    rain = parse_modification("Suggest a rainy-day alternative on day five.", duration_days=3, destination_count=3)
    assert photo.add_interests == ["photography"]
    assert "destination_research" in photo.recalculation_steps
    assert rain.clarification_required is True


def test_ambiguous_change_prompts_instead_of_mutating_plan():
    current = create_trip()
    response = modify(current, "Make it better.")
    result = response.json()
    assert response.status_code == 200
    assert result["clarification_required"] is True
    assert result["trip"] is None


def test_unknown_trip_id_cannot_be_modified():
    response = client.post("/api/trips/modify", json={"trip_id": "unknown-trip-id", "modification": "Reduce the budget to ₹9,000."})
    assert response.status_code == 404
