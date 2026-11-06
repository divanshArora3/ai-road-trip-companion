import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'

const API_ROOT = import.meta.env.VITE_API_BASE || '/api'
const TRIPS_API = `${API_ROOT}/trips`
const COST_FIELDS = [
  'vehicle_mileage_kmpl', 'fuel_price_inr_per_litre', 'rooms',
  'accommodation_rate_inr_per_room_per_night', 'tolls_parking_inr_per_day',
  'food_allowance_inr_per_person_per_day', 'activities_allowance_inr_per_person_per_day',
  'contingency_percent'
]
const STAGE_LABELS = {
  validate_request: 'Validating trip request',
  destination_ranking: 'Researching destinations',
  route_planning: 'Calculating routes',
  weather_forecast: 'Checking weather information',
  calculate_budget: 'Calculating budget',
  itinerary_generation: 'Building day-by-day itinerary',
  verify_plan: 'Verifying constraints',
  revise_route: 'Revising route',
  revise_budget: 'Revising budget',
  revise_itinerary: 'Revising itinerary',
  format_response: 'Saving the completed plan'
}

function dateInDays(days) {
  const date = new Date()
  date.setDate(date.getDate() + days)
  return date.toISOString().slice(0, 10)
}

function defaultForm() {
  return {
    origin: 'Bengaluru', end_location: '', mandatory_stops: '', start_date: dateInDays(14),
    duration_days: 3, travelers: 2, budget_inr: 12000,
    interests: 'scenic drives, mountains, photography, food', max_driving_hours_per_day: 5,
    vehicle_mileage_kmpl: 15, fuel_price_inr_per_litre: 105, rooms: 1,
    accommodation_rate_inr_per_room_per_night: 1800, tolls_parking_inr_per_day: 250,
    food_allowance_inr_per_person_per_day: 650, activities_allowance_inr_per_person_per_day: 400,
    contingency_percent: 10
  }
}

const money = value => value == null
  ? 'Unavailable'
  : new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 }).format(value)

async function readJson(response) {
  const data = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(data.detail || `Request failed (${response.status}).`)
  return data
}

function formFromPlan(plan) {
  const saved = plan.request_snapshot || {}
  const form = { ...defaultForm() }
  for (const key of Object.keys(form)) {
    if (saved[key] != null) form[key] = Array.isArray(saved[key]) ? saved[key].join(', ') : saved[key]
  }
  form.end_location = saved.end_location || ''
  form.mandatory_stops = (saved.mandatory_stops || []).join(', ')
  form.interests = (saved.interests || []).join(', ')
  return form
}

