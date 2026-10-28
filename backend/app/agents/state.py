from typing import TypedDict, Any


class TripState(TypedDict, total=False):
    request: dict[str, Any]
    destinations: list[dict[str, Any]]
    expenses: dict[str, Any]
    itinerary: list[dict[str, Any]]
    issues: list[str]
    response: dict[str, Any]
    data_mode: str
    weather: dict[str, Any]
    route: dict[str, Any]
