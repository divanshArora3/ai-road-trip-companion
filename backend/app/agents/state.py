from typing import Any, Literal, TypedDict


class CallCounts(TypedDict, total=False):
    provider_operations: int
    model_calls: int
    route_plans: int


class ConstraintFinding(TypedDict):
    code: str
    category: Literal["hard", "preference", "information"]
    status: Literal["passed", "failed", "unverified", "advisory"]
    message: str
    action: str | None


class PlanValidation(TypedDict):
    status: Literal["passed", "revised", "unresolved"]
    constraints: list[ConstraintFinding]
    revision_history: list[str]
    revision_count: int
    call_counts: CallCounts


class TripRequestData(TypedDict, total=False):
    origin: str
    end_location: str | None
    mandatory_stops: list[str]
    start_date: str
    duration_days: int
    travelers: int
    budget_inr: float
    interests: list[str]
    max_driving_hours_per_day: float
    vehicle_mileage_kmpl: float
    fuel_price_inr_per_litre: float
    rooms: int | None
    accommodation_rate_inr_per_room_per_night: float
    tolls_parking_inr_per_day: float
    food_allowance_inr_per_person_per_day: float
    activities_allowance_inr_per_person_per_day: float
    contingency_percent: float
    contingency_amount_inr: float | None
    _provided_fields: list[str]


class TripState(TypedDict, total=False):
    request: TripRequestData
    hard_requirements: list[str]
    preferences: list[str]
    destinations: list[dict[str, Any]]
    expenses: dict[str, Any]
    itinerary: list[dict[str, Any]]
    issues: list[str]
    response: dict[str, Any]
    data_mode: str
    weather: dict[str, Any]
    route: dict[str, Any]
    validation: PlanValidation
    revision_history: list[str]
    revision_count: int
    route_revision_count: int
    budget_revision_count: int
    itinerary_revision_count: int
    route_revision_mode: Literal["normal", "mandatory_only"]
    verification_decision: Literal["revise_route", "revise_budget", "revise_itinerary", "finish"]
    call_counts: CallCounts
    failure_messages: list[str]
    recalculation_steps: list[str]
    modification_summary: dict[str, Any]
    existing_destinations: list[dict[str, Any]]
    exclude_destination_names: list[str]
    destination_replacement_index: int
    research_query_hint: str
    weather_alternative_day: int


class TripUpdate(TypedDict, total=False):
    request: TripRequestData
    hard_requirements: list[str]
    preferences: list[str]
    destinations: list[dict[str, Any]]
    expenses: dict[str, Any]
    itinerary: list[dict[str, Any]]
    issues: list[str]
    response: dict[str, Any]
    data_mode: str
    weather: dict[str, Any]
    route: dict[str, Any]
    validation: PlanValidation
    revision_history: list[str]
    revision_count: int
    route_revision_count: int
    budget_revision_count: int
    itinerary_revision_count: int
    route_revision_mode: Literal["normal", "mandatory_only"]
    verification_decision: Literal["revise_route", "revise_budget", "revise_itinerary", "finish"]
    call_counts: CallCounts
    failure_messages: list[str]
    recalculation_steps: list[str]
    modification_summary: dict[str, Any]
    existing_destinations: list[dict[str, Any]]
    exclude_destination_names: list[str]
    destination_replacement_index: int
    research_query_hint: str
    weather_alternative_day: int