export default function App() {
  const [form, setForm] = useState(defaultForm)
  const [result, setResult] = useState(null)
  const [loading, setLoading] = useState(false)
  const [progress, setProgress] = useState([])
  const [error, setError] = useState('')
  const [restoreNotice, setRestoreNotice] = useState('')
  const [savedTripId, setSavedTripId] = useState('')
  const [modificationText, setModificationText] = useState('')
  const [modificationNotice, setModificationNotice] = useState('')
  const [modifying, setModifying] = useState(false)

  const loadSavedTrip = useCallback(async (tripId, announce = true) => {
    if (!tripId.trim()) return
    setRestoreNotice('')
    try {
      const response = await fetch(`${TRIPS_API}/${encodeURIComponent(tripId.trim())}`)
      const plan = await readJson(response)
      setResult(plan)
      setForm(formFromPlan(plan))
      setSavedTripId(plan.trip_id)
      window.localStorage.setItem('roadwise_trip_id', plan.trip_id)
      if (announce) setRestoreNotice(`Loaded saved trip ${plan.trip_id}.`)
      setError('')
    } catch (loadError) {
      setRestoreNotice(loadError.message)
    }
  }, [])

  useEffect(() => {
    const tripId = window.localStorage.getItem('roadwise_trip_id')
    if (tripId) {
      setSavedTripId(tripId)
      loadSavedTrip(tripId, false).catch(() => {})
    }
  }, [loadSavedTrip])

  function update(key, value) {
    setForm(previous => ({ ...previous, [key]: value }))
  }

  function buildPayload() {
    const payload = { ...form }
    for (const key of [
      'duration_days', 'travelers', 'budget_inr', 'max_driving_hours_per_day', ...COST_FIELDS
    ]) payload[key] = Number(payload[key])
    payload.interests = form.interests.split(',').map(value => value.trim()).filter(Boolean)
    payload.mandatory_stops = form.mandatory_stops.split(',').map(value => value.trim()).filter(Boolean)
    payload.end_location = form.end_location.trim() || null
    return payload
  }

  function acceptStreamEvent(eventName, data) {
    if (eventName === 'stage') setProgress(previous => [...previous, data])
    if (eventName === 'complete') {
      setResult(data)
      setSavedTripId(data.trip_id)
      window.localStorage.setItem('roadwise_trip_id', data.trip_id)
    }
    if (eventName === 'error') setError(data.detail || 'Trip planning failed.')
  }

  async function submit(event) {
    event.preventDefault()
    setLoading(true)
    setError('')
    setResult(null)
    setProgress([])
    setModificationNotice('')
    try {
      const response = await fetch(`${TRIPS_API}/plan/stream`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
        body: JSON.stringify(buildPayload())
      })
      if (!response.ok || !response.body) {
        const data = await response.json().catch(() => ({}))
        throw new Error(data.detail || 'Could not connect to the trip planner.')
      }
      const reader = response.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''
      let receivedPlan = false
      let receivedError = false
      while (true) {
        const { done, value } = await reader.read()
        buffer += decoder.decode(value || new Uint8Array(), { stream: !done }).replaceAll('\r', '')
        let boundary
        while ((boundary = buffer.indexOf('\n\n')) >= 0) {
          const block = buffer.slice(0, boundary)
          buffer = buffer.slice(boundary + 2)
          const eventName = block.split('\n').find(line => line.startsWith('event:'))?.slice(6).trim()
          const data = block.split('\n').filter(line => line.startsWith('data:')).map(line => line.slice(5).trim()).join('\n')
          if (!eventName || !data) continue
          const parsed = JSON.parse(data)
          acceptStreamEvent(eventName, parsed)
          if (eventName === 'complete') receivedPlan = true
          if (eventName === 'error') receivedError = true
        }
        if (done) break
      }
      if (!receivedPlan && !receivedError) setError('The planning stream ended before a saved plan was returned.')
    } catch (requestError) {
      setError(`${requestError.message} Check that the FastAPI backend is running.`)
    } finally {
      setLoading(false)
    }
  }

  async function submitModification(event) {
    event.preventDefault()
    if (!result) return
    setModifying(true)
    setModificationNotice('')
    try {
      const response = await fetch(`${TRIPS_API}/modify`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ trip_id: result.trip_id, modification: modificationText })
      })
      const data = await readJson(response)
      if (data.clarification_required) {
        setModificationNotice(data.clarification_question)
      } else {
        setResult(data.trip)
        setForm(formFromPlan(data.trip))
        setSavedTripId(data.trip.trip_id)
        window.localStorage.setItem('roadwise_trip_id', data.trip.trip_id)
        setModificationText('')
        setModificationNotice(`Updated: ${data.changes.join(' ')} Recalculated: ${data.recalculated_steps.join(', ')}.`)
      }
    } catch (requestError) {
      setModificationNotice(`${requestError.message} Check that the FastAPI backend is running.`)
    } finally {
      setModifying(false)
    }
  }

  const lastProgressEvent = progress.at(-1)
  const currentStage = lastProgressEvent?.state === 'started' ? lastProgressEvent : null
  const providerBadge = result?.route?.status === 'available'
    ? 'LIVE ROAD ROUTE'
    : ['google_places', 'openstreetmap', 'geoapify'].includes(result?.data_mode)
      ? 'LIVE PLACE RESULTS' : 'DEMO / ESTIMATES'

  return (
    <main className="app-shell">
      <header className="topbar">
        <a className="brand" href="#top" aria-label="Roadwise home"><span className="brand-icon">R</span><span>roadwise<small>ROAD TRIP PLANNER</small></span></a>
        <div className="saved-trip-load">
          <label className="sr-only" htmlFor="saved-trip-id">Saved trip ID</label>
          <input id="saved-trip-id" value={savedTripId} onChange={event => setSavedTripId(event.target.value)} placeholder="Paste a saved trip ID" />
          <button type="button" className="button button-quiet" onClick={() => loadSavedTrip(savedTripId)}>Load trip</button>
        </div>
        <span className={`data-badge ${result ? 'is-ready' : ''}`}><i />{providerBadge}</span>
      </header>

      <section className="hero" id="top">
        <div className="hero-copy">
          <p className="eyebrow">A BETTER WAY TO GET THERE</p>
          <h1>Make room for<br /><em>the long way.</em></h1>
          <p>Plan a road trip around your dates, people, budget, and the places you want to find along the way.</p>
        </div>
        <div className="hero-note"><span className="hero-note-icon">↗</span><span>Research-backed places<br />Clear route and cost assumptions</span></div>
      </section>

      {restoreNotice && <p className="inline-notice" role="status">{restoreNotice}</p>}

      <div className="planner-layout">
        <aside className="request-column">
          <form className="request-card" onSubmit={submit}>
            <div className="card-heading"><div><p className="eyebrow">01 / TRIP DETAILS</p><h2>Start with the basics</h2></div><span className="step-count">01</span></div>
            <p className="section-help">Values in this form are sent as your trip inputs. Change the estimates to fit your plans.</p>
            <label>Starting point<input name="origin" autoComplete="address-level2" value={form.origin} onChange={event => update('origin', event.target.value)} minLength="2" maxLength="120" required /></label>
            <label>Ending point <span className="optional">optional</span><input name="end_location" value={form.end_location} onChange={event => update('end_location', event.target.value)} placeholder="Leave blank for a round trip" /></label>
            <label>Must-visit stops <span className="optional">optional</span><input value={form.mandatory_stops} onChange={event => update('mandatory_stops', event.target.value)} placeholder="Separate stops with commas" /><small>These are treated as required route stops.</small></label>
            <div className="form-grid">
              <label>Start date<input type="date" value={form.start_date} onChange={event => update('start_date', event.target.value)} required /></label>
              <label>Days<input type="number" min="1" max="14" value={form.duration_days} onChange={event => update('duration_days', event.target.value)} required /></label>
              <label>Travelers<input type="number" min="1" max="20" value={form.travelers} onChange={event => update('travelers', event.target.value)} required /></label>
              <label>Budget (₹)<input type="number" min="1" max="10000000" value={form.budget_inr} onChange={event => update('budget_inr', event.target.value)} required /></label>
              <label>Max driving / day<input type="number" min="0.5" max="12" step="0.5" value={form.max_driving_hours_per_day} onChange={event => update('max_driving_hours_per_day', event.target.value)} required /></label>
              <label>Interests<input value={form.interests} onChange={event => update('interests', event.target.value)} placeholder="Food, views, art" required /></label>
            </div>
            <details className="assumption-details">
              <summary>Budget assumptions</summary>
              <div className="form-grid assumption-grid">
                <label>Mileage (km/l)<input type="number" min="1.01" max="100" step="0.01" value={form.vehicle_mileage_kmpl} onChange={event => update('vehicle_mileage_kmpl', event.target.value)} required /></label>
                <label>Fuel price (₹/l)<input type="number" min="0.01" max="1000" step="0.01" value={form.fuel_price_inr_per_litre} onChange={event => update('fuel_price_inr_per_litre', event.target.value)} required /></label>
                <label>Rooms<input type="number" min="1" max="20" value={form.rooms} onChange={event => update('rooms', event.target.value)} required /></label>
                <label>Room rate / night<input type="number" min="0" step="0.01" value={form.accommodation_rate_inr_per_room_per_night} onChange={event => update('accommodation_rate_inr_per_room_per_night', event.target.value)} required /></label>
                <label>Tolls & parking / day<input type="number" min="0" step="0.01" value={form.tolls_parking_inr_per_day} onChange={event => update('tolls_parking_inr_per_day', event.target.value)} required /></label>
                <label>Food / person / day<input type="number" min="0" step="0.01" value={form.food_allowance_inr_per_person_per_day} onChange={event => update('food_allowance_inr_per_person_per_day', event.target.value)} required /></label>
                <label>Activities / person / day<input type="number" min="0" step="0.01" value={form.activities_allowance_inr_per_person_per_day} onChange={event => update('activities_allowance_inr_per_person_per_day', event.target.value)} required /></label>
                <label>Contingency (%)<input type="number" min="0" max="100" value={form.contingency_percent} onChange={event => update('contingency_percent', event.target.value)} required /></label>
              </div>
            </details>
            <button className="button button-primary plan-button" type="submit" disabled={loading}>
              {loading ? 'Planning your trip…' : 'Build my trip'} <span aria-hidden="true">↗</span>
            </button>
            <p className="field-footnote">Budget totals and route feasibility are calculated by the backend. Unavailable live data stays marked unavailable.</p>
          </form>
        </aside>

        <section className="results-column" aria-label="Trip plan results" aria-live="polite">
          {loading && <PlanningState progress={progress} currentStage={currentStage} />}
          {error && !loading && <div className="state-card error-card" role="alert"><span className="state-icon">!</span><div><p className="eyebrow">PLANNING COULD NOT FINISH</p><h2>We couldn’t build this plan.</h2><p>{error}</p><button className="button button-quiet" type="button" onClick={() => setError('')}>Return to trip form</button></div></div>}
          {!loading && !error && !result && <EmptyState />}
          {!loading && !error && result && <TripResult
            result={result} modificationText={modificationText} setModificationText={setModificationText}
            modificationNotice={modificationNotice} onModify={submitModification} modifying={modifying}
          />}
        </section>
      </div>
      <footer className="footer"><span>ROADWISE</span><span>Plan with care. Leave room to discover.</span></footer>
    </main>
  )
}

