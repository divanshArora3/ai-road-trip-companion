# AI Road Trip Companion

An agentic travel-planning starter built with FastAPI, LangGraph, Pydantic, and React + Vite.

## MVP scope
- Accept structured trip requirements.
- Run a LangGraph workflow: validate -> research destinations -> estimate costs -> generate itinerary -> verify constraints.
- Use deterministic code for arithmetic and hard constraints.
- Start in deterministic mock mode without external API keys.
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
The default `LLM_PROVIDER=mock` mode needs no API key. To use Groq for ranking mock place examples and drafting their itinerary text, set `LLM_PROVIDER=groq`, `GROQ_API_KEY`, and optionally `GROQ_MODEL` in `backend/.env`. The default model is `openai/gpt-oss-20b`. The model is called only by the backend. Live place-provider results are not sent to Groq. Outputs are validated with Pydantic.

Groq hosts open-weight models through an OpenAI-compatible API. The default `GROQ_MODEL=openai/gpt-oss-20b` supports JSON output; you can change it to another Groq model. Create a Groq API key in the [Groq Console](https://console.groq.com/keys). Groq is a hosted API, so requests are sent to Groq; open-weight does not mean locally run.

## Live place and weather data

Place search starts in offline mock mode. To enable live Geoapify research, set `PLACES_PROVIDER=geoapify` and `GEOAPIFY_API_KEY` in `backend/.env`. Keep the key on the backend; the app sends it in the request header and never returns it to the frontend. Each trip geocodes its origin, then searches Geoapify Places for attractions within 50 km. Results include validated names, coordinates, available categories and addresses, source links, retrieval timestamps, and Geoapify/OpenStreetMap attribution. Rating and opening-hour data are not requested or claimed. No results return HTTP 404; provider errors, rate limits, and timeouts are reported without falling back to mock results.

Geoapify's free plan currently includes 3,000 credits per day and allows up to 5 requests per second. The app makes one geocoding request and one Places request per trip; Places usage is credit-based and depends on how many results are returned. Geoapify requires a visible “Powered by Geoapify” link and data-source attribution, which are included with each live result. See Geoapify's [Places API documentation](https://apidocs.geoapify.com/docs/places/) and [pricing and attribution requirements](https://www.geoapify.com/pricing/).

`PLACES_PROVIDER=mock` keeps local development and tests deterministic without network access. The legacy `google` adapter remains available with `GOOGLE_PLACES_API_KEY`; it requires a billing-enabled Google Cloud project and follows Google's pricing and display/storage policies. The `osm` option uses shared public Nominatim and Overpass services and may time out when those services are busy. Do not expose provider keys in the frontend.

Weather defaults to disabled. Set `WEATHER_PROVIDER=open_meteo` to request a daily forecast for the selected provider coordinates. Open-Meteo's public API requires no key for non-commercial use and is limited to 10,000 calls/day, 5,000/hour, and 600/minute. Commercial use requires an Open-Meteo subscription and customer endpoint/key. For a paid account, set `OPEN_METEO_ENDPOINT=https://customer-api.open-meteo.com/v1/forecast` and `OPEN_METEO_API_KEY`. Weather results include a retrieval timestamp and source link, with Open-Meteo attribution in the UI. Forecasts beyond the 16-day horizon are explicitly marked unavailable. See [forecast variables](https://open-meteo.com/en/docs), [terms and free-tier limits](https://open-meteo.com/en/terms), and [commercial plans and licensing](https://open-meteo.com/en/pricing).

Routes and drive times are still unavailable without a routing provider. Fuel totals are withheld when route distance is missing; remaining cost assumptions are marked as illustrative estimates. Provider adapter tests use mocked HTTP responses and make no network calls.

After installing backend requirements, set `LLM_PROVIDER=groq` and `GROQ_API_KEY` in `backend/.env` if you want Groq-generated itinerary text. To use live destination research, set `PLACES_PROVIDER=geoapify` and `GEOAPIFY_API_KEY`; otherwise the app uses repeatable mock destinations. Weather is optional. Start the backend from `backend/` and submit a trip in the frontend. The response reports each destination's provider, source link, available metadata, attribution, and retrieval timestamp.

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
1. Add a real routing provider and route-specific estimates.
2. Add PostgreSQL persistence for saved trips and agent runs.
3. Add replanning from user follow-up messages.
4. Add workflow evaluation, observability, and deployment.

