from datetime import date, timedelta
from pydantic import BaseModel, Field

from app.config import settings
from app.agents.llm import (
    LLMConfigurationError,
    LLMResponseError,
    generate_structured,
)
from app.agents.state import TripState, TripUpdate, ConstraintFinding, PlanValidation
from app.services.budget import estimate_budget
from app.services.places import PlacesNoResultsError, get_places_provider, place_queries
from app.services.weather import WeatherProviderError, get_weather_provider, unavailable_weather
from app.services.routes import (
    RoutePlan,
    RoutePlanningService,
    RouteProviderError,
    get_route_provider,
    unavailable_route,
)


MAX_REVISIONS = 2
MAX_MODEL_CALLS = 3
MAX_PROVIDER_OPERATIONS = 5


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


def validate_request(state: TripState) -> TripUpdate:
    req = state["request"]
    issues = list(state.get("issues", []))
    hard_requirements = [
        f"Start date: {req['start_date']}",
        f"Trip duration: {req['duration_days']} day(s)",
        f"Maximum driving: {req['max_driving_hours_per_day']} hours/day",
        f"Budget ceiling: ₹{req['budget_inr']}",
        f"Mandatory stops: {', '.join(req.get('mandatory_stops', [])) or 'none'}",
    ]
    start_date = req["start_date"]
    if isinstance(start_date, str):
        start_date = date.fromisoformat(start_date)
    if start_date < date.today():
        issues.append("The selected start date is in the past.")
    return {
        "issues": issues,
        "hard_requirements": hard_requirements,
        "preferences": list(req.get("interests", [])),
        "call_counts": {"provider_operations": 0, "model_calls": 0, "route_plans": 0},
        "revision_count": 0,
        "route_revision_count": 0,
        "budget_revision_count": 0,
        "itinerary_revision_count": 0,
        "route_revision_mode": "normal",
        "revision_history": [],
        "failure_messages": [],
    }


def research_destinations(state: TripState) -> TripUpdate:
    req = state["request"]
    counts = dict(state.get("call_counts", {}))
    failures = list(state.get("failure_messages", []))
    if counts.get("provider_operations", 0) >= MAX_PROVIDER_OPERATIONS:
        reason = "Provider-operation limit reached before destination research."
        return {"destinations": [], "data_mode": "unavailable", "failure_messages": [*failures, reason], "call_counts": counts}
    counts["provider_operations"] = counts.get("provider_operations", 0) + 1
    try:
        places_provider = get_places_provider(
            settings.places_provider.strip().lower(),
            settings.google_places_api_key,
            settings.geoapify_api_key,
        )
        # When the request names a required destination, research attractions
        # there instead of returning landmarks clustered around the start.
        # The route planner still receives the origin and all mandatory stops.
        research_anchor = (req.get("mandatory_stops") or [req["origin"]])[0]
        queries = place_queries(research_anchor, req["interests"])
        if state.get("research_query_hint"):
            queries.append(f"{state['research_query_hint']} near {research_anchor}")
        places = places_provider.search(queries, max_results=10)
        if not places:
            raise PlacesNoResultsError("No matching places were returned by the configured provider.")
    except Exception as exc:
        reason = str(exc) if isinstance(exc, PlacesNoResultsError) else "Destination provider failed; no live destination facts are available."
        if state.get("existing_destinations"):
            return {"destinations": state.get("existing_destinations", []), "data_mode": state.get("data_mode", "unavailable"), "failure_messages": [*failures, reason], "call_counts": counts}
        return {"destinations": [], "data_mode": "unavailable", "failure_messages": [*failures, reason], "call_counts": counts}
    destinations = [place.model_dump(mode="json") for place in places]
    excluded = {name.casefold() for name in state.get("exclude_destination_names", [])}
    if excluded:
        destinations = [item for item in destinations if item.get("name", "").casefold() not in excluded]
    replacement_index = state.get("destination_replacement_index")
    if replacement_index is not None:
        previous = list(state.get("existing_destinations", []))
        if not destinations or replacement_index >= len(previous):
            return {
                "destinations": previous,
                "data_mode": state.get("data_mode", places_provider.provider_name),
                "failure_messages": [*failures, "No distinct researched destination was available to replace the requested stop."],
                "call_counts": counts,
            }
        previous[replacement_index] = destinations[0]
        destinations = previous
        return {"destinations": destinations, "data_mode": places_provider.provider_name, "call_counts": counts}
    # Keep live provider results grounded, linked, and out of model-generated claims.
    if places_provider.provider_name in ("google_places", "openstreetmap", "geoapify"):
        return {"destinations": destinations, "data_mode": places_provider.provider_name, "call_counts": counts}

    provider = settings.llm_provider.strip().lower()
    if provider == "groq":
        if counts.get("model_calls", 0) >= MAX_MODEL_CALLS:
            return {"destinations": destinations, "data_mode": "demo", "failure_messages": [*failures, "Model-call limit reached; retained provider candidate order."], "call_counts": counts}
        counts["model_calls"] = counts.get("model_calls", 0) + 1
        try:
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
        except Exception:
            return {"destinations": destinations, "data_mode": "demo", "failure_messages": [*failures, "Destination ranking model failed; retained provider candidate order."], "call_counts": counts}
        by_name = {candidate["name"]: candidate for candidate in destinations}
        ranked_names = [candidate.name for candidate in ranking.ranked_destinations]
        if len(ranked_names) != len(by_name) or set(ranked_names) != set(by_name):
            return {"destinations": destinations, "data_mode": "demo", "failure_messages": [*failures, "Destination ranking was invalid; retained provider candidate order."], "call_counts": counts}
        ranked = [
            {
                **by_name[candidate.name],
                "reason": candidate.reason,
                "match_score": candidate.match_score,
            }
            for candidate in ranking.ranked_destinations
        ]
        return {"destinations": ranked, "data_mode": f"{provider}_demo", "call_counts": counts}
    if provider != "mock":
        return {"destinations": destinations, "data_mode": "demo", "failure_messages": [*failures, "Unsupported LLM provider; retained deterministic destination order."], "call_counts": counts}

    return {"destinations": destinations, "data_mode": "demo", "call_counts": counts}