function EmptyState() {
  return <div className="state-card empty-state"><div className="empty-illustration"><span>01</span><i /><span>02</span><i /><span>03</span></div><p className="eyebrow">YOUR TRIP WILL TAKE SHAPE HERE</p><h2>One thoughtful plan,<br />from first mile to last.</h2><p>Submit your trip details to see researched places, route information, the budget breakdown, and planning checks.</p></div>
}

function PlanningState({ progress, currentStage }) {
  const completed = progress.filter(item => item.state === 'completed')
  return <div className="state-card planning-state" role="status" aria-live="polite">
    <div className="spinner" aria-hidden="true" />
    <p className="eyebrow">LIVE PLANNER STATUS</p>
    <h2>{currentStage ? STAGE_LABELS[currentStage.node] || currentStage.node : 'Connecting to the planner'}</h2>
    <p>These updates arrive from the active planning workflow.</p>
    <ol className="progress-list">
      {completed.map((step, index) => <li className="progress-done" key={`${step.node}-${index}`}><span>✓</span>{STAGE_LABELS[step.node] || step.node}</li>)}
      {currentStage && <li className="progress-current"><span className="progress-dot" />{STAGE_LABELS[currentStage.node] || currentStage.node}</li>}
    </ol>
  </div>
}

function TripResult({ result, modificationText, setModificationText, modificationNotice, onModify, modifying }) {
  const [revisions, setRevisions] = useState([])
  const [revisionError, setRevisionError] = useState('')
  const [showHistory, setShowHistory] = useState(false)
  useEffect(() => {
    let cancelled = false
    setRevisions([])
    setRevisionError('')
    fetch(`${TRIPS_API}/${encodeURIComponent(result.trip_id)}/revisions`)
      .then(readJson)
      .then(items => { if (!cancelled) setRevisions(items) })
      .catch(fetchError => { if (!cancelled) setRevisionError(fetchError.message) })
    return () => { cancelled = true }
  }, [result.trip_id, result.modification_summary?.text, result.summary])

  const route = result.route || {}
  const routeStops = route.ordered_stops || []
  const mapPlaces = useMemo(() => {
    const candidates = routeStops.length ? routeStops : result.destinations || []
    return candidates.filter(item => Number.isFinite(Number(item.latitude)) && Number.isFinite(Number(item.longitude)))
  }, [routeStops, result.destinations])
  const latestRevision = revisions.at(-1)
  const remaining = result.expenses.remaining_budget_inr

  return <article className="trip-result">
    <div className="result-title-row"><div><p className="eyebrow">02 / YOUR PLAN</p><h2>{result.summary}</h2></div><span className={`validation-badge ${result.validation.status}`}>{result.validation.status}</span></div>
    <div className="trip-meta"><span>{formatDate(result.start_date)}</span><i /> <span>{result.duration_days} days</span><i /> <span>{result.travelers} travelers</span><i /> <span>{result.data_mode === 'demo' || result.data_mode === 'groq_demo' ? 'Demo place data' : `Places: ${result.data_mode}`}</span></div>

    <section className="overview-grid" aria-label="Trip overview">
      <div className="metric-card budget-metric"><span>Estimated trip total</span><strong>{money(result.expenses.total_inr)}</strong><small>{result.expenses.within_budget == null ? 'Budget check unavailable' : result.expenses.within_budget ? `Within ${money(result.budget_inr)} budget` : `Over budget by ${money(Math.abs(remaining || 0))}`}</small></div>
      <div className="metric-card"><span>Remaining budget</span><strong>{remaining == null ? 'Unavailable' : money(Math.abs(remaining))}</strong><small>{remaining == null ? 'Cannot be confirmed until all costs are known' : remaining < 0 ? 'Amount over your limit' : 'After estimated trip costs'}</small></div>
      <div className="metric-card"><span>Road distance</span><strong>{route.total_distance_meters == null ? 'Unavailable' : `${(route.total_distance_meters / 1000).toFixed(1)} km`}</strong><small>{route.provider ? `Source: ${route.provider}` : route.reason || 'Live route data unavailable'}</small></div>
      <div className="metric-card"><span>Driving time</span><strong>{route.total_driving_duration_seconds == null ? 'Unavailable' : formatDuration(route.total_driving_duration_seconds)}</strong><small>Driving only; excludes activities and suggested breaks</small></div>
    </section>

    {result.modification_summary && <p className="change-summary"><strong>Latest update</strong> {result.modification_summary.changes?.join(' ')} <span>Recalculated: {result.modification_summary.recalculated_steps?.join(', ')}</span></p>}

    <MapPanel route={route} places={result.destinations || []} mapPlaces={mapPlaces} />

    <section className="content-section">
      <div className="section-heading"><div><p className="eyebrow">THE ROUTE</p><h3>Day-by-day</h3></div>{route.feasibility_status && <span className={`status-chip ${route.feasibility_status}`}>{route.feasibility_status} route</span>}</div>
      {(!result.itinerary || result.itinerary.length === 0) && <p className="unavailable-note">No itinerary days were returned.</p>}
      <div className="itinerary-list">
        {(result.itinerary || []).map(day => <DayCard day={day} routeAvailable={route.status === 'available'} dataMode={result.data_mode} key={day.day} />)}
      </div>
      {route.status === 'available' && <p className="source-note">Road distances and durations are provider estimates from {route.provider}. {route.date_specific_traffic_reason}</p>}
      {route.status !== 'available' && <p className="unavailable-note">{route.reason || 'Live road distances and driving durations are unavailable.'} No route duration is inferred from destination samples.</p>}
    </section>

    <section className="content-section budget-section">
      <div className="section-heading"><div><p className="eyebrow">THE NUMBERS</p><h3>Budget breakdown</h3></div><span className="per-person">{result.expenses.per_person_inr == null ? 'Per-person total unavailable' : `${money(result.expenses.per_person_inr)} / person`}</span></div>
      <div className="budget-lines">
        {Object.entries(result.expenses.categories || {}).map(([category, item]) => <div className="budget-line" key={category}>
          <div className="budget-line-main"><span className="category-dot" /><div><strong>{category.replaceAll('_', ' ')}</strong><small>{item.assumptions || 'Assumptions not supplied.'}</small><SourceTag source={item.source} /></div></div>
          <strong className="line-amount">{money(item.amount_inr)}</strong>
        </div>)}
        <div className="budget-total"><div><strong>Total estimate</strong><small>{result.expenses.estimate_status?.replaceAll('_', ' ') || 'status unavailable'} · {result.expenses.currency}</small></div><strong>{money(result.expenses.total_inr)}</strong></div>
        <div className="budget-remaining"><span>{remaining == null ? 'Remaining balance unavailable' : remaining >= 0 ? 'Remaining after estimate' : 'Over budget by'}</span><strong>{remaining == null ? 'Unavailable' : money(Math.abs(remaining))}</strong></div>
      </div>
      {(result.expenses.assumptions || []).map((assumption, index) => <p className="assumption-note" key={index}>{assumption}</p>)}
      <p className="source-note">Shared vehicle, toll/parking, and lodging estimates are counted once. Per-person food and activity allowances scale by traveler count.</p>
    </section>

    <section className="content-section">
      <div className="section-heading"><div><p className="eyebrow">RESEARCH</p><h3>Destinations</h3></div><span className="section-count">{(result.destinations || []).length} results</span></div>
      {(result.destinations || []).length === 0 && <p className="unavailable-note">Destination research returned no locations.</p>}
      <div className="destination-list">{(result.destinations || []).map((place, index) => <DestinationCard place={place} index={index} key={place.provider_id || `${place.name}-${index}`} />)}</div>
    </section>

    <section className="content-section verification-section">
      <div className="section-heading"><div><p className="eyebrow">INDEPENDENT CHECK</p><h3>Plan verification</h3></div><span className={`validation-badge ${result.validation.status}`}>{result.validation.status}</span></div>
      <div className="findings-list">
        {(result.validation.constraints || []).map(item => <div className={`finding ${item.status}`} key={item.code}><span className="finding-mark" aria-hidden="true">{item.status === 'passed' ? '✓' : item.status === 'failed' ? '!' : '·'}</span><div><strong>{item.category} · {item.status}</strong><p>{item.message}</p>{item.action && <small>Next: {item.action}</small>}</div></div>)}
      </div>
      {result.validation.revision_history?.length > 0 && <div className="workflow-revisions"><strong>Planner adjustments</strong>{result.validation.revision_history.map((note, index) => <p key={index}>{note}</p>)}</div>}
      {result.warnings?.length > 0 && <details className="warning-details"><summary>Warnings and information ({result.warnings.length})</summary>{result.warnings.map((warning, index) => <p key={index}>{warning}</p>)}</details>}
    </section>

    <section className="content-section saved-history">
      <div className="section-heading"><div><p className="eyebrow">SAVED PLAN</p><h3>Revision history</h3></div><span className="section-count">{revisions.length} revisions</span></div>
      {revisionError && <p className="unavailable-note">Could not load revision history: {revisionError}</p>}
      {!revisionError && revisions.length === 0 && <p className="source-note">This saved plan has not been modified yet. Its first update will appear here.</p>}
      {latestRevision && <div className="revision-compare"><strong>Latest revision {latestRevision.revision_number}</strong><p>Budget: {money(latestRevision.previous_plan?.budget_inr)} → {money(result.budget_inr)} · Verification before: {latestRevision.verification_result?.status || 'unavailable'} · now: {result.validation.status}</p><p>{(latestRevision.changes || []).join(' ')}</p></div>}
      {revisions.length > 1 && <button className="text-button" type="button" onClick={() => setShowHistory(value => !value)} aria-expanded={showHistory}>{showHistory ? 'Hide older revisions' : 'Review all revisions'}</button>}
      {showHistory && <ol className="revision-list">{revisions.slice(0, -1).reverse().map(revision => <li key={revision.revision_number}><strong>Revision {revision.revision_number}</strong><span>{revision.created_at ? formatDateTime(revision.created_at) : 'Timestamp unavailable'}</span><p>Previous budget: {money(revision.previous_plan?.budget_inr)} · Verification: {revision.verification_result?.status || 'unavailable'}</p><p>{(revision.changes || []).join(' ')}</p></li>)}</ol>}
    </section>

    <form className="modify-panel" onSubmit={onModify}>
      <div><p className="eyebrow">KEEP SHAPING THE PLAN</p><h3>What would you like to change?</h3><p>We’ll update the saved trip and recalculate affected details.</p></div>
      <label className="sr-only" htmlFor="trip-modification">Describe your trip change</label>
      <textarea id="trip-modification" value={modificationText} onChange={event => setModificationText(event.target.value)} placeholder="Reduce the budget to ₹9,000, add photography stops, or limit driving to three hours a day." minLength="3" maxLength="1000" required />
      <button className="button button-primary" type="submit" disabled={modifying}>{modifying ? 'Updating saved trip…' : 'Update this trip'} <span aria-hidden="true">↗</span></button>
      {modificationNotice && <p className="inline-notice" role="status">{modificationNotice}</p>}
      <small>Changes are saved only after the backend recalculates and verifies the plan. No bookings are made.</small>
    </form>
  </article>
}

