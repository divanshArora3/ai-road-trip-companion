# Project concept and architecture

## 1. The idea

AI Road Trip Companion turns a traveler’s constraints and interests into a practical, reviewable road-trip plan. It combines external destination and route data with deterministic calculations, then presents the results in a React interface. A traveler can save a plan, return to it later, and request a focused change without re-entering the trip.

The central design rule is that generated text is not evidence. An LLM can help rank candidate places or write itinerary descriptions, but it cannot invent a route distance, driving duration, opening time, rating, price, or booking. The application uses provider results when available, marks estimates and missing information, and lets deterministic code decide whether hard constraints pass.

## 2. Product goals

The application aims to:

1. Make a trip request easy to enter: origin, optional ending point and mandatory stops, dates, days, travelers, budget, driving limit, interests, and cost assumptions.
2. Research destinations and attractions near the trip area.
3. Use actual route-provider estimates to assess geographic feasibility.
4. Produce an explainable category-by-category budget.
5. Create a day-by-day itinerary and verify it against the request.
6. Explain warnings, assumptions, unavailable data, and revisions.
7. Save a trip and let the traveler modify it incrementally.
8. Keep tests repeatable without network access.

### Out of scope

The system is a planner, not a booking service. It does not reserve lodging, purchase tickets, guarantee venue availability, provide turn-by-turn navigation, or promise current opening hours. Authentication and per-user trip privacy are also not implemented yet.

## 3. Typical user journey

1. The traveler enters locations, dates, group size, budget, interests, daily driving limit, and optional cost assumptions.
2. The backend validates and bounds the request.
3. The workflow searches for candidate destinations, requests routes if a route provider is enabled, optionally checks weather, and calculates a budget.
4. It generates a daily schedule from the researched places and validated trip data.
5. A separate verifier checks hard requirements and reports missing or unavailable evidence.
6. The trip is saved, and the interface displays the itinerary, route metrics, budget, sources, warnings, and validation findings.
7. The traveler may say something like “reduce my budget” or “replace the second stop.” The backend interprets that as a structured edit, keeps unchanged requirements, recomputes dependent sections, verifies again, and records a revision.

The progress display is driven by actual LangGraph node events, not a timer or simulated stage sequence.

## 4. Architecture

```mermaid
flowchart LR
  Browser[React + Vite + Leaflet] -->|JSON / SSE| API[FastAPI]
  API --> Validation[Request validation and limits]
  Validation --> Planner[LangGraph workflow]
  Planner --> Research[Places adapter]
  Planner --> Routing[Route adapter]
  Planner --> Weather[Weather adapter]
  Planner --> Costs[Deterministic budget service]
  Planner --> Text[Optional Groq model]
  API --> Store[Trip persistence service]
  Store --> DB[(SQLite locally / PostgreSQL deployed)]
  API --> Telemetry[Sanitized run records and evaluation]
  Research --> Geo[Geoapify / Google Places / OpenStreetMap]
  Routing --> Geo
  Weather --> Forecast[Open-Meteo]
```

### Main components

- **React frontend:** request form, streamed planning stages, saved-trip loading, day cards, map markers, budget display, warnings, and a natural-language modification form.
- **FastAPI backend:** validated endpoints, CORS policy, request-size and rate controls, provider configuration, and persistence.
- **LangGraph:** coordinates research, routing, weather, budget, itinerary text, verification, and bounded revisions through typed state.
- **Provider adapters:** translate external API responses into validated internal records. They report no results, timeouts, rate limits, and provider errors explicitly.
- **Deterministic services:** route feasibility and all financial arithmetic remain code-owned and authoritative.
- **SQLAlchemy and Alembic:** persist trips, destinations, itinerary days, budget items, and plan revisions.
- **Evaluation and observability:** run fixed scenarios, record workflow outcomes and tool/model counts, and avoid logging request text or credentials.

## 5. Planning workflow

The full planning graph uses these nodes:

