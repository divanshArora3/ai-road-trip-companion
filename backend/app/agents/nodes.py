from datetime import date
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


def validate_request(state: dict) -> dict:
    req = state["request"]
    issues = list(state.get("issues", []))
    if date.fromisoformat(req["start_date"]) < date.today():
        issues.append("The selected start date is in the past.")
    return {"issues": issues}


def research_destinations(state: dict) -> dict:
    req = state["request"]
    interests = {interest.lower() for interest in req["interests"]}
    ranked = []
    for destination in DEMO_DESTINATIONS:
        tags = {tag.lower() for tag in destination["tags"]}
        score = len(interests.intersection(tags))
        ranked.append({**destination, "match_score": score})
    ranked.sort(key=lambda item: item["match_score"], reverse=True)
    return {"destinations": ranked}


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
    days = []
    for day_number in range(1, req["duration_days"] + 1):
        if day_number == 1:
            stops = [
                {
                    "name": selected["name"],
                    "reason": selected["reason"],
                    "estimated_drive_hours_from_previous": selected["one_way_drive_hours"],
                    "estimated_cost_inr": round(state["expenses"]["activities_inr"] / req["duration_days"], 2),
                    "data_status": "illustrative_demo_data",
                }
            ]
            title = f"Travel to {selected['name']} and explore"
            drive_hours = selected["one_way_drive_hours"]
        elif day_number == req["duration_days"]:
            stops = [
                {
                    "name": f"Return to {req['origin']}",
                    "reason": "Return journey; route is not live-verified in demo mode.",
                    "estimated_drive_hours_from_previous": selected["one_way_drive_hours"],
                    "estimated_cost_inr": 0,
                    "data_status": "illustrative_demo_data",
                }
            ]
            title = f"Return to {req['origin']}"
            drive_hours = selected["one_way_drive_hours"]
        else:
            stops = [
                {
                    "name": f"{selected['name']} local exploration",
                    "reason": "Flexible day for activities matching the selected interests.",
                    "estimated_drive_hours_from_previous": 0.5,
                    "estimated_cost_inr": round(state["expenses"]["activities_inr"] / req["duration_days"], 2),
                    "data_status": "illustrative_demo_data",
                }
            ]
            title = f"Explore {selected['name']}"
            drive_hours = 0.5
        days.append({
            "day": day_number,
            "title": title,
            "stops": stops,
            "estimated_driving_hours": drive_hours,
        })
    return {"itinerary": days}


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
        "Demo mode: destinations, distances, drive times, and cost assumptions are illustrative, not live-verified.",
        "No live weather, traffic, opening hours, accommodation prices, or booking availability has been checked.",
    ]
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
            "data_mode": "demo",
        }
    }