function MapPanel({ route, places, mapPlaces }) {
  const elementRef = useRef(null)
  const [config, setConfig] = useState(null)
  const [mapError, setMapError] = useState('')
  useEffect(() => {
    let cancelled = false
    fetch(`${API_ROOT}/maps/config`).then(readJson).then(value => { if (!cancelled) setConfig(value) }).catch(() => { if (!cancelled) setConfig({ configured: false }) })
    return () => { cancelled = true }
  }, [])

  useEffect(() => {
    if (!config?.configured || mapPlaces.length === 0 || !elementRef.current) return
    let map
    let cancelled = false
    setMapError('')
    try {
      map = L.map(elementRef.current, { scrollWheelZoom: false, zoomControl: true, attributionControl: true })
      L.tileLayer(`${API_ROOT}/maps/tiles/{z}/{x}/{y}.png`, {
        maxZoom: 20,
        attribution: '<a href="https://www.geoapify.com/" target="_blank" rel="noreferrer">Geoapify</a> | © <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap contributors</a>',
        errorTileUrl: ''
      }).addTo(map)
      const bounds = []
      mapPlaces.forEach((place, index) => {
        const latlng = [Number(place.latitude), Number(place.longitude)]
        bounds.push(latlng)
        const isStart = place.stop_type === 'origin' || place.stop_type === 'end'
        const marker = L.circleMarker(latlng, {
          radius: isStart ? 8 : 7,
          color: isStart ? '#315d4c' : '#c76a42',
          weight: 2,
          fillColor: isStart ? '#d7e4d4' : '#f3c2a8',
          fillOpacity: 1
        }).addTo(map)
        const popup = document.createElement('div')
        const title = document.createElement('strong')
        title.textContent = `${isStart ? 'Start / end' : `Stop ${index + 1}`} · ${place.name}`
        popup.append(title)
        const subtitle = document.createElement('div')
        subtitle.textContent = `${latlng[0].toFixed(4)}, ${latlng[1].toFixed(4)}`
        popup.append(subtitle)
        marker.bindPopup(popup)
      })
      if (bounds.length === 1) map.setView(bounds[0], 9)
      else map.fitBounds(bounds, { padding: [28, 28], maxZoom: 10 })
      const onTileError = () => { if (!cancelled) setMapError('Map tiles could not be loaded. Check the backend Geoapify map key and provider availability.') }
      map.on('tileerror', onTileError)
    } catch {
      setMapError('The map could not be initialized in this browser.')
    }
    return () => { cancelled = true; map?.remove() }
  }, [config, mapPlaces, route])

  return <section className="map-section" aria-label="Trip map">
    <div className="map-heading"><div><p className="eyebrow">GEOGRAPHY</p><h3>Places on the map</h3></div><span className="map-label">{config?.configured ? 'GEOAPIFY MAP' : 'MAP UNAVAILABLE'}</span></div>
    {mapPlaces.length > 0 && config?.configured
      ? <><div className="map-canvas" ref={elementRef} role="application" aria-label="Map showing trip start, end, and route stops" />{mapError && <p className="map-error" role="status">{mapError}</p>}<p className="map-disclosure">Pins use provider-returned coordinates. Road geometry is not provided for drawing a verified road line.</p></>
      : <div className="map-placeholder"><span className="map-placeholder-icon">⌖</span><p>{!config ? 'Checking map availability…' : !config.configured ? 'Configure GEOAPIFY_API_KEY on the backend to enable Geoapify map tiles.' : 'This plan has no verified coordinates to place on a map.'}</p><small>{places.length > 0 ? 'Destination names are available, but coordinates were not returned.' : 'Only provider-returned coordinates are shown on the map.'}</small></div>}
  </section>
}

