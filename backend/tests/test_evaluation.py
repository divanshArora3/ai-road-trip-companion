import json
from datetime import date, timedelta
from pathlib import Path

from app.agents import nodes
from app.agents.graph import build_trip_graph
from app.agents.nodes import DestinationRanking, GeneratedItinerary
from app.config import settings
from app.evaluation.run import run_scenarios
from app.observability import execute_observed_graph


def test_deterministic_evaluation_scenarios_pass_and_cover_retry_failures():
    report = run_scenarios()

    assert report["failed_scenarios"] == []
    assert report["passed_scenarios"] == report["scenario_count"]
    scenarios = {scenario["scenario_id"]: scenario for scenario in report["scenarios"]}
    assert scenarios["external_api_timeout"]["observation"]["tool_failures"]["places_provider"] == 1
    assert scenarios["impossible_daily_driving_limit"]["observation"]["retries"]["route_retries"] <= 1
    assert scenarios["modification_invalidates_previous_route"]["checks"]["route_was_recomputed"]


def test_invalid_model_output_is_counted_and_logged_without_request_content(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "groq")
    monkeypatch.setattr(settings, "groq_model", "test-model")

    def invalid_itinerary(output_model, **kwargs):
        if output_model is DestinationRanking:
            return DestinationRanking(ranked_destinations=[
                {"name": name, "reason": "Provided candidate.", "match_score": score}
                for name, score in (("Mysuru", 90), ("Sakleshpur", 80), ("Chikkamagaluru", 70))
            ])
        assert output_model is GeneratedItinerary
        return GeneratedItinerary(days=[{"day": 1, "title": "Only one day", "plan": "Incomplete output."}])

    monkeypatch.setattr(nodes, "generate_structured", invalid_itinerary)
    marker = "PRIVATE-ORIGIN-MARKER"
    response, observation = execute_observed_graph(build_trip_graph(), {"request": {
        "origin": marker,
        "start_date": (date.today() + timedelta(days=10)).isoformat(),
        "duration_days": 2,
        "travelers": 1,
        "budget_inr": 50000,
        "interests": ["food"],
        "max_driving_hours_per_day": 5,
        "vehicle_mileage_kmpl": 15,
        "fuel_price_inr_per_litre": 100,
    }, "issues": []})

    assert len(response["itinerary"]) == 2
    assert observation["tool_failures"]["model"] == 1
    assert observation["usage"]["model_calls"] >= 1
    assert observation["model_version"] == "test-model"
    record_text = Path(settings.observability_log_path).read_text(encoding="utf-8")
    record = json.loads(record_text.splitlines()[-1])
    assert marker not in record_text
    assert "api_key" not in record
    assert "prompt_version" in record
    assert record["node_outcomes"]
