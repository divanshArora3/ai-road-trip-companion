# AI Road Trip Companion

An agentic travel-planning starter built with FastAPI, LangGraph, Pydantic, and React + Vite.

## MVP scope
- Accept structured trip requirements.
- Run a LangGraph workflow: validate -> research destinations -> plan road routes -> estimate costs -> generate itinerary -> verify constraints.
- Use deterministic code for arithmetic and hard constraints.
- Start in deterministic mock mode without external API keys.
- Keep places, routes, and weather integrations behind service interfaces so providers can be swapped later.

> Mock mode uses illustrative sample destinations, routes, and cost assumptions. Configure providers for live place and road-route data. Weather forecasts, opening hours, and booking data are not included by default.

## LangGraph planning workflow

The graph uses typed `TripState` fields for validated hard requirements, preferences, provider results, deterministic costs, itinerary, verification results, call counts, and revision history. The stages are request validation → destination research/ranking → route planning → optional weather → deterministic budget calculation → itinerary generation → independent verification → response formatting. Preferences (interest matching) guide ranking and prose; budget, mandatory stops, trip duration, and daily driving time are recorded and verified as hard requirements. Live route metrics and budget arithmetic are produced by provider adapters and deterministic services, never by Groq.

The verifier returns a structured status (`passed`, `revised`, or `unresolved`) and per-constraint findings (`passed`, `failed`, or `unverified`), each with an actionable next step where needed. A failed route or missing mandatory stop loops once to route planning with only hard-required waypoints retained. An over-budget plan can first do the same route simplification; if activity cost is estimate-only, it can then revise that allowance to zero and regenerate the itinerary. A day-count mismatch loops once to itinerary generation. User-entered amounts are never silently changed. Other unresolved hard constraints terminate with an explicit warning and their revision/failure history in the response.

```mermaid
flowchart TD
    V[Validate request] --> D[Research and rank destinations]
    D --> R[Plan route]
    R --> W[Weather lookup]
    W --> B[Calculate budget]
    B --> I[Generate itinerary]
    I --> C{Verify hard constraints}
    C -->|passed or retry exhausted| F[Format final response]
    C -->|route issue, retry available| RR[Revise route: remove optional stops]
    RR --> R
    R -->|route retry completed| B
    C -->|estimate-only budget issue| RB[Revise estimated activity allowance]
    RB --> B
    C -->|day-count mismatch| RI[Revise itinerary]
    RI --> I
```

Retry limits are fixed: at most two revisions total, one route retry, one estimate-only budget retry, two live route-planning node operations, three model calls, and five provider-operation nodes per request, with a LangGraph recursion limit of 20 as a final guard. Provider operations are counted at workflow-operation level; a route-plan operation can contain multiple Geoapify geocoding requests for its bounded waypoint list. Provider failures produce unavailable provider results; model ranking or itinerary failures fall back to deterministic candidate order or template prose with an advisory. Empty destination results do not silently switch to mock destinations. Provider failures, unavailable data, and exhausted retry budgets end as structured unresolved findings instead of exceptions or infinite loops.

## Refine an existing trip

Plans are saved in a SQLAlchemy database and returned with a stable `trip_id`. Local development defaults to SQLite at `backend/data/roadwise.sqlite3`; PostgreSQL can be selected with `DATABASE_URL`. `GET /api/trips/{trip_id}` reloads a saved plan. The frontend remembers the current ID and restores the plan after a refresh. Its **Refine this trip** form sends only that ID and the requested change text to `POST /api/trips/modify`; the backend loads the saved plan, converts the text into a Pydantic-validated modification, and updates the same trip row after successful recalculation. Each update preserves the previous complete plan, applied changes, and verifier result in `plan_revisions`; retrieve this history with `GET /api/trips/{trip_id}/revisions` to compare prior and current plans. Related destinations, itinerary days, and budget items are stored in normalized tables in the same transaction as the plan snapshot. Ambiguous or contradictory edits return a clarification without modifying the saved plan. Authentication is not currently implemented, so trip IDs are not an ownership boundary; add authenticated ownership before exposing the API to multiple users.

