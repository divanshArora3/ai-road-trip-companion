from math import ceil, isfinite


def _money(value: float) -> float:
    return round(value + 1e-9, 2)


def _line(amount: float | None, *, source: str, assumptions: str) -> dict:
    return {
        "amount_inr": _money(amount) if amount is not None else None,
        "source": source,
        "assumptions": assumptions,
    }


def estimate_budget(
    *,
    round_trip_km: float | None,
    mileage_kmpl: float,
    fuel_price_inr_per_litre: float,
    travelers: int,
    duration_days: int,
    rooms: int | None = None,
    accommodation_rate_inr_per_room_per_night: float = 1800,
    tolls_parking_inr_per_day: float = 250,
    food_allowance_inr_per_person_per_day: float = 650,
    activities_allowance_inr_per_person_per_day: float = 400,
    contingency_percent: float = 10,
    contingency_amount_inr: float | None = None,
    provided_inputs: set[str] | None = None,
    route_source: str | None = None,
) -> dict:
    """Calculate a deterministic estimate; unknown route distance keeps total unknown."""
    provided = provided_inputs or set()
    values = {
        "mileage_kmpl": mileage_kmpl,
        "fuel_price_inr_per_litre": fuel_price_inr_per_litre,
        "accommodation_rate_inr_per_room_per_night": accommodation_rate_inr_per_room_per_night,
        "tolls_parking_inr_per_day": tolls_parking_inr_per_day,
        "food_allowance_inr_per_person_per_day": food_allowance_inr_per_person_per_day,
        "activities_allowance_inr_per_person_per_day": activities_allowance_inr_per_person_per_day,
        "contingency_percent": contingency_percent,
    }
    if any(not isfinite(float(value)) or float(value) < 0 for value in values.values()):
        raise ValueError("Budget inputs must be finite and non-negative.")
    if mileage_kmpl <= 0 or travelers < 1 or duration_days < 1:
        raise ValueError("Mileage, traveler count, and trip duration must be positive.")
    if round_trip_km is not None and (not isfinite(round_trip_km) or round_trip_km < 0):
        raise ValueError("Route distance must be finite and non-negative.")
    if rooms is not None and rooms < 1:
        raise ValueError("Room count must be at least one.")
    if contingency_amount_inr is not None and (not isfinite(contingency_amount_inr) or contingency_amount_inr < 0):
        raise ValueError("Contingency amount must be finite and non-negative.")

    rooms_used = rooms if rooms is not None else ceil(travelers / 2)
    nights = max(duration_days - 1, 0)
    fuel = (round_trip_km / mileage_kmpl) * fuel_price_inr_per_litre if round_trip_km is not None else None
    tolls = tolls_parking_inr_per_day * duration_days
    accommodation = accommodation_rate_inr_per_room_per_night * rooms_used * nights
    food = food_allowance_inr_per_person_per_day * travelers * duration_days
    activities = activities_allowance_inr_per_person_per_day * travelers * duration_days
    rounded_categories = [
        _money(value) for value in (fuel, tolls, accommodation, food, activities)
        if value is not None
    ]
    known_subtotal = sum(rounded_categories)
    contingency = contingency_amount_inr if contingency_amount_inr is not None else known_subtotal * contingency_percent / 100
    total = known_subtotal + _money(contingency) if fuel is not None else None

    def source(field: str, fallback: str = "estimate") -> str:
        return "user_input" if field in provided else fallback

    fuel_sources = [f"provider:{route_source}" if route_source else "estimate"]
    fuel_sources.append(source("fuel_price_inr_per_litre"))
    fuel_source = "+".join(dict.fromkeys(fuel_sources))
    categories = {
        "fuel": _line(fuel, source=fuel_source, assumptions=(
            f"{round_trip_km:g} km ÷ {mileage_kmpl:g} km/l × ₹{fuel_price_inr_per_litre:g}/l; route distance from {route_source}."
            if fuel is not None and route_source else
            f"{round_trip_km:g} km ÷ {mileage_kmpl:g} km/l × ₹{fuel_price_inr_per_litre:g}/l; distance is an illustrative route estimate."
            if fuel is not None else "Route distance unavailable, so fuel cost cannot be calculated."
        )),
        "tolls_parking": _line(tolls, source=source("tolls_parking_inr_per_day"), assumptions=f"₹{tolls_parking_inr_per_day:g}/day × {duration_days} days; no provider toll or parking prices supplied."),
        "accommodation": _line(accommodation, source=source("accommodation_rate_inr_per_room_per_night"), assumptions=f"₹{accommodation_rate_inr_per_room_per_night:g}/room/night × {rooms_used} room(s) × {nights} night(s); {travelers} travelers, {rooms_used} room(s) assumed/entered."),
        "food": _line(food, source=source("food_allowance_inr_per_person_per_day"), assumptions=f"₹{food_allowance_inr_per_person_per_day:g}/person/day × {travelers} travelers × {duration_days} days."),
        "activities": _line(activities, source=source("activities_allowance_inr_per_person_per_day"), assumptions=f"₹{activities_allowance_inr_per_person_per_day:g}/person/day × {travelers} travelers × {duration_days} days; no attraction prices supplied."),
        "contingency": _line(contingency, source=source("contingency_amount_inr" if contingency_amount_inr is not None else "contingency_percent"), assumptions=(f"Fixed ₹{contingency_amount_inr:g} amount." if contingency_amount_inr is not None else f"{contingency_percent:g}% × known category subtotal ₹{known_subtotal:.2f}.")),
    }
    return {
        "fuel_inr": _money(fuel) if fuel is not None else None,
        "tolls_parking_inr": _money(tolls),
        "accommodation_inr": _money(accommodation),
        "food_inr": _money(food),
        "activities_inr": _money(activities),
        "contingency_inr": _money(contingency) if fuel is not None else None,
        "total_inr": _money(total) if total is not None else None,
        "per_person_inr": _money(total / travelers) if total is not None else None,
        "remaining_budget_inr": None,
        "within_budget": None,
        "estimate_status": "complete_estimate" if total is not None else "partial_estimate",
        "categories": categories,
        "currency": "INR",
        "assumptions": [f"Shared vehicle, toll/parking, and lodging costs are counted once, not multiplied by travelers; {rooms_used} room(s) used. Category amounts and totals are rounded to ₹0.01 before summing."],
    }
