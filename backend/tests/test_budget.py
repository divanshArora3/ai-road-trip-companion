import pytest
from pydantic import ValidationError

from app.schemas.trip import TripPlanRequest
from app.services.budget import estimate_budget


def test_budget_breakdown_and_shared_costs_are_not_multiplied_by_travelers():
    result = estimate_budget(
        round_trip_km=300,
        mileage_kmpl=15,
        fuel_price_inr_per_litre=100,
        travelers=2,
        duration_days=3,
        rooms=1,
    )
    assert result["fuel_inr"] == 2000
    assert result["tolls_parking_inr"] == 750
    assert result["accommodation_inr"] == 3600
    assert result["food_inr"] == 3900
    assert result["activities_inr"] == 2400
    assert result["total_inr"] == 13915
    assert result["per_person_inr"] == 6957.5
    assert result["categories"]["fuel"]["source"] == "estimate"
    assert "1 room(s)" in result["categories"]["accommodation"]["assumptions"]


def test_user_inputs_and_route_provider_are_labeled():
    result = estimate_budget(
        round_trip_km=100,
        mileage_kmpl=10,
        fuel_price_inr_per_litre=100,
        travelers=1,
        duration_days=1,
        provided_inputs={"fuel_price_inr_per_litre", "food_allowance_inr_per_person_per_day"},
        route_source="geoapify",
    )
    assert result["categories"]["fuel"]["source"] == "provider:geoapify+user_input"
    assert result["categories"]["food"]["source"] == "user_input"
    assert result["categories"]["activities"]["source"] == "estimate"


def test_missing_distance_returns_partial_estimate_and_explains_missing_fuel():
    result = estimate_budget(
        round_trip_km=None,
        mileage_kmpl=15,
        fuel_price_inr_per_litre=100,
        travelers=2,
        duration_days=2,
    )
    assert result["fuel_inr"] is None
    assert result["categories"]["fuel"]["amount_inr"] is None
    assert "unavailable" in result["categories"]["fuel"]["assumptions"]
    assert result["total_inr"] is None
    assert result["remaining_budget_inr"] is None
    assert result["within_budget"] is None


def test_zero_non_distance_cost_inputs_and_zero_distance_are_valid():
    result = estimate_budget(
        round_trip_km=0,
        mileage_kmpl=15,
        fuel_price_inr_per_litre=100,
        travelers=1,
        duration_days=1,
        tolls_parking_inr_per_day=0,
        accommodation_rate_inr_per_room_per_night=0,
        food_allowance_inr_per_person_per_day=0,
        activities_allowance_inr_per_person_per_day=0,
        contingency_percent=0,
    )
    assert result["total_inr"] == 0
    assert result["per_person_inr"] == 0


def test_fixed_contingency_amount_and_currency_rounding():
    result = estimate_budget(
        round_trip_km=1,
        mileage_kmpl=3,
        fuel_price_inr_per_litre=100,
        travelers=1,
        duration_days=1,
        tolls_parking_inr_per_day=0,
        food_allowance_inr_per_person_per_day=0,
        activities_allowance_inr_per_person_per_day=0,
        contingency_amount_inr=10,
    )
    assert result["fuel_inr"] == 33.33
    assert result["contingency_inr"] == 10
    assert result["total_inr"] == 43.33


def test_displayed_rounded_categories_sum_to_displayed_total():
    result = estimate_budget(
        round_trip_km=10,
        mileage_kmpl=3,
        fuel_price_inr_per_litre=100,
        travelers=1,
        duration_days=1,
        tolls_parking_inr_per_day=0.1,
        food_allowance_inr_per_person_per_day=0.2,
        activities_allowance_inr_per_person_per_day=0.3,
        contingency_percent=10,
    )
    category_total = sum(item["amount_inr"] for item in result["categories"].values())
    assert category_total == result["total_inr"]
    assert "rounded to ₹0.01" in result["assumptions"][0]


def test_invalid_numeric_inputs_are_rejected():
    with pytest.raises(ValueError):
        estimate_budget(round_trip_km=100, mileage_kmpl=0, fuel_price_inr_per_litre=10, travelers=1, duration_days=1)
    with pytest.raises(ValueError):
        estimate_budget(round_trip_km=-1, mileage_kmpl=10, fuel_price_inr_per_litre=10, travelers=1, duration_days=1)
    with pytest.raises(ValueError):
        estimate_budget(round_trip_km=1, mileage_kmpl=10, fuel_price_inr_per_litre=10, travelers=1, duration_days=1, rooms=0)


def test_schema_rejects_invalid_units_and_conflicting_contingency():
    with pytest.raises(ValidationError):
        TripPlanRequest(origin="AB", start_date="2026-11-01", duration_days=1, travelers=1,
                        budget_inr=10, interests=["food"], max_driving_hours_per_day=2,
                        vehicle_mileage_kmpl=0, fuel_price_inr_per_litre=10)
    with pytest.raises(ValidationError):
        TripPlanRequest(origin="AB", start_date="2026-11-01", duration_days=1, travelers=1,
                        budget_inr=10, interests=["food"], max_driving_hours_per_day=2,
                        vehicle_mileage_kmpl=10, fuel_price_inr_per_litre=10,
                        contingency_amount_inr=20, contingency_percent=5)
