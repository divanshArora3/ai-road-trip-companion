from datetime import date
from pydantic import BaseModel, Field

from app.config import settings
from app.agents.llm import (
    LLMConfigurationError,
    LLMResponseError,
    generate_structured,
)
from app.services.budget import estimate_budget


# Clearly marked demo candidates. Not live recommendations or verified routing data.
DEMO_DESTINATIONS = [
    {
        "name": "Mysuru",
        "tags": ["culture", "food", "photography", "history"],
        "round_trip_km": 300,
        "one_way_drive_hours": 3.5,
        "reason": "A demo candidate with cultural sights and food options.",
    },
    {
        "name": "Chikkamagaluru",
        "tags": ["mountains", "scenic drives", "photography", "nature"],
        "round_trip_km": 500,
        "one_way_drive_hours": 5.0,
        "reason": "A demo candidate for hill scenery and photography.",
    },
    {
        "name": "Sakleshpur",
        "tags": ["mountains", "scenic drives", "photography", "nature"],
        "round_trip_km": 440,
        "one_way_drive_hours": 4.5,
        "reason": "A demo candidate for green landscapes and scenic drives.",
    },
]


class RankedDestination(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=500)
    match_score: int = Field(ge=0, le=100)


class DestinationRanking(BaseModel):
    ranked_destinations: list[RankedDestination]


class GeneratedDay(BaseModel):
    day: int = Field(ge=1, le=14)
    title: str = Field(min_length=1, max_length=120)
    plan: str = Field(min_length=1, max_length=500)


class GeneratedItinerary(BaseModel):
    days: list[GeneratedDay]


def validate_request(state: dict) -> dict:
    req = state["request"]
    issues = list(state.get("issues", []))
    start_date = req["start_date"]
    if isinstance(start_date, str):
        start_date = date.fromisoformat(start_date)
    if start_date < date.today():
        issues.append("The selected start date is in the past.")
    return {"issues": issues}


def research_destinations(state: dict) -> dict:
    req = state["request"]
    provider = settings.llm_provider.strip().lower()
    if provider == "openai":
        ranking = generate_structured(
            DestinationRanking,
            system_prompt=(
                "Rank only the supplied destination candidates for this road trip. "
                "Use only supplied trip and candidate data; do not invent destinations, "
                "distances, travel times, or live facts. Return every candidate exactly once."
            ),
            payload={
                "trip": _json_trip_request(req),
                "candidate_destinations": DEMO_DESTINATIONS,
            },
        )
        by_name = {candidate["name"]: candidate for candidate in DEMO_DESTINATIONS}
        ranked_names = [candidate.name for candidate in ranking.ranked_destinations]
        if len(ranked_names) != len(by_name) or set(ranked_names) != set(by_name):
            raise LLMResponseError("Destination ranking did not match the supplied candidates.")
        ranked = [
            {
                **by_name[candidate.name],
                "reason": candidate.reason,
                "match_score": candidate.match_score,
            }
            for candidate in ranking.ranked_destinations
        ]
        return {"destinations": ranked, "data_mode": "openai_demo"}
    if provider != "mock":
        raise LLMConfigurationError("LLM_PROVIDER must be 'mock' or 'openai'.")

    interests = {interest.lower() for interest in req["interests"]}
    ranked = []
    for destination in DEMO_DESTINATIONS:
        tags = {tag.lower() for tag in destination["tags"]}
        score = len(interests.intersection(tags))
        match_score = round(score / max(len(interests), 1) * 100)
        ranked.append({**destination, "match_score": match_score})
    ranked.sort(key=lambda item: item["match_score"], reverse=True)
    return {"destinations": ranked, "data_mode": "demo"}


def calculate_budget(state: dict) -> dict:
    req = state["request"]
    destination = state["destinations"][0]
    # Round-trip distance is demo data; real routing will replace this value.
    raw = estimate_budget(
        round_trip_km=destination["round_trip_km"],
        mileage_kmpl=req["vehicle_mileage_kmpl"],
        fuel_price_inr_per_litre=req["fuel_price_inr_per_litre"],
        travelers=req["travelers"],
        duration_days=req["duration_days"],
    )
    raw["within_budget"] = raw["total_inr"] <= req["budget_inr"]
    return {"expenses": raw}