Budget edits rerun only deterministic budget calculation and verification unless the new limit triggers an estimate-only activity-cost revision, in which case the itinerary is refreshed too. Driving-limit edits rerun routing, budget, itinerary, and verification. Destination or interest edits rerun research, routing, weather, budget, itinerary, and verification. A weather contingency refreshes weather and the itinerary for the named day; when no forecast or indoor venue is verified, the plan says so and gives only a general sheltered-activity suggestion. No booking or other external action is performed.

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
alembic upgrade head
uvicorn app.main:app --reload
```
Open `http://127.0.0.1:8000/docs`.

### Database configuration

`DATABASE_URL` selects the SQLAlchemy database. The default in `backend/app/config.py` is a local SQLite file, so no database server is required for local use. The checked-in `backend/.env.example` uses a relative SQLite URL; from `backend/`, run `alembic upgrade head` before starting the API. For PostgreSQL, create an empty database and set, for example, `DATABASE_URL=postgresql+psycopg://roadwise:password@localhost:5432/roadwise` in `backend/.env`, then run `alembic upgrade head`. Keep credentials in the backend environment and out of source control. Alembic migrations are versioned under `backend/migrations/`; use `alembic current` to inspect the applied revision and `alembic upgrade head` after pulling schema changes.

## Run the frontend
In a second terminal:
```bash
cd frontend
npm ci
npm run dev
```
Open the local URL printed by Vite.

## Test the application

With the backend virtual environment activated, run the complete offline backend suite from `backend/`:

```bash
python -m pytest tests -q
```

Run the separate deterministic agent evaluation from the same directory. Save its output under a different name so the checked-in baseline stays unchanged:

```bash
python -m app.evaluation.run --output evaluations/current.json --log-path data/current_runs.jsonl
```

The evaluation command exits nonzero and lists scenario IDs if any assertion fails. Build the production frontend bundle with:

```bash
cd frontend
npm ci
npm run build
```

For a UI smoke check, start the backend and frontend using the commands above, open the Vite URL, submit a mock-mode trip, then load and modify its saved trip from the interface. The local Vite proxy sends `/api` requests to the backend on port `8000`.

## Frontend planning experience

The responsive planner displays the saved trip summary, day-by-day activities, provider route distance and driving time, cost categories and remaining budget, data sources, warnings, and verifier findings. The planning screen's status list is driven by actual LangGraph node start/completion events from `POST /api/trips/plan/stream`; it does not simulate workflow stages. The standard `POST /api/trips/plan` endpoint remains available for non-streaming clients.

Saved trips can be restored by their `trip_id` in the header or from the browser's last-used trip. Refinements update the saved trip, and its revision history can be reviewed in the result. The map displays only coordinates returned by destination/route providers. When `GEOAPIFY_API_KEY` is configured, Geoapify raster tiles are proxied by the backend so the key is not sent to the browser; otherwise the UI explains why the map is unavailable. Markers show provider-returned locations. The route API does not supply road geometry, so the map does not draw an invented route line. Geoapify and OpenStreetMap attribution is shown with the tiles. See [Geoapify Map Tiles documentation](https://apidocs.geoapify.com/docs/maps/).

## Phase 11 — Security and portfolio deployment

### Architecture

```mermaid
flowchart LR
  Browser[React + Vite static frontend] -->|same-origin /api or configured VITE_API_BASE| API[FastAPI API]
  API --> Guard[Explicit CORS, body-size and in-memory rate guards]
  Guard --> Graph[LangGraph workflow]
  Graph --> Places[Places provider adapter]
  Graph --> Routes[Route provider adapter]
  Graph --> Weather[Weather adapter]
  Graph --> Budget[Deterministic budget service]
  Graph --> LLM[Optional Groq API]
  API --> DB[(PostgreSQL in production / SQLite locally)]
  API --> Logs[Sanitized JSONL run records]
  Places --> Geo[Geoapify / Google / OSM]
  Routes --> Geo
  Weather --> OpenMeteo[Open-Meteo]
```

Secrets stay in the backend environment. The browser bundle contains only the public API base URL; Geoapify map tiles are proxied by FastAPI. Mock/demo values are labelled in the UI. Live place/route values retain provider provenance, and absent provider data remains unavailable. API schema docs are disabled when `APP_ENV=production`.