1. **Validate request:** normalize and validate user inputs; identify hard requirements and preferences.
2. **Destination research:** search the configured places provider, validate returned names and coordinates, retain source links and retrieval timestamps, and rank candidates against preferences.
3. **Route planning:** request provider routes for the origin, end point, and stops. Keep route distances and durations as structured provider data.
4. **Weather lookup:** optionally request available forecasts for trip dates. Dates outside the provider forecast horizon remain unavailable.
5. **Budget calculation:** compute category totals, assumptions, per-person cost, and remaining budget deterministically.
6. **Itinerary generation:** organize activities by day using researched candidates and route information. The optional LLM may help write or rank text, but does not decide route metrics or totals.
7. **Independent verification:** produce structured `passed`, `failed`, `unverified`, or advisory findings for constraints and missing evidence.
8. **Bounded revision:** route, budget, or itinerary can return to a relevant planning node when a supported correction is possible.
9. **Format and persist:** return the plan and structured validation, and save it with revision information.

The verifier is the decision point. It may keep a passing plan, route back for an allowed revision, or stop with an unresolved finding and an explanation. Retry and model/tool-call limits prevent open-ended loops and unexpected usage. Unavailable provider results do not silently cause mock results to appear in live mode.

Hard requirements include dates and trip duration, mandatory stops, a maximum daily driving time, and the budget limit. Preferences such as photography or food guide place selection and prose, but do not override hard requirements.

## 6. Destination and route data

### Destination research

Geoapify Places can be selected with `PLACES_PROVIDER=geoapify` and a backend-only `GEOAPIFY_API_KEY`. Searches use attraction, sightseeing, entertainment, nature, and park categories; food-focused interests add restaurant and café categories. Provider-tagged private homes and some infrastructure or cemetery results are filtered. Because these checks depend on OpenStreetMap tags, bad or incomplete tags can still affect relevance.

Each accepted result includes its name, coordinates, available address/category metadata, source link, retrieval timestamp, provider name, and attribution. The system does not claim ratings or opening hours unless returned by a source. Other supported modes include mock data for tests/demo, Google Places, and public OpenStreetMap services, subject to their keys, policies, quotas, and availability.

### Route planning

Geoapify Routing can be enabled with `ROUTE_PROVIDER=geoapify` and the same Geoapify project key. The adapter geocodes route points and requests car-route legs. It returns distance in meters and duration in seconds, with provider/source and retrieval metadata. Mandatory stops are preserved; the route planner can order supported optional stops to reduce detours.

The route service checks daily driving limits and flags routes or legs that cannot fit the requested day count. It distinguishes driving time from activity time and suggested breaks. If a route request fails or times out, route data remains unavailable and verification explains the reason. The adapter allows up to 30 seconds for its routing request. Provider route estimates are not date-specific traffic predictions, and route geometry is not used to draw a fabricated line on the map.

### Weather

Weather is optional. Open-Meteo can supply forecasts for eligible coordinates and dates within its forecast horizon. The plan identifies source and retrieval time; unavailable dates do not get a fabricated forecast. Weather suggestions are planning alternatives, not guarantees of local conditions.

## 7. Budget model

Budget arithmetic is deterministic and produces a category breakdown with quantities, unit prices, sources, assumptions, and estimate status.

| Category | Main inputs |
|---|---|
| Fuel | Provider route distance, vehicle mileage, fuel price |
| Tolls and parking | User allowance or supported provider data |
| Accommodation | Nights, rooms, nightly room rate |
| Food | Travelers, days, per-person daily allowance |
| Activities | Known provider prices or clearly labeled estimate |
| Contingency | Configurable percentage or fixed amount |

The result includes total, per-person cost, remaining budget, and an over-budget flag when the total can be calculated. Shared costs such as fuel and rooms are counted once, not once per traveler. Per-person categories scale by traveler count. If route distance is unavailable, fuel and a complete total are not presented as confirmed. Missing prices are explained rather than silently treated as known.

## 8. Natural-language trip changes