def build_itinerary(state: dict) -> dict:
    req = state["request"]
    destinations = state["destinations"]
    selected = destinations[0]
    provider = settings.llm_provider.strip().lower()
    if provider == "openai":
        generated = generate_structured(
            GeneratedItinerary,
            system_prompt=(
                "Create one concise itinerary outline for every requested trip day. "
                "Use only the supplied trip and candidate destination data. Do not add "
                "other places, live facts, prices, or precise route claims. The final day "
                "of a multi-day trip is the return to the supplied origin."
            ),
            payload={
                "trip": _json_trip_request(req),
                "candidate_destinations": destinations,
                "selected_destination": selected,
            },
        )
        days_by_number = {day.day: day for day in generated.days}
        expected_days = set(range(1, req["duration_days"] + 1))
        if len(days_by_number) != len(generated.days) or set(days_by_number) != expected_days:
            raise LLMResponseError("Generated itinerary must include each trip day exactly once.")
        generated_days = [days_by_number[number] for number in sorted(days_by_number)]
        data_status = "ai_generated_from_demo_candidates"
    elif provider == "mock":
        generated_days = _mock_itinerary(req, selected)
        data_status = "illustrative_demo_data"
    else:
        raise LLMConfigurationError("LLM_PROVIDER must be 'mock' or 'openai'.")

    days = []
    for generated_day in generated_days:
        day_number = generated_day.day
        if day_number == 1:
            stops = [
                {
                    "name": selected["name"],
                    "reason": generated_day.plan,
                    "estimated_drive_hours_from_previous": selected["one_way_drive_hours"],
                    "estimated_cost_inr": round(state["expenses"]["activities_inr"] / req["duration_days"], 2),
                    "data_status": data_status,
                }
            ]
            title = generated_day.title
            drive_hours = selected["one_way_drive_hours"]
        elif day_number == req["duration_days"] and req["duration_days"] > 1:
            stops = [
                {
                    "name": f"Return to {req['origin']}",
                    "reason": generated_day.plan,
                    "estimated_drive_hours_from_previous": selected["one_way_drive_hours"],
                    "estimated_cost_inr": 0,
                    "data_status": data_status,
                }
            ]
            title = generated_day.title
            drive_hours = selected["one_way_drive_hours"]
        else:
            stops = [
                {
                    "name": f"{selected['name']} local exploration",
                    "reason": generated_day.plan,
                    "estimated_drive_hours_from_previous": 0.5,
                    "estimated_cost_inr": round(state["expenses"]["activities_inr"] / req["duration_days"], 2),
                    "data_status": data_status,
                }
            ]
            title = generated_day.title
            drive_hours = 0.5
        days.append({
            "day": day_number,
            "title": title,
            "stops": stops,
            "estimated_driving_hours": drive_hours,
        })
    return {"itinerary": days}


def _json_trip_request(request: dict) -> dict:
    start_date = request["start_date"]
    return {**request, "start_date": start_date.isoformat() if isinstance(start_date, date) else start_date}


def _mock_itinerary(request: dict, selected: dict) -> list[GeneratedDay]:
    days = []
    for day_number in range(1, request["duration_days"] + 1):
        if day_number == 1:
            title = f"Travel to {selected['name']} and explore"
            plan = selected["reason"]
        elif day_number == request["duration_days"]:
            title = f"Return to {request['origin']}"
            plan = "Return journey; route is not live-verified in demo mode."
        else:
            title = f"Explore {selected['name']}"
            plan = "Flexible day for activities matching the selected interests."
        days.append(GeneratedDay(day=day_number, title=title, plan=plan))
    return days


def verify_plan(state: dict) -> dict:
    req = state["request"]
    issues = list(state.get("issues", []))
    if not state["expenses"]["within_budget"]:
        issues.append("The estimated budget exceeds the requested budget; the demo workflow does not yet automatically replan.")
    for day in state["itinerary"]:
        if day["estimated_driving_hours"] > req["max_driving_hours_per_day"]:
            issues.append(
                f"Day {day['day']} exceeds the requested daily driving limit in demo estimates."
            )
    return {"issues": issues}


def format_response(state: dict) -> dict:
    req = state["request"]
    destination = state["destinations"][0]
    warnings = [
        "Destinations, distances, drive times, and cost assumptions are illustrative, not live-verified.",
        "No live weather, traffic, opening hours, accommodation prices, or booking availability has been checked.",
    ]
    if state.get("data_mode") == "openai_demo":
        warnings.append("AI mode: destination ranking and itinerary text were generated from the supplied demo candidates and trip data.")
    else:
        warnings.insert(0, "Demo mode: destination ranking and itinerary use deterministic mock behavior.")
    warnings.extend(state.get("issues", []))
    return {
        "response": {
            "summary": f"Draft {req['duration_days']}-day trip from {req['origin']} focused on {destination['name']}.",
            "origin": req["origin"],
            "start_date": req["start_date"],
            "duration_days": req["duration_days"],
            "travelers": req["travelers"],
            "budget_inr": req["budget_inr"],
            "expenses": state["expenses"],
            "itinerary": state["itinerary"],
            "warnings": warnings,
            "data_mode": state.get("data_mode", "demo"),
        }
    }
