import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any
from uuid import uuid4


def _database_path() -> Path:
    configured = os.environ.get("TRIP_STORE_PATH")
    if configured:
        return Path(configured).expanduser().resolve()
    return Path(__file__).resolve().parents[2] / "data" / "trips.sqlite3"


def _connect() -> sqlite3.Connection:
    path = _database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("""
        CREATE TABLE IF NOT EXISTS trips (
            trip_id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            plan_json TEXT NOT NULL
        )
    """)
    return connection


def save_trip(plan: dict[str, Any], *, trip_id: str | None = None) -> dict[str, Any]:
    """Persist a complete, validated plan; an existing ID updates that saved plan."""
    identity = trip_id or uuid4().hex
    stored = {**plan, "trip_id": identity}
    payload = json.dumps(stored, ensure_ascii=False, separators=(",", ":"))
    with closing(_connect()) as connection, connection:
        connection.execute(
            """INSERT INTO trips (trip_id, plan_json) VALUES (?, ?)
               ON CONFLICT(trip_id) DO UPDATE SET
                 updated_at=CURRENT_TIMESTAMP,
                 plan_json=excluded.plan_json""",
            (identity, payload),
        )
    return stored


def get_trip(trip_id: str) -> dict[str, Any] | None:
    with closing(_connect()) as connection:
        row = connection.execute("SELECT plan_json FROM trips WHERE trip_id = ?", (trip_id,)).fetchone()
    return json.loads(row["plan_json"]) if row else None