The modification endpoint loads the current saved trip and converts the user’s text into a validated structured change. It preserves fields that were not changed. When a request is ambiguous or contradictory, the API asks for clarification and leaves the saved plan intact.

The workflow recalculates affected dependencies rather than always restarting from the beginning:

| Change | Recalculated sections |
|---|---|
| Budget or cost assumption | Budget and verification; itinerary only if a supported budget revision requires it |
| Maximum driving time | Route, budget, itinerary, and verification |
| Destination or interest | Research, route, weather, budget, itinerary, and verification |
| Weather alternative for a day | Weather and itinerary for that day, then verification |

Every successful update saves a revision with the previous plan, changes, and verification result. No modification creates a booking or external transaction.

## 9. Persistence and API

Local development defaults to SQLite. Production configuration requires PostgreSQL. Alembic migrations version the schema. A trip is stored with its request and plan, selected destinations, itinerary days, budget data, and revision history. The API has no login or ownership boundary yet; possession of a trip ID should not be treated as authorization.

Main endpoints:

- `GET /api/health` — service and database health.
- `POST /api/trips/plan` — create and save a plan.
- `POST /api/trips/plan/stream` — create a plan and stream real workflow events.
- `GET /api/trips/{trip_id}` — load a saved plan.
- `POST /api/trips/modify` — revise a saved plan.
- `GET /api/trips/{trip_id}/revisions` — inspect prior versions.
- `GET /api/maps/config` and `GET /api/maps/tiles/{z}/{x}/{y}.png` — map configuration and backend-proxied tiles.

## 10. Evaluation and reliability

The offline evaluation uses deterministic assertions and mocked providers. Scenarios include too-low budgets, impossible driving limits, missing place data, provider timeout, uncertain weather, contradictory constraints, and a modification that invalidates the previous route. It measures hard-constraint findings, budget overruns, provider route coverage, completeness, latency, call counts, and revision outcomes. Subjective model scores do not determine pass/fail.

Runtime records include workflow node outcomes, failures, retries, timing, call counts, and model/prompt versions. They omit request text, destination names, provider payloads, and secrets. The current LLM wrapper reports call volume, not reliable token-level or monetary cost.

The baseline report is at `backend/evaluations/baseline.json`. The current checked-in scenario suite passes 8/8 scenario checks; its rates describe a small simulated suite, not live production quality. Run instructions are in the README.

## 11. Local setup and configuration

Requirements: Python 3.11+, Node.js 20+, and npm.

```bash
# Terminal 1
cd backend
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
alembic upgrade head
uvicorn app.main:app --reload
```

```bash
# Terminal 2
cd frontend
npm ci
npm run dev
```

With the backend virtual environment active, run tests from `backend/`:

```bash
python -m pytest tests -q
```

The default configuration is mock mode and needs no external key. Common settings are `APP_ENV`, `LLM_PROVIDER`, `GROQ_API_KEY`, `PLACES_PROVIDER`, `GEOAPIFY_API_KEY`, `ROUTE_PROVIDER`, `WEATHER_PROVIDER`, `DATABASE_URL`, `FRONTEND_ORIGIN`, and `VITE_API_BASE`. Only backend settings may contain secrets; `VITE_API_BASE` is a public URL.

## 12. Security and deployment considerations

Production settings require a public, exact frontend origin and PostgreSQL. The backend applies request validation and size limits, CORS restrictions, rate limits, generic unexpected-error responses, and backend-only provider keys. For a simple portfolio deployment, use a static React host, one FastAPI container, and managed PostgreSQL, with the platform providing TLS and secret storage. The Docker entrypoint runs migrations before starting the API; `/api/health` is the health check.

Current constraints to address before multi-user production:

- Implement authentication and trip ownership checks.
- Replace in-memory rate limiting with edge or shared rate limiting before running multiple instances.
- Configure backups, durable logs, provider quotas, and production secrets in the host.
- Review provider terms and attribution for the intended deployment and usage.

The app does not include committed screenshots yet. Live provider behavior depends on configured keys, quota, network access, and source completeness.
