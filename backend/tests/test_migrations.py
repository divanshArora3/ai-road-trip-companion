from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from app.config import settings


def test_initial_migration_creates_normalized_trip_schema(monkeypatch, tmp_path):
    database_url = f"sqlite:///{tmp_path / 'migration.sqlite3'}"
    monkeypatch.setattr(settings, "database_url", database_url)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    command.upgrade(config, "head")

    engine = create_engine(database_url)
    table_names = set(inspect(engine).get_table_names())
    assert {"trips", "destinations", "itinerary_days", "budget_items", "plan_revisions", "alembic_version"} <= table_names
    assert "plan_json" in {column["name"] for column in inspect(engine).get_columns("trips")}
    assert "previous_plan" in {column["name"] for column in inspect(engine).get_columns("plan_revisions")}
    engine.dispose()