def fetch_weather(state: TripState) -> TripUpdate:
    provider_name = settings.weather_provider.strip().lower()
    counts = dict(state.get("call_counts", {}))
    if provider_name != "none" and counts.get("provider_operations", 0) >= MAX_PROVIDER_OPERATIONS:
        return {"weather": unavailable_weather("Provider-operation limit reached before weather lookup.").model_dump(mode="json"), "call_counts": counts}
    if provider_name != "none":
        counts["provider_operations"] = counts.get("provider_operations", 0) + 1
    try:
        weather_provider = get_weather_provider(
            provider_name,
            endpoint=settings.open_meteo_endpoint,
            api_key=settings.open_meteo_api_key,
        )
    except WeatherProviderError as exc:
        return {"weather": unavailable_weather(str(exc)).model_dump(mode="json"), "call_counts": counts}
    if weather_provider is None:
        return {"weather": unavailable_weather().model_dump(mode="json"), "call_counts": counts}
    if not state.get("destinations"):
        return {"weather": unavailable_weather("Weather is unavailable because destination research returned no locations.").model_dump(mode="json"), "call_counts": counts}
    destination = state["destinations"][0]
    latitude, longitude = destination.get("latitude"), destination.get("longitude")
    if latitude is None or longitude is None:
        return {"weather": unavailable_weather("Weather is unavailable because the selected place has no provider coordinates.").model_dump(mode="json"), "call_counts": counts}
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
        result = unavailable_weather("Weather provider failed; forecast is unavailable.")
    return {"weather": result.model_dump(mode="json"), "call_counts": counts}


