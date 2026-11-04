from datetime import date, datetime
from typing import Any, Annotated
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator
from app.services.places import PlaceResult
from app.services.routes import RoutePlan, RouteLeg
from app.services.weather import WeatherResult


class ConstraintFinding(BaseModel):
    code: str
    category: Literal["hard", "preference", "information"]
    status: Literal["passed", "failed", "unverified", "advisory"]
    message: str
    action: str | None = None


class PlanValidation(BaseModel):
    status: Literal["passed", "revised", "unresolved"]
    constraints: list[ConstraintFinding]
    revision_history: list[str]
    revision_count: int = 0
    call_counts: dict[str, int]


class TripPlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    origin: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
    end_location: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)] | None = None
    mandatory_stops: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]] = Field(default_factory=list, max_length=10)
    start_date: date
    duration_days: int = Field(ge=1, le=14)
    travelers: int = Field(ge=1, le=20)
    budget_inr: float = Field(gt=0, le=10_000_000)
    interests: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]] = Field(min_length=1, max_length=12)
    max_driving_hours_per_day: float = Field(gt=0, le=12)
    vehicle_mileage_kmpl: float = Field(default=15, gt=1, le=100)
    fuel_price_inr_per_litre: float = Field(default=105, gt=0, le=1000)
    rooms: int | None = Field(default=None, ge=1, le=20)
    accommodation_rate_inr_per_room_per_night: float = Field(default=1800, ge=0, le=1_000_000)
    tolls_parking_inr_per_day: float = Field(default=250, ge=0, le=100_000)
    food_allowance_inr_per_person_per_day: float = Field(default=650, ge=0, le=100_000)
    activities_allowance_inr_per_person_per_day: float = Field(default=400, ge=0, le=100_000)
    contingency_percent: float = Field(default=10, ge=0, le=100)
    contingency_amount_inr: float | None = Field(default=None, ge=0, le=10_000_000)

    @model_validator(mode="after")
    def validate_contingency(self):
        if self.contingency_amount_inr is not None and "contingency_percent" in self.model_fields_set:
            raise ValueError("Set either contingency_percent or contingency_amount_inr, not both.")
        return self

    @field_validator("interests")
    @classmethod
    def clean_interests(cls, values: list[str]) -> list[str]:
        cleaned = [v.strip() for v in values if v.strip()]
        if not cleaned:
            raise ValueError("Provide at least one non-empty interest.")
        return cleaned

    @field_validator("mandatory_stops")
    @classmethod
    def clean_mandatory_stops(cls, values: list[str]) -> list[str]:
        cleaned = [value.strip() for value in values if value.strip()]
        if any(len(value) > 120 for value in cleaned):
            raise ValueError("Mandatory stop names must be 120 characters or fewer.")
        if len({value.casefold() for value in cleaned}) != len(cleaned):
            raise ValueError("Mandatory stops must be unique.")
        return cleaned


class ExpenseBreakdown(BaseModel):
    fuel_inr: float | None
    tolls_parking_inr: float
    accommodation_inr: float
    food_inr: float
    activities_inr: float
    contingency_inr: float | None
    total_inr: float | None
    per_person_inr: float | None = None
    remaining_budget_inr: float | None = None
    within_budget: bool | None
    estimate_status: str = "illustrative_estimate"
    categories: dict[str, dict]
    currency: str = "INR"
    assumptions: list[str] = Field(default_factory=list)


class ItineraryStop(BaseModel):
    name: str
    reason: str
    estimated_drive_hours_from_previous: float | None
    estimated_cost_inr: float | None
    data_status: str = "illustrative_demo_data"
    mandatory: bool = False


class ItineraryDay(BaseModel):
    day: int
    title: str
    stops: list[ItineraryStop]
    estimated_driving_hours: float | None
    driving_distance_km: float | None = None
    route_legs: list[RouteLeg] = Field(default_factory=list)
    within_max_driving_time: bool | None = None
    suggested_rest_break_count: int = 0
    suggested_rest_break_minutes: int = 0
    activity_duration_hours: None = None
    activity_time_status: str = "not_estimated"


class TripPlanResponse(BaseModel):
    trip_id: str
    summary: str
    origin: str
    start_date: date
    duration_days: int
    travelers: int
    budget_inr: float
    expenses: ExpenseBreakdown
    itinerary: list[ItineraryDay]
    warnings: list[str]
    hard_requirements: list[str] = Field(default_factory=list)
    preferences: list[str] = Field(default_factory=list)
    destinations: list[PlaceResult]
    weather: WeatherResult
    route: RoutePlan
    validation: PlanValidation
    request_snapshot: dict[str, Any]
    modification_summary: dict[str, Any] | None = None
    data_mode: str = "demo"


class TripModificationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trip_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=64)]
    modification: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)]


class TripModificationResult(BaseModel):
    clarification_required: bool
    clarification_question: str | None = None
    trip: TripPlanResponse | None = None
    changes: list[str] = Field(default_factory=list)
    recalculated_steps: list[str] = Field(default_factory=list)


class PlanRevisionRecord(BaseModel):
    revision_number: int
    schema_version: int
    previous_plan: dict[str, Any]
    changes: list[str]
    verification_result: dict[str, Any]
    created_at: datetime | None = None
