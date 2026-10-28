import re
from typing import Literal

from pydantic import BaseModel, Field


class ModificationPlan(BaseModel):
    budget_inr: float | None = Field(default=None, gt=0, le=10_000_000)
    max_driving_hours_per_day: float | None = Field(default=None, gt=0, le=12)
    add_interests: list[str] = Field(default_factory=list, max_length=5)
    replace_destination_index: int | None = Field(default=None, ge=0, le=9)
    replacement_hint: str | None = None
    research_query_hint: str | None = None
    weather_alternative_day: int | None = Field(default=None, ge=1, le=14)
    recalculation_steps: list[Literal["destination_research", "route_planning", "weather_forecast", "budget_calculation", "itinerary_generation", "verification"]] = Field(default_factory=list)
    changes: list[str] = Field(default_factory=list)
    clarification_required: bool = False
    clarification_question: str | None = None


_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12,
}
_STEP_ORDER = ["destination_research", "route_planning", "weather_forecast", "budget_calculation", "itinerary_generation", "verification"]


def _number(value: str) -> float | None:
    cleaned = value.strip().lower().replace(",", "")
    if cleaned in _NUMBER_WORDS:
        return float(_NUMBER_WORDS[cleaned])
    try:
        return float(cleaned)
    except ValueError:
        return None


def parse_modification(text: str, *, duration_days: int, destination_count: int) -> ModificationPlan:
    """Parse supported trip edits deterministically; never infer amounts or constraints."""
    lowered = text.casefold()
    changes: dict = {}
    descriptions: list[str] = []
    clarification = None

    budget_match = re.search(r"\b(?:budget|spending limit|spend limit)\b[^\d₹]{0,50}(?:₹|rs\.?\s*|inr\s*)?([\d][\d,]*(?:\.\d+)?)", text, re.I)
    rupee_matches = re.findall(r"(?:₹|\brs\.?\s*|\binr\s*)([\d][\d,]*(?:\.\d+)?)", text, re.I)
    if budget_match:
        value = _number(budget_match.group(1))
        if value is not None:
            changes["budget_inr"] = value
            descriptions.append(f"Set the trip budget to ₹{value:g}.")
            min_match = re.search(r"\b(?:at least|minimum|min)\s*(?:(?:budget|spend|amount)\s*)?(?:of\s*)?(?:₹|rs\.?\s*|inr\s*)?([\d][\d,]*(?:\.\d+)?)", text, re.I)
            if min_match and _number(min_match.group(1)) and _number(min_match.group(1)) > value:
                clarification = "The request gives a budget ceiling and a higher minimum. Which budget should I use?"
    elif rupee_matches and re.search(r"\bbudget\b", lowered):
        changes["budget_inr"] = _number(rupee_matches[-1])
        descriptions.append(f"Set the trip budget to ₹{changes['budget_inr']:g}.")

    driving_match = re.search(
        r"(?:no more than|not more than|at most|avoid driving more than|driving more than|limit(?: daily)? driving(?: to)?|max(?:imum)?(?: driving(?: time| hours?)?(?: per day)?)?|driving limit(?: to)?)\s*(?:to\s+)?(\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s*(?:hours?|hrs?)",
        lowered,
    )
    if driving_match:
        value = _number(driving_match.group(1))
        changes["max_driving_hours_per_day"] = value
        descriptions.append(f"Set the maximum daily driving time to {value:g} hours.")
        minimum_drive = re.search(r"\b(?:at least|minimum|min)\s*(\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s*(?:hours?|hrs?)", lowered)
        if minimum_drive and (_number(minimum_drive.group(1)) or 0) > value:
            clarification = "The request sets a maximum driving limit and a higher minimum. Which limit should I use?"

    if re.search(r"\b(?:add|more|increase|include|focus on|prefer)\b.{0,35}\bphotograph(?:y|ic)\b|\bphotograph(?:y|ic)\b.{0,25}\b(?:more|spots|places)\b", lowered):
        changes["add_interests"] = ["photography"]
        changes["research_query_hint"] = "additional photography spots"
        descriptions.append("Added photography as a destination preference.")

    if re.search(r"\b(?:replace|swap)\s+(?:the\s+)?(?:second|2nd)\s+(?:destination|stop)\b", lowered):
        if destination_count < 2:
            clarification = "This trip has fewer than two destinations. Which destination would you like to replace?"
        else:
            changes["replace_destination_index"] = 1
            changes["replacement_hint"] = "nearby alternative"
            descriptions.append("Find a nearby alternative for the second destination.")

    rain_requested = bool(re.search(r"\b(?:rain|rainy|raining|showers?)\b", lowered))
    day_match = re.search(r"\bday\s+(\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\b", lowered)
    if rain_requested and day_match and re.search(r"\b(?:alternative|backup|instead|if|may|might|could)\b", lowered):
        day = int(_number(day_match.group(1)) or 0)
        if day > duration_days:
            clarification = f"This trip has {duration_days} day(s). Which trip day should get the rain alternative?"
        else:
            changes["weather_alternative_day"] = day
            descriptions.append(f"Add a rain contingency to day {day}.")

    if not changes and clarification is None:
        clarification = "I couldn't identify a specific trip change. Please state the new budget, daily driving limit, preference, destination to replace, or day needing a weather alternative."

    steps: set[str] = {"verification"}
    if "budget_inr" in changes:
        steps.add("budget_calculation")
    if "max_driving_hours_per_day" in changes:
        steps.update(("route_planning", "budget_calculation", "itinerary_generation"))
    if "add_interests" in changes or "replace_destination_index" in changes:
        steps.update(("destination_research", "route_planning", "weather_forecast", "budget_calculation", "itinerary_generation"))
    if "weather_alternative_day" in changes:
        steps.update(("weather_forecast", "itinerary_generation"))

    if "replace_destination_index" in changes and not any(word in lowered for word in ("nearby", "another option", "alternative")):
        clarification = clarification or "Which nearby alternative should replace the second destination? Please name a place or confirm that I should choose from researched alternatives."

    if clarification:
        return ModificationPlan(clarification_required=True, clarification_question=clarification)
    try:
        plan = ModificationPlan(**changes, recalculation_steps=[step for step in _STEP_ORDER if step in steps], changes=descriptions)
    except Exception:
        return ModificationPlan(
            clarification_required=True,
            clarification_question="That change conflicts with the supported trip limits. Provide a positive budget and a daily driving limit of 12 hours or less.",
        )
    if plan.weather_alternative_day and plan.weather_alternative_day > duration_days:
        return ModificationPlan(clarification_required=True, clarification_question=f"This trip has {duration_days} day(s). Which trip day should get the rain alternative?")
    return plan
