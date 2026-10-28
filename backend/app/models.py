from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import JSON

from app.db import Base


class Trip(Base):
    __tablename__ = "trips"

    trip_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    origin: Mapped[str] = mapped_column(String(120), nullable=False)
    end_location: Mapped[str | None] = mapped_column(String(120))
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    duration_days: Mapped[int] = mapped_column(Integer, nullable=False)
    travelers: Mapped[int] = mapped_column(Integer, nullable=False)
    budget_inr: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    preferences: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    constraints: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    request_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    plan_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

    destinations: Mapped[list["Destination"]] = relationship(back_populates="trip", cascade="all, delete-orphan", order_by="Destination.position")
    itinerary_days: Mapped[list["ItineraryDay"]] = relationship(back_populates="trip", cascade="all, delete-orphan", order_by="ItineraryDay.day_number")
    budget_items: Mapped[list["BudgetItem"]] = relationship(back_populates="trip", cascade="all, delete-orphan", order_by="BudgetItem.category")
    revisions: Mapped[list["PlanRevision"]] = relationship(back_populates="trip", cascade="all, delete-orphan", order_by="PlanRevision.revision_number")


class Destination(Base):
    __tablename__ = "destinations"
    __table_args__ = (UniqueConstraint("trip_id", "position", name="uq_destination_trip_position"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trip_id: Mapped[str] = mapped_column(ForeignKey("trips.trip_id", ondelete="CASCADE"), nullable=False, index=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(240), nullable=False)
    provider: Mapped[str] = mapped_column(String(80), nullable=False)
    provider_id: Mapped[str | None] = mapped_column(String(240))
    latitude: Mapped[float | None] = mapped_column(Numeric(10, 7))
    longitude: Mapped[float | None] = mapped_column(Numeric(10, 7))
    source_url: Mapped[str | None] = mapped_column(Text)
    retrieved_at: Mapped[str | None] = mapped_column(String(64))
    metadata_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)

    trip: Mapped[Trip] = relationship(back_populates="destinations")


class ItineraryDay(Base):
    __tablename__ = "itinerary_days"
    __table_args__ = (UniqueConstraint("trip_id", "day_number", name="uq_itinerary_trip_day"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trip_id: Mapped[str] = mapped_column(ForeignKey("trips.trip_id", ondelete="CASCADE"), nullable=False, index=True)
    day_number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    activities: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    route_legs: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    schedule_details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)

    trip: Mapped[Trip] = relationship(back_populates="itinerary_days")


class BudgetItem(Base):
    __tablename__ = "budget_items"
    __table_args__ = (UniqueConstraint("trip_id", "category", name="uq_budget_trip_category"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trip_id: Mapped[str] = mapped_column(ForeignKey("trips.trip_id", ondelete="CASCADE"), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(80), nullable=False)
    amount_inr: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False, default=1)
    unit: Mapped[str] = mapped_column(String(80), nullable=False, default="trip-total")
    unit_price_inr: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    source: Mapped[str] = mapped_column(String(120), nullable=False)
    estimate_status: Mapped[str] = mapped_column(String(80), nullable=False)
    assumptions: Mapped[str] = mapped_column(Text, nullable=False, default="")

    trip: Mapped[Trip] = relationship(back_populates="budget_items")


class PlanRevision(Base):
    __tablename__ = "plan_revisions"
    __table_args__ = (UniqueConstraint("trip_id", "revision_number", name="uq_plan_revision_trip_number"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trip_id: Mapped[str] = mapped_column(ForeignKey("trips.trip_id", ondelete="CASCADE"), nullable=False, index=True)
    revision_number: Mapped[int] = mapped_column(Integer, nullable=False)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    previous_plan: Mapped[dict] = mapped_column(JSON, nullable=False)
    changes: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    verification_result: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    trip: Mapped[Trip] = relationship(back_populates="revisions")
