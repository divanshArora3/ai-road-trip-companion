from datetime import date
from pydantic import BaseModel, Field

from app.config import settings
from app.agents.llm import (
    LLMConfigurationError,
    LLMResponseError,
    generate_structured,
)
from app.services.budget import estimate_budget
from app.services.places import PlacesNoResultsError, get_places_provider, place_queries
from app.services.weather import WeatherProviderError, get_weather_provider, unavailable_weather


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
    places_provider = get_places_provider(
        settings.places_provider.strip().lower(),
        settings.google_places_api_key,
        settings.geoapify_api_key,
    )
    places = places_provider.search(place_queries(req["origin"], req["interests"]), max_results=10)
    if not places:
        raise PlacesNoResultsError("No matching places were returned by the configured provider.")
    destinations = [place.model_dump(mode="json") for place in places]
    # Keep live provider results grounded, linked, and out of model-generated claims.
    if places_provider.provider_name in ("google_places", "openstreetmap", "geoapify"):
        return {"destinations": destinations, "data_mode": places_provider.provider_name}

    provider = settings.llm_provider.strip().lower()
    if provider == "groq":
        ranking = generate_structured(
            DestinationRanking,
            system_prompt=(
                "Rank only the supplied destination candidates for this road trip. "
                "Use only supplied trip and candidate data; do not invent destinations, "
                "distances, travel times, or live facts. Return every candidate exactly once."
            ),
            payload={
                "trip": _json_trip_request(req),
                "candidate_destinations": destinations,
            },
        )
        by_name = {candidate["name"]: candidate for candidate in destinations}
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
        return {"destinations": ranked, "data_mode": f"{provider}_demo"}
    if provider != "mock":
        raise LLMConfigurationError("LLM_PROVIDER must be 'mock' or 'groq'.")

    return {"destinations": destinations, "data_mode": "demo"}


def fetch_weather(state: dict) -> dict:
    provider_name = settings.weather_provider.strip().lower()
    try:
        weather_provider = get_weather_provider(
            provider_name,
            endpoint=settings.open_meteo_endpoint,
            api_key=settings.open_meteo_api_key,
        )
    except WeatherProviderError as exc:
        return {"weather": unavailable_weather(str(exc)).model_dump(mode="json")}
    if weather_provider is None:
        return {"weather": unavailable_weather().model_dump(mode="json")}
    destination = state["destinations"][0]
    latitude, longitude = destination.get("latitude"), destination.get("longitude")
    if latitude is None or longitude is None:
        return {"weather": unavailable_weather("Weather is unavailable because the selected place has no provider coordinates.").model_dump(mode="json")}
    start_date = state["request"]["start_date"]
    if isinstance(start_date, str):
        start_date = date.fromisoformat(start_date)
    try:
        result = weather_provider.forecast(
            latitude=latitude,
            longitude=longitude,
            start_date=start_date,
            duration_days=state["request"]["duration_days"],
        )
    except Exception as exc:
        result = unavailable_weather(str(exc))
    return {"weather": result.model_dump(mode="json")}


def calculate_budget(state: dict) -> dict:
    req = state["request"]
    destination = state["destinations"][0]
    raw = estimate_budget(
        round_trip_km=destination.get("round_trip_km"),
        mileage_kmpl=req["vehicle_mileage_kmpl"],
        fuel_price_inr_per_litre=req["fuel_price_inr_per_litre"],
        travelers=req["travelers"],
        duration_days=req["duration_days"],
    )
    raw["within_budget"] = raw["total_inr"] <= req["budget_inr"] if raw["total_inr"] is not None else None
    return {"expenses": raw}