function DayCard({ day, routeAvailable, dataMode }) {
  const legs = day.route_legs || []
  const illustrative = !routeAvailable && ['demo', 'groq_demo'].includes(dataMode)
  const drivingLabel = day.estimated_driving_hours == null
    ? 'Driving time unavailable'
    : routeAvailable
      ? `${day.estimated_driving_hours} h driving`
      : illustrative
        ? `~${day.estimated_driving_hours} h illustrative drive`
        : 'Driving time unavailable'
  return <article className="day-card">
    <div className="day-index"><span>DAY</span><strong>{String(day.day).padStart(2, '0')}</strong></div>
    <div className="day-body">
      <div className="day-heading"><h4>{day.title}</h4>{day.within_max_driving_time != null && <span className={`status-chip ${day.within_max_driving_time ? 'feasible' : 'infeasible'}`}>{day.within_max_driving_time ? 'Within limit' : 'Limit exceeded'}</span>}</div>
      <div className="day-stats"><span>{day.driving_distance_km == null ? 'Distance unavailable' : `${day.driving_distance_km} km`}</span><i /> <span>{drivingLabel}</span><i /> <span>{day.activity_duration_hours == null ? 'Activity time not estimated' : `${day.activity_duration_hours} h activities`}</span></div>
      {day.suggested_rest_break_count > 0 && <p className="rest-note">Suggested rest: {day.suggested_rest_break_count} × {day.suggested_rest_break_minutes || 15} min. Breaks are separate from driving time.</p>}
      {legs.length > 0 && <div className="leg-list">{legs.map(leg => <div className="leg-row" key={`${leg.sequence}-${leg.from_stop}-${leg.to_stop}`}><span className="leg-line" /><div><strong>{leg.from_stop} <span aria-hidden="true">→</span> {leg.to_stop}</strong><small>{leg.distance == null ? 'Distance unavailable' : `${(leg.distance / 1000).toFixed(1)} km`} · {leg.duration == null ? 'Driving time unavailable' : formatDuration(leg.duration)} · {leg.source_provider}</small></div></div>)}</div>}
      <div className="activity-list">{(day.stops || []).map((stop, index) => <div className="activity-row" key={`${stop.name}-${index}`}><span className="activity-marker" /><div><strong>{stop.name}</strong><p>{stop.reason}</p>{stop.data_status && <small>{describeDataStatus(stop.data_status)}</small>}</div></div>)}</div>
    </div>
  </article>
}