### Sample trip flow

In local mock mode, submit a three-day Bengaluru trip for two travelers with a ₹12,000 limit. The app returns illustrative mock destinations, an estimate-only cost breakdown, and an unresolved verification result when the estimate exceeds the limit or live route data is unavailable. With `PLACES_PROVIDER=geoapify` and `ROUTE_PROVIDER=geoapify`, places and road legs come from Geoapify; budget arithmetic remains deterministic. Weather remains unavailable unless enabled and in forecast range. The app does not book or reserve anything.

### Evaluation snapshot

The checked-in deterministic report at [`backend/evaluations/baseline.json`](backend/evaluations/baseline.json) currently passes 8/8 scenario checks. Its aggregate baseline has a 58.3% hard-constraint finding pass rate, 25% budget-overrun rate among plans with known totals, 100% route-leg provider coverage for known route legs, and a 0% revision success rate in the observed revision scenarios. These are small fixed fake-provider scenarios, not production traffic claims. See [evaluation instructions](#evaluation-logging-and-reliability) to rerun and compare reports. Save new reports to `evaluations/current.json`; do not overwrite `evaluations/baseline.json` when measuring a change.

### Environment variables

Copy `backend/.env.example` to `backend/.env` for local use. Never commit `.env` files or place secrets in `VITE_*` variables.

| Variable | Purpose | Local default / production guidance |
|---|---|---|
| `APP_ENV` | Runtime mode | `development`; set `production` when deployed. |
| `LLM_PROVIDER`, `GROQ_API_KEY`, `GROQ_MODEL` | Optional itinerary ranking/prose | `mock`; set a backend-only key when using `groq`. |
| `PLACES_PROVIDER`, `GEOAPIFY_API_KEY`, `GOOGLE_PLACES_API_KEY` | Destination research | `mock`; Geoapify key required for Geoapify Places. Google remains an optional adapter. |
| `ROUTE_PROVIDER` | Road routing | `none`; `geoapify` requires `GEOAPIFY_API_KEY`. |
| `WEATHER_PROVIDER`, `OPEN_METEO_ENDPOINT`, `OPEN_METEO_API_KEY` | Weather forecast | `none`; public Open-Meteo endpoint needs no key for eligible non-commercial use. |
| `DATABASE_URL` | SQLAlchemy database | Local SQLite; production validation requires PostgreSQL. |
| `FRONTEND_ORIGIN` | Allowed CORS origins | One or more comma-separated origins, e.g. `https://trips.example,https://www.trips.example`; no paths or wildcards. |
| `OBSERVABILITY_LOG_PATH` | Sanitized JSONL log destination | Defaults to `backend/data/agent_runs.jsonl`; use platform logs or a writable mounted path in deployment. |
| `RATE_LIMIT_REQUESTS`, `RATE_LIMIT_WINDOW_SECONDS` | In-process planning/API request ceiling | `10` per `60` seconds per observed client address; map tile limit is 12×. |
| `MAX_REQUEST_BODY_BYTES` | Trip/modify POST body ceiling | `32768` bytes. |
| `VITE_API_BASE` | Public frontend API URL | `/api` locally and for same-origin deployments; for a separately hosted API, set its public base ending in `/api`. This is public configuration, never a key. |

Production `Settings` validation rejects localhost/wildcard CORS origins, SQLite, and missing keys for selected paid providers. `FRONTEND_ORIGIN` is exact-origin matching. No cookie authentication is used, so credentialed CORS is disabled. Trip request fields are bounded, whitespace-trimmed, and reject unknown properties. Validation errors omit submitted input values; unexpected API errors return generic messages and log only the path and exception type.

### Production deployment

The simplest deployment is a static React site plus one backend container, with a managed PostgreSQL database and TLS supplied by the hosting platform. Build the frontend with `VITE_API_BASE=https://<api-host>/api npm run build` (or route `/api` to the backend on the same host). Build the API image with `docker build -t roadwise-api ./backend`; its entrypoint runs Alembic migrations, then Uvicorn, and `/api/health` checks database readiness. Provide `APP_ENV=production`, PostgreSQL `DATABASE_URL`, explicit `FRONTEND_ORIGIN`, and only the provider keys you enable through the hosting platform's secret manager. Do not put keys in Docker build arguments or frontend environment variables. Use one Uvicorn process for this demo configuration.

Local frontend development uses Vite's `/api` proxy to `127.0.0.1:8000`. For a fresh checkout, run the backend setup above, `alembic upgrade head`, start Uvicorn, then `cd frontend && npm ci && npm run dev`. Set `APP_ENV=development`, `LLM_PROVIDER=mock`, `PLACES_PROVIDER=mock`, `ROUTE_PROVIDER=none`, and `WEATHER_PROVIDER=none` for an entirely offline demo.

### Limitations and deployment blockers

- There is no user authentication or trip ownership check. Trip IDs are identifiers, not access control; do not expose saved trip APIs to multiple users until ownership/authentication is implemented.
- Rate limiting is in-memory and per process. It is useful for a single-instance portfolio demo only; use an edge/platform rate limiter before scaling to multiple workers or replicas. Behind a reverse proxy, configure trusted client-address handling or enforce limits at the edge.
- The container configuration and production settings are provided, but no hosting account, domain, TLS policy, managed database, backup policy, or production API keys are configured or exercised here. These remain deployment setup tasks.
- Live Google/Geoapify and weather APIs have quotas, attribution, and provider terms. Current itinerary opening hours, attraction prices, date-specific traffic, and road geometry are not supplied by the connected providers. Budget categories without provider prices are user inputs or labelled estimates.
- Local SQLite is for development. Production requires persistent PostgreSQL and migrations. JSONL logs are sanitized but local/container storage is not durable unless the host collects or mounts it.
- The checked-in evaluation uses mocked providers and does not measure real provider latency, live model token cost, or production reliability.
- No committed screenshots are currently present. The running interface is available from the local setup above; capture representative form and completed-plan views before publishing the portfolio README.

## Evaluation, logging, and reliability

Run the repeatable, offline evaluation suite from `backend/`, saving a separate report so the checked-in baseline remains available for comparison:

```bash
python -m app.evaluation.run --output evaluations/current.json --log-path data/current_runs.jsonl
```

It writes a JSON report to `backend/evaluations/current.json` and sanitized JSONL run records to `backend/data/current_runs.jsonl`. Override either path with `--output` or `--log-path`. The suite uses deterministic fake providers and model mode; it makes no external API calls. It covers a too-low budget, a feasible provider route, an impossible daily drive limit, missing attraction data, a provider timeout, uncertain weather, contradictory constraints, and a modification that invalidates the previous route. Assertions use response fields and verifier findings rather than an LLM judge. Compare stable metric and scenario fields in `current.json` with `baseline.json`; latency values naturally vary between runs.

The report includes hard-constraint pass rate (passed hard findings divided by all hard findings, including unverified findings in the denominator), budget overrun rate among plans with a known total, route provider-leg coverage, mean and nearest-rank p95 planning latency, model/provider/route call counts, and revision success rate. The checked-in [initial baseline](backend/evaluations/baseline.json) was captured before prompt or workflow optimization; its values describe this fixed fake-provider suite, and are not a claim of production quality. The current LLM wrapper does not expose reliable token or price usage, so model call counts are reported as volume and monetary cost is unavailable.

Backend workflow calls append one sanitized record per run to `OBSERVABILITY_LOG_PATH` (default `backend/data/agent_runs.jsonl`). Records include node outcomes and durations, categorical provider/model failures, retry counts, aggregate call counts, model and prompt versions, and deterministic plan metrics. They exclude request bodies, user text, destination names, provider messages, and credentials. `PROMPT_VERSION` in `backend/app/observability.py` must be incremented whenever prompts change so reports remain attributable. Evaluation logs and runtime JSONL files are ignored by Git.

## Optional LLM mode
The default `LLM_PROVIDER=mock` mode needs no API key. To use Groq for ranking mock place examples and drafting their itinerary text, set `LLM_PROVIDER=groq`, `GROQ_API_KEY`, and optionally `GROQ_MODEL` in `backend/.env`. The default model is `openai/gpt-oss-20b`. The model is called only by the backend. Live place-provider results are not sent to Groq. Outputs are validated with Pydantic.

Groq hosts open-weight models through an OpenAI-compatible API. The default `GROQ_MODEL=openai/gpt-oss-20b` supports JSON output; you can change it to another Groq model. Create a Groq API key in the [Groq Console](https://console.groq.com/keys). Groq is a hosted API, so requests are sent to Groq; open-weight does not mean locally run.

## Live place and weather data

Place search starts in offline mock mode. To enable live Geoapify research, set `PLACES_PROVIDER=geoapify` and `GEOAPIFY_API_KEY` in `backend/.env`. Keep the key on the backend; the app sends it in the request header and never returns it to the frontend. Each trip geocodes its origin, then searches Geoapify Places for attractions within 50 km. Results include validated names, coordinates, available categories and addresses, source links, retrieval timestamps, and Geoapify/OpenStreetMap attribution. Rating and opening-hour data are not requested or claimed. No results return HTTP 404; provider errors, rate limits, and timeouts are reported without falling back to mock results.

Geoapify's free plan currently includes 3,000 credits per day and allows up to 5 requests per second. The app makes one geocoding request and one Places request per trip; Places usage is credit-based and depends on how many results are returned. Geoapify requires a visible “Powered by Geoapify” link and data-source attribution, which are included with each live result. See Geoapify's [Places API documentation](https://apidocs.geoapify.com/docs/places/) and [pricing and attribution requirements](https://www.geoapify.com/pricing/).

`PLACES_PROVIDER=mock` keeps local development and tests deterministic without network access. The legacy `google` adapter remains available with `GOOGLE_PLACES_API_KEY`; it requires a billing-enabled Google Cloud project and follows Google's pricing and display/storage policies. The `osm` option uses shared public Nominatim and Overpass services and may time out when those services are busy. Do not expose provider keys in the frontend.

### Live road routing

Route planning is disabled by default (`ROUTE_PROVIDER=none`) so a fresh checkout works offline. To enable it, set `ROUTE_PROVIDER=geoapify` and `GEOAPIFY_API_KEY` in `backend/.env`. The Places and Routing APIs use the same Geoapify project key. The route adapter geocodes the start, optional end, and mandatory stops, then requests a car route with road distances and driving times. If no ending point is provided, the route returns to the start. Up to one researched attraction per requested day (at most five) and all mandatory stops are sent as intermediate waypoints; Geoapify may reorder intermediate waypoints to reduce detours while keeping the start and end fixed. Mandatory stops remain in the route.

The response exposes each leg's distance in meters and duration in seconds, plus source provider, API documentation link, and retrieval time. Legs are grouped into driving days under `max_driving_hours_per_day`; legs or routes that exceed the limit or requested trip length are marked infeasible with an explanation. Suggested rest breaks are displayed separately from provider driving time. Activity duration is explicitly not estimated. Geoapify accepts a general traffic model but not the selected travel date/time, so date-specific traffic is marked unavailable.

### Budget assumptions

The budget service performs all arithmetic in deterministic backend code. The form accepts mileage and fuel price, room count and nightly room rate, toll/parking allowance per day, food and activity allowances per person per day, and a contingency percentage. The API also accepts a fixed `contingency_amount_inr` instead of a percentage. When `rooms` is omitted, the service assumes two travelers per room (rounded up). Accommodation uses `duration_days - 1` nights. Fuel, tolls/parking, and room costs are shared trip costs and are counted once; food and activity allowances scale by traveler count. Each category identifies its source (`provider`, `user_input`, or `estimate`) and shows its calculation assumptions. No toll, lodging, meal, or attraction price provider is currently connected, so those values are estimates unless entered by the user. If route distance is unavailable, fuel and the complete total, per-person cost, and remaining budget are reported unavailable rather than treated as confirmed. `within_budget` is only calculated for a complete total.

Geoapify Routing currently uses a free plan with 3,000 credits per day. Each waypoint pair costs one credit, longer routes may cost more, and stop optimization can add matrix-calculation credits. The plan permits up to five requests per second and requires Geoapify and data-source attribution. See the [Routing API documentation](https://apidocs.geoapify.com/docs/routing/) and [pricing](https://www.geoapify.com/pricing/).

#### Test routing with a configured provider

The automated route tests use mocked Geoapify responses and never call the network. To manually integration-test a configured key:

1. Set `PLACES_PROVIDER=geoapify`, `ROUTE_PROVIDER=geoapify`, and `GEOAPIFY_API_KEY` in `backend/.env`.
2. Start the backend and submit a trip in the frontend. Provide an origin, optional ending point, one or more comma-separated mandatory stops, and a daily driving limit.
3. Confirm `route.status` is `available`, `route.legs` contain meter/second values and a Geoapify source, `route.ordered_stops` contains every mandatory stop, and `route.feasibility_status` reflects the requested daily limit and trip duration.
4. Confirm `route.date_specific_traffic_available` is `false`; the provider's route time is not a date-specific traffic prediction.

To inspect the API response directly, submit a `POST /api/trips/plan` request using the request shape under [API](#api), adding `end_location` and `mandatory_stops` as needed. When routing is disabled or a route cannot be resolved, `route.status` is `unavailable` with a reason; the workflow does not substitute live-looking drive times.

Weather defaults to disabled. Set `WEATHER_PROVIDER=open_meteo` to request a daily forecast for the selected provider coordinates. Open-Meteo's public API requires no key for non-commercial use and is limited to 10,000 calls/day, 5,000/hour, and 600/minute. Commercial use requires an Open-Meteo subscription and customer endpoint/key. For a paid account, set `OPEN_METEO_ENDPOINT=https://customer-api.open-meteo.com/v1/forecast` and `OPEN_METEO_API_KEY`. Weather results include a retrieval timestamp and source link, with Open-Meteo attribution in the UI. Forecasts beyond the 16-day horizon are explicitly marked unavailable. See [forecast variables](https://open-meteo.com/en/docs), [terms and free-tier limits](https://open-meteo.com/en/terms), and [commercial plans and licensing](https://open-meteo.com/en/pricing).

When live routing is unavailable, drive distance and time are reported as unavailable (mock mode may include clearly labeled illustrative values). Fuel totals are withheld when no route distance is available; remaining cost assumptions are marked as illustrative estimates. Provider adapter tests use mocked HTTP responses and make no network calls.

After installing backend requirements, set `LLM_PROVIDER=groq` and `GROQ_API_KEY` in `backend/.env` if you want Groq-generated itinerary text. To use live destination research, set `PLACES_PROVIDER=geoapify` and `GEOAPIFY_API_KEY`; to use live route estimates, set `ROUTE_PROVIDER=geoapify` as well. Otherwise the app uses repeatable mock destinations and reports live routing as unavailable. Weather is optional. Start the backend from `backend/` and submit a trip in the frontend. The response reports each destination's provider, source link, available metadata, attribution, and retrieval timestamp, together with the route plan when configured.

## API
- `GET /api/health`
- `GET /api/trips/{trip_id}`
- `GET /api/trips/{trip_id}/revisions` (saved prior plans and verification results for comparison)
- `POST /api/trips/plan`
- `POST /api/trips/plan/stream` (server-sent events for actual workflow node states, then the saved plan)
- `POST /api/trips/modify`
- `GET /api/maps/config`
- `GET /api/maps/tiles/{z}/{x}/{y}.png` (Geoapify tile proxy; requires the backend key)

Example request:
```json
{
  "origin": "Bengaluru",
  "end_location": null,
  "mandatory_stops": [],
  "start_date": "2026-11-14",
  "duration_days": 3,
  "travelers": 2,
  "budget_inr": 12000,
  "interests": ["scenic drives", "photography", "food"],
  "max_driving_hours_per_day": 5,
  "vehicle_mileage_kmpl": 15,
  "fuel_price_inr_per_litre": 105,
  "rooms": 1,
  "accommodation_rate_inr_per_room_per_night": 1800,
  "tolls_parking_inr_per_day": 250,
  "food_allowance_inr_per_person_per_day": 650,
  "activities_allowance_inr_per_person_per_day": 400,
  "contingency_percent": 10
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

## Remaining product work
- Add authenticated trip ownership and sharing before supporting multiple users.
- Compare later evaluation reports against the checked-in baseline before changing prompts or workflow logic.