def plan_route(state: TripState) -> TripUpdate:
    req = state["request"]
    counts = dict(state.get("call_counts", {}))
    if settings.route_provider.strip().lower() != "none":
        if counts.get("provider_operations", 0) >= MAX_PROVIDER_OPERATIONS or counts.get("route_plans", 0) >= 2:
            route = unavailable_route(
                origin=req["origin"], end_location=req.get("end_location"),
                requested_days=req["duration_days"],
                max_driving_hours_per_day=req["max_driving_hours_per_day"],
                reason="Route-provider call limit reached; use fewer stops or try again later.",
            )
            return {"route": route.model_dump(mode="json"), "call_counts": counts}
        counts["provider_operations"] = counts.get("provider_operations", 0) + 1
        counts["route_plans"] = counts.get("route_plans", 0) + 1
    provider_name = settings.route_provider.strip().lower()
    try:
        provider = get_route_provider(provider_name, settings.geoapify_api_key)
    except RouteProviderError as exc:
        route = unavailable_route(
            origin=req["origin"], end_location=req.get("end_location"),
            requested_days=req["duration_days"],
            max_driving_hours_per_day=req["max_driving_hours_per_day"], reason=str(exc),
        )
        return {"route": route.model_dump(mode="json"), "call_counts": counts}
    if provider is None:
        route = unavailable_route(
            origin=req["origin"], end_location=req.get("end_location"),
            requested_days=req["duration_days"],
            max_driving_hours_per_day=req["max_driving_hours_per_day"],
            reason="Live route planning is not configured. Set ROUTE_PROVIDER=geoapify and GEOAPIFY_API_KEY.",
        )
    else:
        route = RoutePlanningService(provider).plan(
            origin=req["origin"],
            end_location=req.get("end_location"),
            attraction_candidates=([] if state.get("route_revision_mode") == "mandatory_only" else state.get("destinations", [])),
            mandatory_stops=req.get("mandatory_stops", []),
            requested_days=req["duration_days"],
            max_driving_hours_per_day=req["max_driving_hours_per_day"],
        )
    return {"route": route.model_dump(mode="json"), "call_counts": counts}


def calculate_budget(state: TripState) -> TripUpdate:
    req = state["request"]
    destination = (state.get("destinations") or [{}])[0]
    raw = estimate_budget(
        round_trip_km=(
            state["route"]["total_distance_meters"] / 1000
            if state.get("route", {}).get("status") == "available"
            else destination.get("round_trip_km") if settings.route_provider.strip().lower() == "none" else None
        ),
        mileage_kmpl=req["vehicle_mileage_kmpl"],
        fuel_price_inr_per_litre=req["fuel_price_inr_per_litre"],
        travelers=req["travelers"],
        duration_days=req["duration_days"],
        rooms=req.get("rooms"),
        accommodation_rate_inr_per_room_per_night=req.get("accommodation_rate_inr_per_room_per_night", 1800),
        tolls_parking_inr_per_day=req.get("tolls_parking_inr_per_day", 250),
        food_allowance_inr_per_person_per_day=req.get("food_allowance_inr_per_person_per_day", 650),
        activities_allowance_inr_per_person_per_day=req.get("activities_allowance_inr_per_person_per_day", 400),
        contingency_percent=req.get("contingency_percent", 10),
        contingency_amount_inr=req.get("contingency_amount_inr"),
        provided_inputs=set(req.get("_provided_fields", [])),
        route_source=(state.get("route", {}).get("provider") if state.get("route", {}).get("status") == "available" else None),
    )
    raw["within_budget"] = raw["total_inr"] <= req["budget_inr"] if raw["total_inr"] is not None else None
    raw["remaining_budget_inr"] = round(req["budget_inr"] - raw["total_inr"], 2) if raw["total_inr"] is not None else None
    return {"expenses": raw}


