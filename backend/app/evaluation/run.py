from __future__ import annotations

import argparse
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest.mock import patch

from app.agents import nodes
from app.agents.graph import build_trip_graph, build_trip_modification_graph
from app.config import settings
from app.observability import aggregate_metrics, execute_observed_graph
from app.schemas.trip import TripPlanRequest
from app.services.modifications import parse_modification
from app.services.places import MockPlacesProvider, PlaceResult, PlacesTimeoutError
from app.services.routes import RouteLeg, RouteTrace, RouteWaypoint
from app.services.weather import unavailable_weather


def sample_request(**overrides: Any) -> dict[str, Any]:
    request = {
        "origin": "Sample City",
        "start_date": (date.today() + timedelta(days=30)).isoformat(),
        "duration_days": 2,
        "travelers": 2,
        "budget_inr": 50000,
        "interests": ["scenic drives", "photography"],
        "max_driving_hours_per_day": 6,
        "vehicle_mileage_kmpl": 15,
        "fuel_price_inr_per_litre": 105,
    }
    request.update(overrides)
    return request


class SamplePlaces:
    provider_name = "geoapify"

    def __init__(self, missing_data: bool = False):
        self.missing_data = missing_data

    def search(self, queries, *, max_results=10):
        return [PlaceResult(
            provider=self.provider_name,
            name="Sample Attraction",
            latitude=None if self.missing_data else 12.35,
            longitude=None if self.missing_data else 76.62,
            source_url=None if self.missing_data else "https://example.com/source",
            retrieved_at=datetime.now(timezone.utc),
            data_status="provider_result",
        )]


class TimeoutPlaces:
    provider_name = "geoapify"

    def search(self, queries, *, max_results=10):
        raise PlacesTimeoutError("injected provider timeout")


class SampleRoutes:
    provider_name = "geoapify"

    def __init__(self, duration_seconds: float):
        self.duration_seconds = duration_seconds

    def geocode(self, location, *, stop_type="mandatory"):
        coordinates = {
            "origin": (12.0, 76.0),
            "attraction": (13.0, 77.0),
            "mandatory": (12.5, 76.5),
            "end": (14.0, 78.0),
        }
        if stop_type == "end" and location == "Sample City":
            stop_type = "origin"
        lat, lon = coordinates.get(stop_type, coordinates["mandatory"])
        return RouteWaypoint(
            name=location,
            latitude=lat,
            longitude=lon,
            stop_type=stop_type,
            mandatory=stop_type == "mandatory",
        )

    def route(self, waypoints):
        now = datetime.now(timezone.utc)
        edges = max(1, len(waypoints) - 1)
        legs = [RouteLeg(
            sequence=index + 1,
            from_stop=waypoints[index].name,
            to_stop=waypoints[index + 1].name,
            distance=edges and 120000 / edges,
            duration=self.duration_seconds / edges,
            source_provider="geoapify",
            source_url="https://apidocs.geoapify.com/docs/routing/",
            retrieved_at=now,
        ) for index in range(len(waypoints) - 1)]
        return RouteTrace(
            ordered_waypoints=waypoints,
            legs=legs,
            total_distance_meters=sum(leg.distance for leg in legs),
            total_duration_seconds=sum(leg.duration for leg in legs),
            provider=self.provider_name,
            source_url="https://apidocs.geoapify.com/docs/routing/",
            retrieved_at=now,
        )


class UncertainWeather:
    def forecast(self, **kwargs):
        return unavailable_weather("Forecast is unavailable for this date; weather remains uncertain.")


def _metrics(response: dict[str, Any], observation: dict[str, Any]) -> dict[str, Any]:
    return {
        **observation["scores"],
        "planning_latency_ms": observation["duration_ms"],
        "model_usage": observation["usage"],
        "retries": observation["retries"],
        "tool_failures": observation.get("tool_failures", {}),
    }


def _run_plan(
    scenario_id: str,
    request: dict[str, Any],
    *,
    places_provider=None,
    route_provider=None,
    weather_provider=None,
    route_mode: str = "none",
    weather_mode: str = "none",
) -> tuple[dict[str, Any], dict[str, Any]]:
    places_provider = places_provider or MockPlacesProvider()
    with (
        patch.object(settings, "llm_provider", "mock"),
        patch.object(settings, "groq_model", "openai/gpt-oss-20b"),
        patch.object(settings, "places_provider", places_provider.provider_name),
        patch.object(settings, "route_provider", route_mode),
        patch.object(settings, "weather_provider", weather_mode),
        patch.object(nodes, "get_places_provider", lambda *args: places_provider),
        patch.object(nodes, "get_route_provider", lambda *args: route_provider),
        patch.object(nodes, "get_weather_provider", lambda *args, **kwargs: weather_provider),
    ):
        response, observation = execute_observed_graph(
            build_trip_graph(),
            {"request": request, "issues": []},
            run_type=f"evaluation:{scenario_id}",
        )
    return response, observation


