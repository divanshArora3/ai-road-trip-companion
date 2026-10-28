from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db import get_engine
from app.models import BudgetItem, Destination, ItineraryDay, PlanRevision, Trip


def _as_date(value: Any) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value))


def _json_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _json_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_value(item) for item in value]
    return value


def _destination_rows(plan: dict) -> list[Destination]:
    rows = []
    for position, item in enumerate(plan.get("destinations", [])):
        base_keys = {"provider", "provider_id", "name", "latitude", "longitude", "source_url", "retrieved_at"}
        rows.append(Destination(
            position=position,
            name=item["name"],
            provider=item.get("provider", "unknown"),
            provider_id=item.get("provider_id"),
            latitude=item.get("latitude"),
            longitude=item.get("longitude"),
            source_url=item.get("source_url"),
            retrieved_at=item.get("retrieved_at"),
            metadata_json={key: value for key, value in item.items() if key not in base_keys},
        ))
    return rows


def _itinerary_rows(plan: dict) -> list[ItineraryDay]:
    rows = []
    for day in plan.get("itinerary", []):
        rows.append(ItineraryDay(
            day_number=day["day"],
            title=day["title"],
            activities=day.get("stops", []),
            route_legs=day.get("route_legs", []),
            schedule_details={key: value for key, value in day.items() if key not in {"day", "title", "stops", "route_legs"}},
        ))
    return rows


def _budget_rows(plan: dict) -> list[BudgetItem]:
    rows = []
    categories = plan.get("expenses", {}).get("categories", {})
    request = plan.get("request_snapshot", {})
    travelers = int(plan.get("travelers", request.get("travelers", 1)))
    days = int(plan.get("duration_days", request.get("duration_days", 1)))
    nights = max(days - 1, 0)
    rooms = int(request.get("rooms") or (travelers + 1) // 2)
    route = plan.get("route", {})
    distance_km = (route.get("total_distance_meters") / 1000) if route.get("total_distance_meters") is not None else None
    mileage = request.get("vehicle_mileage_kmpl")
    units = {
        "fuel": (distance_km / mileage if distance_km is not None and mileage else 1, "litre", request.get("fuel_price_inr_per_litre")),
        "tolls_parking": (days, "day", request.get("tolls_parking_inr_per_day")),
        "accommodation": (rooms * nights, "room-night", request.get("accommodation_rate_inr_per_room_per_night")),
        "food": (travelers * days, "person-day", request.get("food_allowance_inr_per_person_per_day")),
        "activities": (travelers * days, "person-day", request.get("activities_allowance_inr_per_person_per_day")),
        "contingency": (request.get("contingency_percent", 0), "percent-of-subtotal", None),
    }
    for category, item in categories.items():
        amount = item.get("amount_inr")
        source = item.get("source", "estimate")
        if amount is None:
            status = "unavailable"
        elif source.startswith("provider:") and "+user_input" in source:
            status = "mixed_sources"
        elif source.startswith("provider:"):
            status = "provider_sourced"
        elif source == "user_input" or "+user_input" in source:
            status = "user_input"
        else:
            status = "estimate"
        quantity, unit, unit_price = units.get(category, (1, "trip-total", amount))
        if category == "contingency" and request.get("contingency_amount_inr") is not None:
            quantity, unit, unit_price = 1, "fixed-amount", request["contingency_amount_inr"]
        rows.append(BudgetItem(
            category=category,
            amount_inr=amount,
            quantity=quantity,
            unit=unit,
            unit_price_inr=unit_price,
            source=source,
            estimate_status=status,
            assumptions=item.get("assumptions", ""),
        ))
    return rows


def save_trip(plan: dict[str, Any], *, trip_id: str | None = None) -> dict[str, Any]:
    """Create or atomically replace a plan and its normalized child rows."""
    identity = trip_id or plan.get("trip_id") or str(uuid4())
    stored = _json_value({**plan, "trip_id": identity})
    request = stored["request_snapshot"]
    verification = stored.get("validation", {})
    engine = get_engine()
    with Session(engine) as session, session.begin():
        trip = session.get(Trip, identity)
        if trip is None:
            trip = Trip(trip_id=identity)
            session.add(trip)
        else:
            previous_revision = session.scalar(
                select(PlanRevision.revision_number)
                .where(PlanRevision.trip_id == identity)
                .order_by(PlanRevision.revision_number.desc())
                .limit(1)
            ) or 0
            summary = stored.get("modification_summary") or {}
            changes = summary.get("changes") or verification.get("revision_history", [])
            session.add(PlanRevision(
                trip_id=identity,
                revision_number=previous_revision + 1,
                schema_version=1,
                previous_plan=trip.plan_json,
                changes=changes,
                verification_result=verification,
            ))
            session.execute(delete(Destination).where(Destination.trip_id == identity))
            session.execute(delete(ItineraryDay).where(ItineraryDay.trip_id == identity))
            session.execute(delete(BudgetItem).where(BudgetItem.trip_id == identity))

        trip.schema_version = 1
        trip.origin = stored["origin"]
        trip.end_location = request.get("end_location")
        trip.start_date = _as_date(stored["start_date"])
        trip.duration_days = stored["duration_days"]
        trip.travelers = stored["travelers"]
        trip.budget_inr = stored["budget_inr"]
        trip.preferences = stored.get("preferences", request.get("interests", []))
        trip.constraints = {
            "mandatory_stops": request.get("mandatory_stops", []),
            "max_driving_hours_per_day": request.get("max_driving_hours_per_day"),
            "vehicle_mileage_kmpl": request.get("vehicle_mileage_kmpl"),
        }
        trip.request_snapshot = request
        trip.plan_json = stored
        session.flush()
        trip.destinations.extend(_destination_rows(stored))
        trip.itinerary_days.extend(_itinerary_rows(stored))
        trip.budget_items.extend(_budget_rows(stored))
    return stored


def get_trip(trip_id: str) -> dict[str, Any] | None:
    with Session(get_engine()) as session:
        return session.scalar(select(Trip.plan_json).where(Trip.trip_id == trip_id))


def get_trip_revisions(trip_id: str) -> list[dict[str, Any]] | None:
    with Session(get_engine()) as session:
        exists = session.scalar(select(Trip.trip_id).where(Trip.trip_id == trip_id))
        if exists is None:
            return None
        revisions = session.scalars(
            select(PlanRevision)
            .where(PlanRevision.trip_id == trip_id)
            .order_by(PlanRevision.revision_number)
        ).all()
        return [{
            "revision_number": row.revision_number,
            "schema_version": row.schema_version,
            "previous_plan": _json_value(row.previous_plan),
            "changes": row.changes,
            "verification_result": _json_value(row.verification_result),
            "created_at": row.created_at.isoformat() if row.created_at else None,
        } for row in revisions]