def build_itinerary(state: TripState) -> TripUpdate:
    req = state["request"]
    destinations = state.get("destinations", [])
    selected = destinations[0] if destinations else None
    route = RoutePlan.model_validate(state.get("route") or {})
    provider = settings.llm_provider.strip().lower()
    failures = list(state.get("failure_messages", []))
    fallback_drive_hours = selected.get("one_way_drive_hours") if selected and settings.route_provider.strip().lower() == "none" else None
    if route.status == "available":
        days = []
        for route_day in route.days:
            day_stops = [
                {
                    "name": leg.to_stop,
                    "reason": "Driving leg supplied by Geoapify; activity time is not included.",
                    "estimated_drive_hours_from_previous": round(leg.duration / 3600, 2),
                    "estimated_cost_inr": None,
                    "data_status": "geoapify_route_result",
                    "mandatory": next((stop.mandatory for stop in route.ordered_stops if stop.name == leg.to_stop), False),
                }
                for leg in route_day.legs
            ]
            days.append({
                "day": route_day.day,
                "title": f"Driving day {route_day.day}",
                "stops": day_stops,
                "estimated_driving_hours": round(route_day.driving_duration_seconds / 3600, 2),
                "driving_distance_km": round(route_day.distance_meters / 1000, 2),
                "route_legs": [leg.model_dump(mode="json") for leg in route_day.legs],
                "within_max_driving_time": not route_day.exceeds_daily_limit,
                "suggested_rest_break_count": route_day.suggested_rest_break_count,
                "suggested_rest_break_minutes": route_day.suggested_rest_break_minutes,
                "activity_duration_hours": None,
                "activity_time_status": route_day.activity_time_status,
            })
        while len(days) < req["duration_days"]:
            day_number = len(days) + 1
            days.append({
                "day": day_number,
                "title": f"Day {day_number} · activities not scheduled",
                "stops": [],
                "estimated_driving_hours": 0,
                "driving_distance_km": 0,
                "route_legs": [],
                "within_max_driving_time": True,
                "suggested_rest_break_count": 0,
                "suggested_rest_break_minutes": 0,
                "activity_duration_hours": None,
                "activity_time_status": "not_estimated",
            })
        _add_weather_alternative(days, state)
        return {"itinerary": days}
    if selected is None:
        return {"itinerary": [{
            "day": day_number,
            "title": f"Trip day {day_number} · planning unavailable",
            "stops": [],
            "estimated_driving_hours": None,
            "driving_distance_km": None,
            "route_legs": [],
            "within_max_driving_time": None,
            "activity_duration_hours": None,
            "activity_time_status": "not_estimated",
        } for day_number in range(1, req["duration_days"] + 1)]}
    if settings.route_provider.strip().lower() != "none":
        generated_days = [
            GeneratedDay(
                day=day_number,
                title=f"Trip day {day_number}",
                plan="Route unavailable; do not travel until the route is checked or another route provider is configured.",
            )
            for day_number in range(1, req["duration_days"] + 1)
        ]
        data_status = "route_unavailable"
    elif state.get("data_mode") in ("google_places", "openstreetmap", "geoapify"):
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
        counts = dict(state.get("call_counts", {}))
        if counts.get("model_calls", 0) >= MAX_MODEL_CALLS:
            generated_days = _mock_itinerary(req, selected)
            data_status = "deterministic_fallback_model_call_limit"
            failures.append("Model-call limit reached; used a deterministic itinerary template.")
        else:
            counts["model_calls"] = counts.get("model_calls", 0) + 1
            try:
                generated = generate_structured(
                    GeneratedItinerary,
                    system_prompt=(
                        "Create one concise itinerary outline for every requested trip day. "
                        "Use only the supplied trip and candidate destination data. Do not add "
                        "other places, live facts, prices, or precise route claims. The final day "
                        "of a multi-day trip is the return to the supplied origin. If the activity "
                        "allowance is zero, favor free activities."
                    ),
                    payload={
                        "trip": _json_trip_request(req),
                        "candidate_destinations": destinations,
                        "selected_destination": selected,
                        "revision_history": state.get("revision_history", []),
                    },
                )
                days_by_number = {day.day: day for day in generated.days}
                expected_days = set(range(1, req["duration_days"] + 1))
                if len(days_by_number) != len(generated.days) or set(days_by_number) != expected_days:
                    raise LLMResponseError("Generated itinerary must include each trip day exactly once.")
                generated_days = [days_by_number[number] for number in sorted(days_by_number)]
                data_status = "ai_generated_from_mock_candidates"
            except Exception:
                generated_days = _mock_itinerary(req, selected)
                data_status = "deterministic_fallback_model_failure"
                failures.append("Itinerary model failed or returned invalid output; used a deterministic template.")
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
                    "estimated_drive_hours_from_previous": fallback_drive_hours,
                    "estimated_cost_inr": None if is_live_places else round(state["expenses"]["activities_inr"] / req["duration_days"], 2),
                    "data_status": data_status,
                }
            ]
            title = generated_day.title
            drive_hours = fallback_drive_hours
        elif day_number == req["duration_days"] and req["duration_days"] > 1:
            stops = [
                {
                    "name": f"Return to {req['origin']}",
                    "reason": generated_day.plan,
                    "estimated_drive_hours_from_previous": fallback_drive_hours,
                    "estimated_cost_inr": None if state.get("data_mode") in ("google_places", "openstreetmap", "geoapify") else 0,
                    "data_status": data_status,
                }
            ]
            title = generated_day.title
            drive_hours = fallback_drive_hours
        else:
            is_live_places = state.get("data_mode") in ("google_places", "openstreetmap", "geoapify")
            stops = [
                {
                    "name": "Destination research" if is_live_places else f"{selected['name']} local exploration",
                    "reason": generated_day.plan,
                    "estimated_drive_hours_from_previous": fallback_drive_hours,
                    "estimated_cost_inr": None if is_live_places else round(state["expenses"]["activities_inr"] / req["duration_days"], 2),
                    "data_status": data_status,
                }
            ]
            title = generated_day.title
            drive_hours = fallback_drive_hours
        days.append({
            "day": day_number,
            "title": title,
            "stops": stops,
            "estimated_driving_hours": drive_hours,
            "driving_distance_km": None,
            "route_legs": [],
            "within_max_driving_time": None,
            "activity_duration_hours": None,
            "activity_time_status": "not_estimated",
        })
    update: TripUpdate = {"itinerary": days}
    if provider == "groq" and "counts" in locals():
        update["call_counts"] = counts
    if failures != state.get("failure_messages", []):
        update["failure_messages"] = failures
    _add_weather_alternative(days, state)
    update["itinerary"] = days
    return update