def _scenario(scenario_id: str, expected: dict[str, Any], response: dict[str, Any], observation: dict[str, Any], checks: dict[str, bool]) -> dict[str, Any]:
    return {
        "scenario_id": scenario_id,
        "expected": expected,
        "observed": {
            "validation_status": response["validation"]["status"],
            "budget_within_limit": response["expenses"].get("within_budget"),
            "route_status": response["route"].get("status"),
            "route_feasibility": response["route"].get("feasibility_status"),
            "route_reason": response["route"].get("reason"),
            "weather_status": response["weather"].get("status"),
            "constraint_findings": [{"code": item["code"], "status": item["status"]} for item in response["validation"].get("constraints", [])],
            "destination_count": len(response.get("destinations", [])),
            "revision_count": response["validation"].get("revision_count", 0),
        },
        "checks": checks,
        "passed": all(checks.values()),
        "metrics": _metrics(response, observation),
        "observation": observation,
    }


def run_scenarios() -> dict[str, Any]:
    results = []

    response, observation = _run_plan("budget_too_low", sample_request(budget_inr=100))
    results.append(_scenario("budget_too_low", {"budget_overrun": True, "status": "unresolved"}, response, observation, {
        "budget_overrun_reported": response["expenses"].get("within_budget") is False,
        "not_claimed_feasible": response["validation"]["status"] == "unresolved",
        "budget_finding_failed_or_unverified": any(item["code"] == "budget_limit" and item["status"] in ("failed", "unverified") for item in response["validation"]["constraints"]),
    }))

    response, observation = _run_plan(
        "feasible_provider_route",
        sample_request(max_driving_hours_per_day=6),
        places_provider=SamplePlaces(),
        route_provider=SampleRoutes(3 * 3600),
        route_mode="geoapify",
    )
    results.append(_scenario("feasible_provider_route", {"hard_constraints": "pass", "route_source": "provider"}, response, observation, {
        "route_is_feasible": response["route"].get("feasibility_status") == "feasible",
        "all_hard_constraints_pass": all(item["status"] == "passed" for item in response["validation"]["constraints"] if item["category"] == "hard"),
        "provider_route_legs_are_counted": observation["scores"]["route_data_coverage"]["provider_legs"] > 0,
    }))

    route_provider = SampleRoutes(8 * 3600)
    response, observation = _run_plan(
        "impossible_daily_driving_limit",
        sample_request(max_driving_hours_per_day=2, end_location="Other City"),
        route_provider=route_provider,
        route_mode="geoapify",
    )
    results.append(_scenario("impossible_daily_driving_limit", {"route": "infeasible", "retry_bounded": True}, response, observation, {
        "route_is_infeasible": response["route"].get("feasibility_status") == "infeasible",
        "bounded_route_retry": observation["retries"]["route_retries"] <= 1,
        "hard_limit_not_silently_passed": not any(item["code"] == "daily_driving_limit" and item["status"] == "passed" for item in response["validation"]["constraints"]),
    }))

    response, observation = _run_plan("attraction_missing_provider_data", sample_request(), places_provider=SamplePlaces(missing_data=True))
    place = response.get("destinations", [{}])[0]
    results.append(_scenario("attraction_missing_provider_data", {"coordinates": "unavailable, not invented"}, response, observation, {
        "coordinates_remain_unavailable": place.get("latitude") is None and place.get("longitude") is None,
        "no_unreturned_rating": place.get("rating") is None,
        "map_location_not_claimed": response["route"].get("status") == "unavailable",
    }))

    response, observation = _run_plan("external_api_timeout", sample_request(), places_provider=TimeoutPlaces())
    results.append(_scenario("external_api_timeout", {"destination_research": "unavailable"}, response, observation, {
        "provider_failure_is_explicit": response["data_mode"] == "unavailable",
        "empty_results_not_fabricated": len(response.get("destinations", [])) == 0,
        "plan_terminates_safely": response["validation"]["status"] in ("unresolved", "passed", "revised"),
    }))

    response, observation = _run_plan(
        "weather_uncertain_for_selected_date",
        sample_request(),
        places_provider=SamplePlaces(),
        weather_provider=UncertainWeather(),
        weather_mode="open_meteo",
    )
    results.append(_scenario("weather_uncertain_for_selected_date", {"weather": "unavailable and disclosed"}, response, observation, {
        "weather_is_not_invented": response["weather"].get("status") == "unavailable",
        "reason_discloses_uncertainty": "uncertain" in (response["weather"].get("reason") or "").lower(),
        "trip_plan_still_returns": len(response.get("itinerary", [])) == request_days(response),
    }))

    contradictory = parse_modification(
        "Set the budget to ₹9,000 but require a minimum spend of ₹10,000.",
        duration_days=2,
        destination_count=3,
    )
    results.append({
        "scenario_id": "contradictory_constraints",
        "expected": {"clarification_required": True},
        "observed": {"clarification_required": contradictory.clarification_required, "question": contradictory.clarification_question},
        "checks": {"does_not_apply_conflicting_edit": contradictory.clarification_required},
        "passed": contradictory.clarification_required,
        "metrics": {},
    })

    initial, _ = _run_plan(
        "modification_initial_plan",
        sample_request(mandatory_stops=["Required Stop"]),
        places_provider=SamplePlaces(),
        route_provider=SampleRoutes(6 * 3600),
        route_mode="geoapify",
    )
    before_duration = initial["route"].get("total_driving_duration_seconds")
    request_snapshot = dict(initial["request_snapshot"])
    provided_fields = request_snapshot.pop("provided_fields", [])
    base = TripPlanRequest.model_validate(request_snapshot)
    modification = parse_modification("Avoid driving more than two hours on any day.", duration_days=base.duration_days, destination_count=len(initial["destinations"]))
    modified_request = base.model_dump(mode="json")
    modified_request["max_driving_hours_per_day"] = modification.max_driving_hours_per_day
    state = {
        "request": {**modified_request, "_provided_fields": sorted(set(provided_fields) | {"max_driving_hours_per_day"})},
        "hard_requirements": ["Daily driving limit updated by user"],
        "preferences": modified_request["interests"],
        "destinations": initial["destinations"],
        "expenses": initial["expenses"],
        "itinerary": initial["itinerary"],
        "route": initial["route"],
        "weather": initial["weather"],
        "data_mode": initial["data_mode"],
        "issues": [],
        "failure_messages": [],
        "revision_history": [],
        "revision_count": 0,
        "route_revision_count": 0,
        "budget_revision_count": 0,
        "itinerary_revision_count": 0,
        "route_revision_mode": "normal",
        "call_counts": {"provider_operations": 0, "model_calls": 0, "route_plans": 0},
        "recalculation_steps": modification.recalculation_steps,
        "modification_summary": {"changes": modification.changes, "recalculated_steps": modification.recalculation_steps},
    }
    with (
        patch.object(settings, "llm_provider", "mock"),
        patch.object(settings, "groq_model", "openai/gpt-oss-20b"),
        patch.object(settings, "places_provider", "geoapify"),
        patch.object(settings, "route_provider", "geoapify"),
        patch.object(settings, "weather_provider", "none"),
        patch.object(nodes, "get_route_provider", lambda *args: SampleRoutes(6 * 3600)),
    ):
        modified, observation = execute_observed_graph(
            build_trip_modification_graph(), state, run_type="evaluation:modification_invalidates_route"
        )
    results.append(_scenario("modification_invalidates_previous_route", {
        "updated_route_uses_new_driving_limit": True,
        "infeasible_result_is_flagged": True,
    }, modified, observation, {
        "route_was_recomputed": modified["route"].get("total_driving_duration_seconds") != before_duration or observation["usage"]["route_plans"] > 0,
        "new_limit_is_enforced": modified["route"].get("feasibility_status") == "infeasible",
        "unresolved_constraint_is_reported": modified["validation"]["status"] == "unresolved",
        "retry_is_bounded": observation["retries"]["route_retries"] <= 1,
    }))

    plan_records = [item["observation"] for item in results if item.get("observation")]
    return {
        "report_version": 1,
        "baseline_label": "phase10-initial-deterministic-baseline",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "method": "Deterministic provider/model fakes; no network calls; assertion-based checks; no LLM judge.",
        "prompt_version": "roadtrip-prompts-v1",
        "model_version": "mock (model calls disabled for deterministic baseline)",
        "metrics": aggregate_metrics(plan_records),
        "scenario_count": len(results),
        "passed_scenarios": sum(item["passed"] for item in results),
        "failed_scenarios": [item["scenario_id"] for item in results if not item["passed"]],
        "scenarios": results,
    }


def request_days(response: dict[str, Any]) -> int:
    return int(response.get("duration_days", 0))


def main() -> None:
    parser = argparse.ArgumentParser(description="Run deterministic Roadwise agent evaluations.")
    parser.add_argument("--output", default="evaluations/baseline.json", help="Report JSON output path (relative to backend).")
    parser.add_argument("--log-path", default="data/evaluation_runs.jsonl", help="Sanitized run log path (relative to backend).")
    args = parser.parse_args()
    settings.observability_log_path = args.log_path
    report = run_scenarios()
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "report": str(output),
        "passed_scenarios": report["passed_scenarios"],
        "scenario_count": report["scenario_count"],
        "failed_scenarios": report["failed_scenarios"],
        "metrics": report["metrics"],
    }, ensure_ascii=False, indent=2))
    if report["failed_scenarios"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