def build_itinerary(state: dict) -> dict:
    req = state["request"]
    destinations = state["destinations"]
    selected = destinations[0]
    provider = settings.llm_provider.strip().lower()
    if state.get("data_mode") in ("google_places", "openstreetmap", "geoapify"):
        generated_days = [
            GeneratedDay(
                day=day_number,
                title=f"Trip day {day_number}",
                plan="Destination details are listed separately from the place provider; routing and itinerary details are unavailable.",
            )
            for day_number in range(1, req["duration_days"] + 1)
        ]
        data_status = f"{state['data_mode']}_result"
    elif provider == "groq":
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
        data_status = "ai_generated_from_mock_candidates"
    elif provider == "mock":
        generated_days = _mock_itinerary(req, selected)
        data_status = "illustrative_demo_data"
    else:
        raise LLMConfigurationError("LLM_PROVIDER must be 'mock' or 'groq'.")

    days = []
    for generated_day in generated_days:
        day_number = generated_day.day
        if day_number == 1:
            is_live_places = state.get("data_mode") in ("google_places", "openstreetmap", "geoapify")
            stops = [
                {
                    "name": "Destination research" if is_live_places else selected["name"],
                    "reason": generated_day.plan,
                    "estimated_drive_hours_from_previous": selected.get("one_way_drive_hours"),
                    "estimated_cost_inr": None if is_live_places else round(state["expenses"]["activities_inr"] / req["duration_days"], 2),
                    "data_status": data_status,
                }
            ]
            title = generated_day.title
            drive_hours = selected.get("one_way_drive_hours")
        elif day_number == req["duration_days"] and req["duration_days"] > 1:
            stops = [
                {
                    "name": f"Return to {req['origin']}",
                    "reason": generated_day.plan,
                    "estimated_drive_hours_from_previous": selected.get("one_way_drive_hours"),
                    "estimated_cost_inr": None if state.get("data_mode") in ("google_places", "openstreetmap", "geoapify") else 0,
                    "data_status": data_status,
                }
            ]
            title = generated_day.title
            drive_hours = selected.get("one_way_drive_hours")
        else:
            is_live_places = state.get("data_mode") in ("google_places", "openstreetmap", "geoapify")
            stops = [
                {
                    "name": "Destination research" if is_live_places else f"{selected['name']} local exploration",
                    "reason": generated_day.plan,
                    "estimated_drive_hours_from_previous": selected.get("one_way_drive_hours"),
                    "estimated_cost_inr": None if is_live_places else round(state["expenses"]["activities_inr"] / req["duration_days"], 2),
                    "data_status": data_status,
                }
            ]
            title = generated_day.title
            drive_hours = selected.get("one_way_drive_hours")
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
            plan = selected.get("reason", "Mock example; no provider details are available.")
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
    if state["expenses"]["within_budget"] is False:
        issues.append("The estimated budget exceeds the requested budget; the demo workflow does not yet automatically replan.")
    for day in state["itinerary"]:
        if day["estimated_driving_hours"] is not None and day["estimated_driving_hours"] > req["max_driving_hours_per_day"]:
            issues.append(
                f"Day {day['day']} exceeds the requested daily driving limit in demo estimates."
            )
    return {"issues": issues}


def format_response(state: dict) -> dict:
    req = state["request"]
    destination = state["destinations"][0]
    warnings = []
    if state.get("data_mode") == "groq_demo":
        warnings.append("AI mode: destination ranking and itinerary text were generated from mock place results and trip data.")
    elif state.get("data_mode") in ("google_places", "openstreetmap", "geoapify"):
        provider_name = {
            "openstreetmap": "OpenStreetMap",
            "geoapify": "Geoapify and OpenStreetMap",
            "google_places": "Google Places",
        }[state.get("data_mode")]
        warnings.extend([
            f"Place names, coordinates, available metadata, and links are returned by {provider_name}; no route distance or drive time is verified.",
            "Live place results are returned with source links and are not sent to the Groq model.",
        ])
    else:
        warnings.append("Demo mode: place results are mock examples and do not describe verified businesses or attractions.")
    if state.get("weather", {}).get("status") != "available":
        warnings.append(state.get("weather", {}).get("reason") or "Weather forecast is unavailable.")
    warnings.append("Route distances, drive times, lodging, food, toll, and activity costs are estimates or unavailable; none are provider-verified.")
    warnings.extend(state.get("issues", []))
    summary = (
        f"Draft {req['duration_days']}-day trip from {req['origin']}."
        if state.get("data_mode") in ("google_places", "openstreetmap", "geoapify")
        else f"Draft {req['duration_days']}-day trip from {req['origin']} focused on {destination['name']}."
    )
    return {
        "response": {
            "summary": summary,
            "origin": req["origin"],
            "start_date": req["start_date"],
            "duration_days": req["duration_days"],
            "travelers": req["travelers"],
            "budget_inr": req["budget_inr"],
            "expenses": state["expenses"],
            "itinerary": state["itinerary"],
            "destinations": state["destinations"],
            "weather": state.get("weather") or unavailable_weather().model_dump(mode="json"),
            "warnings": warnings,
            "data_mode": state.get("data_mode", "demo"),
        }
    }