function DestinationCard({ place, index }) {
  const dataLabel = describeDataStatus(place.data_status)
  return <article className="destination-card"><span className="destination-index">{String(index + 1).padStart(2, '0')}</span><div className="destination-info"><div className="destination-title"><h4>{place.name}</h4><SourceTag source={place.provider} /></div>{place.primary_type && <p>{place.primary_type.replaceAll('_', ' ')}</p>}{place.address && <p>{place.address}</p>}
    {place.latitude != null && place.longitude != null && <small>Coordinates: {place.latitude}, {place.longitude}</small>}
    {place.rating != null && <p>Rating {place.rating}/5 · {place.user_rating_count ?? 'Review count unavailable'}</p>}
    {place.source_url && <a href={place.source_url} target="_blank" rel="noreferrer">Open provider source ↗</a>}
    {place.retrieved_at && <small>Retrieved {formatDateTime(place.retrieved_at)}</small>}
    <span className={`data-status ${place.data_status === 'mock_example' ? 'estimated' : 'verified'}`}>{dataLabel}</span>
  </div></article>
}

function SourceTag({ source }) {
  const value = source || 'source unavailable'
  const estimated = value === 'estimate' || value === 'mock' || value.includes('estimate')
  return <span className={`source-tag ${estimated ? 'estimated' : ''}`}>{value.replaceAll('_', ' ')}</span>
}

function describeDataStatus(status) {
  if (status === 'mock_example') return 'Illustrative demo entry · not provider-verified'
  if (status === 'geoapify_route_result') return 'Geoapify route result'
  if (!status) return 'Provider status unavailable'
  return status.replaceAll('_', ' ')
}

function formatDuration(seconds) {
  const totalMinutes = Math.round(seconds / 60)
  const hours = Math.floor(totalMinutes / 60)
  const minutes = totalMinutes % 60
  return hours ? `${hours} h ${minutes} min` : `${minutes} min`
}

function formatDate(value) {
  if (!value) return 'Date unavailable'
  return new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium' }).format(new Date(`${value}T00:00:00`))
}

function formatDateTime(value) {
  const parsed = new Date(value)
  return Number.isNaN(parsed.getTime()) ? 'Timestamp unavailable' : new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium', timeStyle: 'short' }).format(parsed)
}