def _add_weather_alternative(days: list[dict], state: TripState) -> None:
    target_day = state.get("weather_alternative_day")
    if not target_day:
        return
    weather = state.get("weather") or {}
    forecast = weather.get("daily", [])
    req = state["request"]
    start_date = req.get("start_date")
    if isinstance(start_date, str):
        start_date = date.fromisoformat(start_date)
    forecast_date = (start_date + timedelta(days=target_day - 1)).isoformat() if start_date else None
    day_forecast = next((item for item in forecast if item.get("date") == forecast_date), None)
    probability = day_forecast.get("precipitation_probability_max") if day_forecast else None
    prefix = f"The weather provider estimates up to {probability:g}% precipitation probability for this date. " if probability is not None else "No usable provider forecast is available for this date. "
    backup = {
        "name": "Weather contingency",
        "reason": prefix + "If rain occurs, consider a sheltered activity or shorten outdoor stops. No specific indoor venue has been verified.",
        "estimated_drive_hours_from_previous": None,
        "estimated_cost_inr": None,
        "data_status": "weather_contingency_suggestion",
        "mandatory": False,
    }
    for day in days:
        if day.get("day") == target_day:
            day.setdefault("stops", []).append(backup)


def _json_trip_request(request: dict) -> dict:
    start_date = request["start_date"]
    return {key: value for key, value in request.items() if not key.startswith("_")} | {
        "start_date": start_date.isoformat() if isinstance(start_date, date) else start_date
    }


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


