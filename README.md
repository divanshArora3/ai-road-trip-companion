# AI Road Trip Companion

An end-to-end road-trip planner that researches destinations, checks real road routes when configured, builds a transparent budget, and verifies the plan before showing it. Users can save trips and refine them with natural language.

## What it does

- Builds a day-by-day itinerary from a trip request.
- Uses Geoapify for live places and road routes when configured; offline mock mode supports repeatable development and tests.
- Calculates costs in deterministic backend code and labels user inputs, provider data, and estimates.
- Checks hard constraints such as mandatory stops, budget, trip length, and maximum driving time.
- Saves trips and revisions in SQLite locally or PostgreSQL in production.
- Shows planning stages from actual backend workflow events.

For the complete design and planning logic, see [Project concept and architecture](docs/PROJECT_CONCEPT.md).

## Run locally

Requirements: Python 3.11+, Node.js 20+, and npm.

Backend (terminal 1):

```bash
cd backend
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
alembic upgrade head
uvicorn app.main:app --reload
```

Frontend (terminal 2):

```bash
cd frontend
npm ci
npm run dev
```

Open the local URL printed by Vite. The default backend uses mock destinations and no live routing, so no API keys are needed. API docs are at `http://127.0.0.1:8000/docs` during development.

## Configure live providers

Set these in `backend/.env`. Keep all secret keys on the backend.

| Setting | Purpose |
|---|---|
| `PLACES_PROVIDER=geoapify` and `GEOAPIFY_API_KEY` | Live place and attraction research |
| `ROUTE_PROVIDER=geoapify` and `GEOAPIFY_API_KEY` | Live road distance and driving time |
| `LLM_PROVIDER=groq` and `GROQ_API_KEY` | Optional itinerary text generation |
| `WEATHER_PROVIDER=open_meteo` | Optional forecast data |
| `DATABASE_URL` | Database; local SQLite is the default, production requires PostgreSQL |
| `FRONTEND_ORIGIN` | Exact allowed frontend origin(s), comma-separated |

Live provider results may be unavailable because of timeouts, quotas, or missing source data. The planner reports those gaps instead of inventing route metrics or verified facts. Read the [full concept document](docs/PROJECT_CONCEPT.md) for data-source behavior, setup details, and limitations.

## Tests and evaluation

Run the offline backend tests from `backend/`:

```bash
python -m pytest tests -q
```

Run the deterministic planning evaluation:

```bash
python -m app.evaluation.run --output evaluations/current.json --log-path data/current_runs.jsonl
```

The tests and evaluation use mocked providers and do not require network access. Latest local check: 68 backend tests passed.

## Architecture at a glance

```mermaid
flowchart LR
  UI[React + Vite] --> API[FastAPI]
  API --> Graph[LangGraph planner]
  Graph --> Places[Places adapter]
  Graph --> Routes[Route adapter]
  Graph --> Weather[Weather adapter]
  Graph --> Budget[Deterministic budget service]
  Graph --> LLM[Optional Groq]
  API --> DB[(SQLite / PostgreSQL)]
  Places --> Geo[Geoapify / OpenStreetMap]
  Routes --> Geo
  Weather --> Met[Open-Meteo]
```

## Known limitations

- There is no login or trip ownership control; saved trip IDs are not private access controls.
- Provider data may omit hours, prices, or current availability. The app does not book or reserve anything.
- Geoapify supplies route estimates, not date-specific traffic or road geometry for drawing a route line.
- The local evaluation is a fixed set of mock scenarios, not a measure of production performance.
- Multi-instance deployment needs external rate limiting and durable log collection.
