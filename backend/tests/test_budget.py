from app.services.budget import estimate_budget


def test_budget_is_non_negative_and_has_total():
    result = estimate_budget(
        round_trip_km=300,
        mileage_kmpl=15,
        fuel_price_inr_per_litre=100,
        travelers=2,
        duration_days=3,
    )
    assert result["total_inr"] > 0
    assert result["fuel_inr"] == 2000
    assert result["total_inr"] == sum(
        result[key] for key in [
            "fuel_inr", "tolls_parking_inr", "accommodation_inr",
            "food_inr", "activities_inr", "contingency_inr"
        ]
    )
