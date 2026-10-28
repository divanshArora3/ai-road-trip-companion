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
The default `LLM_PROVIDER=mock` mode needs no API key. To use Groq for ranking mock place examples and drafting their itinerary text, set `LLM_PROVIDER=groq`, `GROQ_API_KEY`, and optionally `GROQ_MODEL` in `backend/.env`. The default model is `openai/gpt-oss-20b`. The model is called only by the backend. Live Google Places results are not sent to Groq. Outputs are validated with Pydantic.

Groq hosts open-weight models through an OpenAI-compatible API. The default `GROQ_MODEL=openai/gpt-oss-20b` supports JSON output; you can change it to another Groq model. Create a Groq API key in the [Groq Console](https://console.groq.com/keys). Groq is a hosted API, so requests are sent to Groq; open-weight does not mean locally run.

## Live place and weather data

Place search defaults to Geoapify. Set `GEOAPIFY_API_KEY` in `backend/.env`; keep the key on the backend. The adapter geocodes the trip origin and searches nearby attraction categories through Geoapify Places. Results include validated names, coordinates, available categories and addresses, source links, retrieval timestamps, and Geoapify/OpenStreetMap attribution. The free Geoapify plan currently provides 3,000 credits per day, with requests limited to 5 per second; each Places result set costs credits based on the number of results. Geoapify requires a visible “Powered by Geoapify” link and data-source attribution. No results return HTTP 404; provider errors, rate limits, and timeouts are reported without falling back to mock results.

Set `PLACES_PROVIDER=mock` for offline development and tests, `PLACES_PROVIDER=geoapify` for Geoapify live research, `PLACES_PROVIDER=osm` for direct keyless OSM research, or `PLACES_PROVIDER=google` with `GOOGLE_PLACES_API_KEY` for Google Places API (New). Do not expose provider keys in the frontend. Read Geoapify's [Places API docs](https://apidocs.geoapify.com/docs/places/) and [pricing and attribution terms](https://www.geoapify.com/pricing/) before production use. Google requires a billing-enabled Cloud project and follows its own pricing and display/storage policies. Google Places content is not sent to Groq, stored in a database, or cached by this application; review Google's [Text Search API](https://developers.google.com/maps/documentation/places/web-service/text-search), [setup](https://developers.google.com/maps/documentation/places/web-service/get-api-key), [pricing and quotas](https://developers.google.com/maps/documentation/places/web-service/usage-and-billing), and [Places policies](https://developers.google.com/maps/documentation/places/web-service/policies) before production use.

Google charges according to requested fields and the matching SKU; per-project quotas are managed in Google Cloud Console. Places results are displayed with source links and Google Maps attribution. Google Places content is not sent to Groq, stored in a database, or cached by this application. Do not expose the key in the frontend. Read Google's [Text Search API](https://developers.google.com/maps/documentation/places/web-service/text-search), [setup](https://developers.google.com/maps/documentation/places/web-service/get-api-key), [pricing and quotas](https://developers.google.com/maps/documentation/places/web-service/usage-and-billing), and [Places policies](https://developers.google.com/maps/documentation/places/web-service/policies) before production use.

The Google adapter makes up to three Text Search calls per trip (one general attractions query and up to two interest queries), requesting at most 10 results total. Google policies also require public Terms of Use and a Privacy Policy for the application; add these before production.

Weather defaults to disabled. Set `WEATHER_PROVIDER=open_meteo` to request a daily forecast for the selected provider coordinates. Open-Meteo's public API requires no key for non-commercial use and is limited to 10,000 calls/day, 5,000/hour, and 600/minute. Commercial use requires an Open-Meteo subscription and customer endpoint/key. For a paid account, set `OPEN_METEO_ENDPOINT=https://customer-api.open-meteo.com/v1/forecast` and `OPEN_METEO_API_KEY`. Weather results include a retrieval timestamp and source link, with Open-Meteo attribution in the UI. Forecasts beyond the 16-day horizon are explicitly marked unavailable. See [forecast variables](https://open-meteo.com/en/docs), [terms and free-tier limits](https://open-meteo.com/en/terms), and [commercial plans and licensing](https://open-meteo.com/en/pricing).

Routes and drive times are still unavailable without a routing provider. Fuel totals are withheld when route distance is missing; remaining cost assumptions are marked as illustrative estimates. Provider adapter tests use mocked HTTP responses and make no network calls.

After installing backend requirements, set `LLM_PROVIDER=groq` and `GROQ_API_KEY` in `backend/.env`, configure optional Places and weather providers, start the backend from `backend/`, and submit a trip in the frontend. The response reports each destination's provider, source link, metadata, and retrieval timestamp.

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

