from math import ceil


def estimate_budget(
    *,
    round_trip_km: float | None,
    mileage_kmpl: float,
    fuel_price_inr_per_litre: float,
    travelers: int,
    duration_days: int,
) -> dict:
    """Deterministic illustrative costs; fuel and total remain unknown without a route distance."""
    fuel = round((round_trip_km / mileage_kmpl) * fuel_price_inr_per_litre, 2) if round_trip_km is not None else None
    tolls_parking = round(250 * duration_days, 2)
    accommodation = round(1800 * max(duration_days - 1, 0), 2)
    food = round(650 * travelers * duration_days, 2)
    activities = round(400 * travelers * duration_days, 2)
    subtotal = fuel + tolls_parking + accommodation + food + activities if fuel is not None else None
    contingency = round(subtotal * 0.10, 2) if subtotal is not None else None
    total = round(subtotal + contingency, 2) if subtotal is not None else None
    return {
        "fuel_inr": fuel,
        "tolls_parking_inr": tolls_parking,
        "accommodation_inr": accommodation,
        "food_inr": food,
        "activities_inr": activities,
        "contingency_inr": contingency,
        "total_inr": total,
    }
