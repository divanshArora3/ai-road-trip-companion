from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.main import app
from app.db import get_engine
from app.models import BudgetItem, Destination, ItineraryDay, Trip
from sqlalchemy import func, select
from sqlalchemy.orm import Session


client = TestClient(app)


def valid_request(**overrides):
    request = {
        "origin": "Bengaluru",
        "start_date": (date.today() + timedelta(days=30)).isoformat(),
        "duration_days": 3,
        "travelers": 2,
        "budget_inr": 12000,
        "interests": ["scenic drives", "photography", "food"],
        "max_driving_hours_per_day": 5,
        "vehicle_mileage_kmpl": 15,
        "fuel_price_inr_per_litre": 105,
    }
    request.update(overrides)
    return request


def test_plan_trip_returns_demo_plan_with_expected_contract():
    response = client.post("/api/trips/plan", json=valid_request())

    assert response.status_code == 200
    plan = response.json()
    assert plan["data_mode"] == "demo"
    assert plan["origin"] == "Bengaluru"
    assert len(plan["itinerary"]) == 3
    assert plan["expenses"]["total_inr"] > 0
    assert any("Demo mode" in warning for warning in plan["warnings"])
    assert plan["trip_id"]
    saved = client.get(f"/api/trips/{plan['trip_id']}")
    assert saved.status_code == 200
    assert saved.json()["trip_id"] == plan["trip_id"]


def test_successful_plan_is_persisted_as_normalized_trip_entities():
    response = client.post("/api/trips/plan", json=valid_request())
    assert response.status_code == 200, response.text
    trip_id = response.json()["trip_id"]

    with Session(get_engine()) as session:
        assert session.get(Trip, trip_id) is not None
        assert session.scalar(select(func.count()).select_from(Destination).where(Destination.trip_id == trip_id)) == len(response.json()["destinations"])
        assert session.scalar(select(func.count()).select_from(ItineraryDay).where(ItineraryDay.trip_id == trip_id)) == len(response.json()["itinerary"])
        assert session.scalar(select(func.count()).select_from(BudgetItem).where(BudgetItem.trip_id == trip_id)) == len(response.json()["expenses"]["categories"])


def test_streamed_plan_emits_actual_workflow_stages_and_saved_response():
    response = client.post("/api/trips/plan/stream", json=valid_request())
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert 'event: stage\ndata: {"node":"validate_request","state":"started"}' in response.text
    assert 'event: stage\ndata: {"node":"destination_ranking","state":"completed"}' in response.text
    assert "event: complete\ndata:" in response.text
    assert '"trip_id"' in response.text


def test_plan_trip_reports_past_date_as_warning_and_still_returns_plan():
    response = client.post(
        "/api/trips/plan",
        json=valid_request(start_date=(date.today() - timedelta(days=1)).isoformat()),
    )

    assert response.status_code == 200
    assert any("start date is in the past" in warning for warning in response.json()["warnings"])


def test_plan_trip_reports_budget_overrun_without_replanning():
    response = client.post(
        "/api/trips/plan",
        json=valid_request(budget_inr=1),
    )

    assert response.status_code == 200
    plan = response.json()
    assert plan["expenses"]["within_budget"] is False
    assert plan["validation"]["status"] == "unresolved"
    assert plan["validation"]["revision_history"]
    assert any("exceeds the" in warning for warning in plan["warnings"])


def test_plan_trip_reports_daily_driving_limit_exceeded_as_warning():
    response = client.post(
        "/api/trips/plan",
        json=valid_request(max_driving_hours_per_day=1),
    )

    assert response.status_code == 200
    assert any("exceeds the requested daily driving limit" in warning for warning in response.json()["warnings"])


def test_one_day_plan_has_one_day_and_does_not_add_separate_return_stop():
    response = client.post(
        "/api/trips/plan",
        json=valid_request(duration_days=1),
    )

    assert response.status_code == 200
    itinerary = response.json()["itinerary"]
    assert len(itinerary) == 1
    assert all(not stop["name"].startswith("Return to ") for day in itinerary for stop in day["stops"])


def test_plan_trip_rejects_invalid_request():
    response = client.post(
        "/api/trips/plan",
        json=valid_request(duration_days=0),
    )

    assert response.status_code == 422
