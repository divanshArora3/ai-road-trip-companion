# AI Road Trip Companion

An agentic travel-planning starter built with FastAPI, LangGraph, Pydantic, and React + Vite.

## MVP scope
- Accept structured trip requirements.
- Run a LangGraph workflow: validate -> research destinations -> estimate costs -> generate itinerary -> verify constraints.
- Use deterministic code for arithmetic and hard constraints.
- Start in demo mode without paid API keys.
- Keep maps/weather integrations behind service interfaces so providers can be swapped later.

> Demo mode uses illustrative sample destinations and cost assumptions. It does not provide live route, weather, opening-hours, or booking data.

## Requirements
- Python 3.11+
- Node.js 20+
- npm

## Run the backend
```bash
cd backend
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload
```
Open `http://127.0.0.1:8000/docs`.

## Run the frontend
In a second terminal:
```bash
cd frontend
npm install
npm run dev
```
Open the local URL printed by Vite.

## Optional LLM mode
Set `LLM_PROVIDER=openai` and `OPENAI_API_KEY` in `backend/.env`. The starter's first version deliberately keeps destination selection and budget verification deterministic; the next implementation step is to add an LLM planner node with structured output and bounded tool access.

## API
- `GET /api/health`
- `POST /api/trips/plan`

Example request:
```json
{
  "origin": "Bengaluru",
  "start_date": "2026-11-14",
  "duration_days": 3,
  "travelers": 2,
  "budget_inr": 12000,
  "interests": ["scenic drives", "photography", "food"],
  "max_driving_hours_per_day": 5,
  "vehicle_mileage_kmpl": 15,
  "fuel_price_inr_per_litre": 105
}
```

## Project structure
```text
backend/app/
  agents/       LangGraph state and workflow nodes
  api/          FastAPI routes
  schemas/      Pydantic request/response models
  services/     Budget and provider interfaces
frontend/src/
```

## Next milestones
1. Add LLM-based request interpretation and destination research with structured outputs.
2. Add a real routing provider and clearly label estimates vs verified data.
3. Add PostgreSQL persistence for saved trips and agent runs.
4. Add replanning from user follow-up messages.
5. Add workflow evaluation, tests, observability, and deployment.

