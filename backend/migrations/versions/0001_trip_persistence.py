"""Add normalized PostgreSQL trip persistence and revision history.

Revision ID: 0001_trip_persistence
Revises:
Create Date: 2026-10-28
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0001_trip_persistence"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "trips",
        sa.Column("trip_id", sa.String(length=64), primary_key=True),
        sa.Column("schema_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("origin", sa.String(length=120), nullable=False),
        sa.Column("end_location", sa.String(length=120), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("duration_days", sa.Integer(), nullable=False),
        sa.Column("travelers", sa.Integer(), nullable=False),
        sa.Column("budget_inr", sa.Numeric(14, 2), nullable=False),
        sa.Column("preferences", sa.JSON(), nullable=False),
        sa.Column("constraints", sa.JSON(), nullable=False),
        sa.Column("request_snapshot", sa.JSON(), nullable=False),
        sa.Column("plan_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "destinations",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("trip_id", sa.String(length=64), sa.ForeignKey("trips.trip_id", ondelete="CASCADE"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=240), nullable=False),
        sa.Column("provider", sa.String(length=80), nullable=False),
        sa.Column("provider_id", sa.String(length=240), nullable=True),
        sa.Column("latitude", sa.Numeric(10, 7), nullable=True),
        sa.Column("longitude", sa.Numeric(10, 7), nullable=True),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("retrieved_at", sa.String(length=64), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.UniqueConstraint("trip_id", "position", name="uq_destination_trip_position"),
    )
    op.create_index("ix_destinations_trip_id", "destinations", ["trip_id"])
    op.create_table(
        "itinerary_days",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("trip_id", sa.String(length=64), sa.ForeignKey("trips.trip_id", ondelete="CASCADE"), nullable=False),
        sa.Column("day_number", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=240), nullable=False),
        sa.Column("activities", sa.JSON(), nullable=False),
        sa.Column("route_legs", sa.JSON(), nullable=False),
        sa.Column("schedule_details", sa.JSON(), nullable=False),
        sa.UniqueConstraint("trip_id", "day_number", name="uq_itinerary_trip_day"),
    )
    op.create_index("ix_itinerary_days_trip_id", "itinerary_days", ["trip_id"])
    op.create_table(
        "budget_items",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("trip_id", sa.String(length=64), sa.ForeignKey("trips.trip_id", ondelete="CASCADE"), nullable=False),
        sa.Column("category", sa.String(length=80), nullable=False),
        sa.Column("amount_inr", sa.Numeric(14, 2), nullable=True),
        sa.Column("quantity", sa.Numeric(14, 4), nullable=False),
        sa.Column("unit", sa.String(length=80), nullable=False),
        sa.Column("unit_price_inr", sa.Numeric(14, 2), nullable=True),
        sa.Column("source", sa.String(length=120), nullable=False),
        sa.Column("estimate_status", sa.String(length=80), nullable=False),
        sa.Column("assumptions", sa.Text(), nullable=False),
        sa.UniqueConstraint("trip_id", "category", name="uq_budget_trip_category"),
    )
    op.create_index("ix_budget_items_trip_id", "budget_items", ["trip_id"])
    op.create_table(
        "plan_revisions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("trip_id", sa.String(length=64), sa.ForeignKey("trips.trip_id", ondelete="CASCADE"), nullable=False),
        sa.Column("revision_number", sa.Integer(), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.Column("previous_plan", sa.JSON(), nullable=False),
        sa.Column("changes", sa.JSON(), nullable=False),
        sa.Column("verification_result", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("trip_id", "revision_number", name="uq_plan_revision_trip_number"),
    )
    op.create_index("ix_plan_revisions_trip_id", "plan_revisions", ["trip_id"])


def downgrade() -> None:
    op.drop_index("ix_plan_revisions_trip_id", table_name="plan_revisions")
    op.drop_table("plan_revisions")
    op.drop_index("ix_budget_items_trip_id", table_name="budget_items")
    op.drop_table("budget_items")
    op.drop_index("ix_itinerary_days_trip_id", table_name="itinerary_days")
    op.drop_table("itinerary_days")
    op.drop_index("ix_destinations_trip_id", table_name="destinations")
    op.drop_table("destinations")
    op.drop_table("trips")