def verify_plan(state: TripState) -> TripUpdate:
    req = state["request"]
    issues = list(state.get("issues", []))
    route = state.get("route") or {}
    expenses = state.get("expenses", {})
    findings: list[ConstraintFinding] = []

    if expenses.get("within_budget") is True:
        findings.append({"code": "budget_limit", "category": "hard", "status": "passed", "message": f"Estimated total is within the ₹{req['budget_inr']:g} budget.", "action": None})
    elif expenses.get("within_budget") is False:
        message = f"Estimated total ₹{expenses['total_inr']:g} exceeds the ₹{req['budget_inr']:g} budget."
        findings.append({"code": "budget_limit", "category": "hard", "status": "failed", "message": message, "action": "Reduce discretionary costs or raise the budget."})
        issues.append(message)
    else:
        findings.append({"code": "budget_limit", "category": "hard", "status": "unverified", "message": "Budget total is incomplete because route distance is unavailable.", "action": "Configure live routing or verify a route distance."})

    has_failed_route = False
    if route.get("status") == "available":
        route_feasible = route.get("feasibility_status") == "feasible"
        has_failed_route = not route_feasible
        if route_feasible:
            findings.append({"code": "daily_driving_limit", "category": "hard", "status": "passed", "message": "Provider route fits the requested daily driving limit and duration.", "action": None})
        else:
            message = route.get("reason") or "Provider route exceeds a driving constraint."
            findings.append({"code": "daily_driving_limit", "category": "hard", "status": "failed", "message": message, "action": "Remove optional stops, add days, or change the route."})
            issues.append(message)
        mandatory = [str(name).casefold() for name in req.get("mandatory_stops", [])]
        resolved = [stop.get("name", "").casefold() for stop in route.get("ordered_stops", [])]
        missing = [name for name in mandatory if not any(name in stop for stop in resolved)]
        if missing:
            has_failed_route = True
        findings.append({"code": "mandatory_stops", "category": "hard", "status": "failed" if missing else "passed", "message": f"Mandatory stops missing from route: {', '.join(missing)}." if missing else "All mandatory stops are included in the provider route.", "action": "Correct or resolve each mandatory stop." if missing else None})
    else:
        route_reason = route.get("reason") or "No provider route is available to verify driving time."
        route_action = (
            "Retry after the route provider responds, or verify the route manually."
            if "timed out" in route_reason.casefold()
            else "Configure a route provider or verify the route manually."
        )
        findings.append({"code": "daily_driving_limit", "category": "hard", "status": "unverified", "message": route_reason, "action": route_action})
        for day in state.get("itinerary", []):
            hours = day.get("estimated_driving_hours")
            if hours is not None and hours > req["max_driving_hours_per_day"]:
                message = f"Day {day['day']} illustrative driving estimate exceeds the requested daily driving limit."
                issues.append(message)
                findings.append({"code": "illustrative_driving_limit", "category": "information", "status": "advisory", "message": message, "action": "Use live routing to verify or revise the day plan."})
        if req.get("mandatory_stops"):
            findings.append({"code": "mandatory_stops", "category": "hard", "status": "unverified", "message": "Mandatory stops could not be checked against a provider route.", "action": "Configure a route provider."})

    expected_days = req["duration_days"]
    if len(state.get("itinerary", [])) == expected_days:
        findings.append({"code": "trip_duration", "category": "hard", "status": "passed", "message": "Itinerary contains one entry for each requested day.", "action": None})
    else:
        findings.append({"code": "trip_duration", "category": "hard", "status": "failed", "message": "Itinerary day count does not match the requested duration.", "action": "Regenerate the day-by-day itinerary."})

    findings.extend({"code": "provider_or_model_failure", "category": "information", "status": "advisory", "message": message, "action": "Review provider configuration or retry later."} for message in state.get("failure_messages", []))
    over_budget = expenses.get("within_budget") is False
    revisions = list(state.get("revision_history", []))
    decision = "finish"
    optional_stops = [s for s in route.get("ordered_stops", []) if s.get("stop_type") == "attraction" and not s.get("mandatory")]
    if has_failed_route and state.get("route_revision_count", 0) < 1 and state.get("revision_count", 0) < MAX_REVISIONS:
        decision = "revise_route"
    elif over_budget and optional_stops and state.get("route_revision_count", 0) < 1 and state.get("revision_count", 0) < MAX_REVISIONS:
        decision = "revise_route"
    elif over_budget and expenses.get("categories", {}).get("activities", {}).get("source") == "estimate" and expenses.get("activities_inr", 0) > 0 and state.get("budget_revision_count", 0) < 1 and state.get("revision_count", 0) < MAX_REVISIONS:
        decision = "revise_budget"
    elif any(f["code"] == "trip_duration" and f["status"] == "failed" for f in findings) and state.get("itinerary_revision_count", 0) < 1 and state.get("revision_count", 0) < MAX_REVISIONS:
        decision = "revise_itinerary"

    if decision != "finish":
        return {"verification_decision": decision, "revision_history": revisions, "issues": issues}

    hard_statuses = [f["status"] for f in findings if f["category"] == "hard"]
    if any(value in ("failed", "unverified") for value in hard_statuses):
        validation_status = "unresolved"
        issues.extend(f["action"] for f in findings if f["category"] == "hard" and f["status"] in ("failed", "unverified") and f["action"] and f["action"] not in issues)
    else:
        validation_status = "revised" if state.get("revision_count", 0) > 0 else "passed"
    validation: PlanValidation = {
        "status": validation_status,
        "constraints": findings,
        "revision_history": revisions,
        "revision_count": state.get("revision_count", 0),
        "call_counts": state.get("call_counts", {}),
    }
    return {"validation": validation, "verification_decision": "finish", "revision_history": revisions, "issues": list(dict.fromkeys(issues))}


def revise_route(state: TripState) -> TripUpdate:
    revisions = list(state.get("revision_history", []))
    optional_stops = [stop for stop in (state.get("route") or {}).get("ordered_stops", []) if stop.get("stop_type") == "attraction" and not stop.get("mandatory")]
    if optional_stops:
        reason = "Removed optional attraction waypoints and retained origin, end, and mandatory stops to reduce route distance and driving time."
    else:
        reason = "Rechecked the route with only hard-required waypoints; no optional stops were available to remove, so any remaining violation will be reported unresolved."
    revisions.append(reason)
    summary = _add_recalculated_steps(state, ["route_planning", "budget_calculation", "itinerary_generation"])
    return {"route_revision_mode": "mandatory_only", "route_revision_count": state.get("route_revision_count", 0) + 1, "revision_count": state.get("revision_count", 0) + 1, "revision_history": revisions, **({"modification_summary": summary} if summary else {})}


