from datetime import date
from pydantic import BaseModel, Field, field_validator
from app.services.places import PlaceResult
from app.services.weather import WeatherResult


class TripPlanRequest(BaseModel):
    origin: str = Field(min_length=2, max_length=120)
    start_date: date
    duration_days: int = Field(ge=1, le=14)
    travelers: int = Field(ge=1, le=20)
    budget_inr: float = Field(gt=0, le=10_000_000)
    interests: list[str] = Field(min_length=1, max_length=12)
    max_driving_hours_per_day: float = Field(gt=0, le=12)
    vehicle_mileage_kmpl: float = Field(default=15, gt=1, le=100)
    fuel_price_inr_per_litre: float = Field(default=105, gt=0, le=1000)

    @field_validator("interests")
    @classmethod
    def clean_interests(cls, values: list[str]) -> list[str]:
        cleaned = [v.strip() for v in values if v.strip()]
        if not cleaned:
            raise ValueError("Provide at least one non-empty interest.")
        return cleaned


class ExpenseBreakdown(BaseModel):
    fuel_inr: float | None
    tolls_parking_inr: float
    accommodation_inr: float
    food_inr: float
    activities_inr: float
    contingency_inr: float | None
    total_inr: float | None
    within_budget: bool | None
    estimate_status: str = "illustrative_estimate"


class ItineraryStop(BaseModel):
    name: str
    reason: str
    estimated_drive_hours_from_previous: float | None
    estimated_cost_inr: float | None
    data_status: str = "illustrative_demo_data"


class ItineraryDay(BaseModel):
    day: int
    title: str
    stops: list[ItineraryStop]
    estimated_driving_hours: float | None


class TripPlanResponse(BaseModel):
    summary: str
    origin: str
    start_date: date
    duration_days: int
    travelers: int
    budget_inr: float
    expenses: ExpenseBreakdown
    itinerary: list[ItineraryDay]
    warnings: list[str]
    destinations: list[PlaceResult]
    weather: WeatherResult
    data_mode: str = "demo"
