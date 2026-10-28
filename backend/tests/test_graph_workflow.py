from datetime import date, datetime, timedelta, timezone

import pytest

from app.agents import nodes, graph as graph_module
from app.agents.graph import build_trip_graph
from app.config import settings
from app.services.routes import RouteLeg, RouteTrace, RouteWaypoint


class FakeRouteProvider:
    provider_name = "geoapify"

    def __init__(self, mode="feasible"):
        self.mode = mode

    def geocode(self, location, *, stop_type="mandatory"):
        if location == "Mysuru" and self.mode in ("direct_over_limit", "budget_revision"):
            return None
        locations = {
            "Bengaluru": (12.0, 77.0),
            "Mysuru": (12.3, 76.6),
            "Required temple": (12.4, 76.5),
            "Chennai": (13.0, 80.0),
        }
        lat, lon = locations.get(location, (12.5, 76.4))
        return RouteWaypoint(name=location, latitude=lat, longitude=lon, stop_type=stop_type, mandatory=stop_type == "mandatory")

    def route(self, waypoints):
        now = datetime.now(timezone.utc)
        ordered = list(waypoints)
        if self.mode == "revise" and any(point.name == "Mysuru" for point in ordered):
            duration = 6 * 3600
        elif self.mode == "direct_over_limit":
            duration = 6 * 3600
        else:
            duration = 3600
        legs = [RouteLeg(
            sequence=index + 1,
            from_stop=ordered[index].name,
            to_stop=ordered[index + 1].name,
            distance=50000,
            duration=duration,
            source_provider="geoapify",
            source_url="https://apidocs.geoapify.com/docs/routing/",
            retrieved_at=now,
        ) for index in range(len(ordered) - 1)]
        return RouteTrace(
            ordered_waypoints=ordered,
            legs=legs,
            total_distance_meters=sum(leg.distance for leg in legs),
            total_duration_seconds=sum(leg.duration for leg in legs),
            provider="geoapify",
            source_url="https://apidocs.geoapify.com/docs/routing/",
            retrieved_at=now,
        )


@pytest.fixture(autouse=True)
def configure_graph(monkeypatch):
    monkeypatch.setattr(settings, "places_provider", "mock")
    monkeypatch.setattr(settings, "route_provider", "geoapify")
    monkeypatch.setattr(settings, "weather_provider", "none")
    monkeypatch.setattr(settings, "llm_provider", "mock")


def invoke_graph(monkeypatch, provider, **overrides):
    monkeypatch.setattr(nodes, "get_route_provider", lambda *args: provider)
    request = {
        "origin": "Bengaluru",
        "start_date": (date.today() + timedelta(days=10)).isoformat(),
        "duration_days": 1,
        "travelers": 2,
        "budget_inr": 100000,
        "interests": ["scenic drives"],
        "max_driving_hours_per_day": 5,
        "vehicle_mileage_kmpl": 15,
        "fuel_price_inr_per_litre": 100,
    }
    request.update(overrides)
    return build_trip_graph().invoke({"request": request, "issues": []})["response"]


def test_graph_success_path_returns_passed_structured_validation(monkeypatch):
    plan = invoke_graph(monkeypatch, FakeRouteProvider())
    assert plan["validation"]["status"] == "passed"
    assert {item["status"] for item in plan["validation"]["constraints"] if item["category"] == "hard"} == {"passed"}
    assert plan["validation"]["call_counts"]["route_plans"] == 1


def test_graph_revises_route_once_and_preserves_revision_reason(monkeypatch):
    plan = invoke_graph(monkeypatch, FakeRouteProvider("revise"), mandatory_stops=["Required temple"])
    assert plan["validation"]["status"] == "revised"
    assert len(plan["validation"]["revision_history"]) == 1
    assert "Removed optional attraction" in plan["validation"]["revision_history"][0]
    assert plan["validation"]["call_counts"]["route_plans"] == 2
    assert all(stop["name"] != "Mysuru" for stop in plan["route"]["ordered_stops"])
    assert any(stop["name"] == "Required temple" for stop in plan["route"]["ordered_stops"])


def test_graph_terminates_unresolved_when_mandatory_leg_still_exceeds_limit(monkeypatch):
    plan = invoke_graph(
        monkeypatch,
        FakeRouteProvider("direct_over_limit"),
        end_location="Chennai",
        duration_days=1,
    )
    assert plan["validation"]["status"] == "unresolved"
    assert plan["validation"]["call_counts"]["route_plans"] == 2
    assert any(item["code"] == "daily_driving_limit" and item["status"] == "failed" for item in plan["validation"]["constraints"])


def test_graph_revises_estimate_only_activity_cost_once_before_unresolved(monkeypatch):
    plan = invoke_graph(
        monkeypatch,
        FakeRouteProvider("budget_revision"),
        end_location="Chennai",
        duration_days=1,
        budget_inr=1000,
    )
    assert plan["validation"]["status"] == "unresolved"
    assert any("activity allowance to ₹0/person/day" in item for item in plan["validation"]["revision_history"])
    assert plan["expenses"]["activities_inr"] == 0


def test_graph_revises_itinerary_when_verifier_finds_wrong_day_count(monkeypatch):
    original = nodes.build_itinerary
    attempts = {"count": 0}

    def wrong_then_correct(state):
        attempts["count"] += 1
        if attempts["count"] == 1:
            return {"itinerary": []}
        return original(state)

    monkeypatch.setattr(nodes, "build_itinerary", wrong_then_correct)
    monkeypatch.setattr(graph_module, "build_itinerary", wrong_then_correct)
    plan = invoke_graph(monkeypatch, FakeRouteProvider())
    assert plan["validation"]["status"] == "revised"
    assert plan["validation"]["revision_count"] == 1
    assert len(plan["itinerary"]) == 1
    assert "day-count mismatch" in plan["validation"]["revision_history"][0]