def revise_budget(state: TripState) -> TripUpdate:
    req = dict(state["request"])
    req["activities_allowance_inr_per_person_per_day"] = 0
    revisions = list(state.get("revision_history", []))
    revisions.append("Set the estimate-only activity allowance to ₹0/person/day and asked itinerary generation to favor free activities; user-entered amounts were not changed.")
    steps = list(state.get("recalculation_steps", []))
    if "recalculation_steps" in state and "itinerary_generation" not in steps:
        steps.append("itinerary_generation")
    summary = _add_recalculated_steps(state, ["itinerary_generation"])
    return {"request": req, "budget_revision_count": state.get("budget_revision_count", 0) + 1, "revision_count": state.get("revision_count", 0) + 1, "revision_history": revisions, "recalculation_steps": steps, **({"modification_summary": summary} if summary else {})}


def revise_itinerary(state: TripState) -> TripUpdate:
    revisions = list(state.get("revision_history", []))
    revisions.append("The independent verifier found a day-count mismatch; regenerated the itinerary against the requested trip duration.")
    summary = _add_recalculated_steps(state, ["itinerary_generation"])
    return {"itinerary_revision_count": state.get("itinerary_revision_count", 0) + 1, "revision_count": state.get("revision_count", 0) + 1, "revision_history": revisions, **({"modification_summary": summary} if summary else {})}


def _add_recalculated_steps(state: TripState, added_steps: list[str]) -> dict | None:
    summary = state.get("modification_summary")
    if not summary:
        return None
    order = ["destination_research", "route_planning", "weather_forecast", "budget_calculation", "itinerary_generation", "verification"]
    steps = set(summary.get("recalculated_steps", [])) | set(added_steps)
    return {**summary, "recalculated_steps": [step for step in order if step in steps]}


def format_response(state: TripState) -> TripUpdate:
    req = state["request"]
    destination = (state.get("destinations") or [{"name": "unavailable"}])[0]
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
            f"Place names, coordinates, available metadata, and links are returned by {provider_name}.",
            "Live place results are returned with source links and are not sent to the Groq model.",
        ])
    elif state.get("data_mode") == "unavailable":
        warnings.append("Destination research is unavailable; the workflow did not substitute mock destinations.")
    else:
        warnings.append("Demo mode: place results are mock examples and do not describe verified businesses or attractions.")
    if state.get("weather", {}).get("status") != "available":
        warnings.append(state.get("weather", {}).get("reason") or "Weather forecast is unavailable.")
    route = state.get("route") or {}
    if route.get("status") == "available":
        warnings.extend([
            "Driving distance and duration are Geoapify road-route estimates; activity time is not included.",
            route.get("date_specific_traffic_reason") or "Date-specific traffic information is unavailable.",
            "Suggested rest breaks are planning reminders and are not included in driving duration.",
        ])
        if route.get("feasibility_status") == "infeasible" and route.get("reason"):
            warnings.append(route["reason"])
    else:
        warnings.append(route.get("reason") or "Live road routing is unavailable; no drive distances or times are verified.")
        if state.get("data_mode") in ("google_places", "openstreetmap", "geoapify"):
            warnings.append("Place-provider results do not establish route distance or driving time.")
    warnings.append("Budget category sources are shown individually; Geoapify does not provide toll, lodging, food, or activity prices.")
    warnings.extend(state.get("failure_messages", []))
    warnings.extend(issue for issue in state.get("issues", []) if issue not in warnings)
    summary = (
        f"Draft {req['duration_days']}-day trip from {req['origin']}; destination research is unavailable."
        if state.get("data_mode") == "unavailable"
        else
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
            "route": route,
            "request_snapshot": {
                **{key: value for key, value in req.items() if not key.startswith("_")},
                "provided_fields": req.get("_provided_fields", []),
            },
            "modification_summary": state.get("modification_summary"),
            "hard_requirements": state.get("hard_requirements", []),
            "preferences": state.get("preferences", []),
            "validation": state.get("validation", {
                "status": "unresolved",
                "constraints": [],
                "revision_history": state.get("revision_history", []),
                "revision_count": state.get("revision_count", 0),
                "call_counts": state.get("call_counts", {}),
            }),
            "warnings": warnings,
            "data_mode": state.get("data_mode", "demo"),
        }
    }
