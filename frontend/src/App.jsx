import { useEffect, useState } from 'react'

const API = 'http://127.0.0.1:8000/api/trips/plan'
const MODIFY_API = 'http://127.0.0.1:8000/api/trips/modify'
const GET_TRIP_API = 'http://127.0.0.1:8000/api/trips/'

export default function App() {
  const costInputFields = [
    'vehicle_mileage_kmpl', 'fuel_price_inr_per_litre', 'rooms',
    'accommodation_rate_inr_per_room_per_night', 'tolls_parking_inr_per_day',
    'food_allowance_inr_per_person_per_day', 'activities_allowance_inr_per_person_per_day',
    'contingency_percent'
  ]
  const [form, setForm] = useState({
    origin: 'Bengaluru',
    end_location: '',
    mandatory_stops: '',
    start_date: '2026-11-14',
    duration_days: 3,
    travelers: 2,
    budget_inr: 12000,
    interests: 'scenic drives, mountains, photography, food',
    max_driving_hours_per_day: 5,
    vehicle_mileage_kmpl: 15,
    fuel_price_inr_per_litre: 105,
    rooms: 1,
    accommodation_rate_inr_per_room_per_night: 1800,
    tolls_parking_inr_per_day: 250,
    food_allowance_inr_per_person_per_day: 650,
    activities_allowance_inr_per_person_per_day: 400,
    contingency_percent: 10
  })
  const [result, setResult] = useState(null)
  const [editedCostFields, setEditedCostFields] = useState([])
  const [modificationText, setModificationText] = useState('')
  const [modificationNotice, setModificationNotice] = useState('')
  const [modifying, setModifying] = useState(false)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    const tripId = window.localStorage.getItem('roadwise_trip_id')
    if (!tripId) return
    fetch(`${GET_TRIP_API}${encodeURIComponent(tripId)}`)
      .then(async response => {
        if (response.status === 404) {
          window.localStorage.removeItem('roadwise_trip_id')
          return null
        }
        if (!response.ok) throw new Error('Could not restore your saved trip.')
        return response.json()
      })
      .then(savedTrip => { if (savedTrip) setResult(savedTrip) })
      .catch(error => setError(`${error.message} Check that the FastAPI backend is running on port 8000.`))
  }, [])

  function update(key, value) {
    setForm(prev => ({ ...prev, [key]: value }))
    if (costInputFields.includes(key)) setEditedCostFields(prev => prev.includes(key) ? prev : [...prev, key])
  }

  async function submit(event) {
    event.preventDefault()
    setLoading(true)
    setError('')
    setResult(null)
    setModificationNotice('')
    const payload = {
      ...form,
      duration_days: Number(form.duration_days),
      travelers: Number(form.travelers),
      budget_inr: Number(form.budget_inr),
      max_driving_hours_per_day: Number(form.max_driving_hours_per_day),
      vehicle_mileage_kmpl: Number(form.vehicle_mileage_kmpl),
      fuel_price_inr_per_litre: Number(form.fuel_price_inr_per_litre),
      rooms: Number(form.rooms),
      accommodation_rate_inr_per_room_per_night: Number(form.accommodation_rate_inr_per_room_per_night),
      tolls_parking_inr_per_day: Number(form.tolls_parking_inr_per_day),
      food_allowance_inr_per_person_per_day: Number(form.food_allowance_inr_per_person_per_day),
      activities_allowance_inr_per_person_per_day: Number(form.activities_allowance_inr_per_person_per_day),
      contingency_percent: Number(form.contingency_percent),
      interests: form.interests.split(',').map(s => s.trim()).filter(Boolean),
      end_location: form.end_location.trim() || null,
      mandatory_stops: form.mandatory_stops.split(',').map(s => s.trim()).filter(Boolean)
    }
    costInputFields.forEach(key => {
      if (!editedCostFields.includes(key)) delete payload[key]
    })
    try {
      const response = await fetch(API, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      })
      const data = await response.json()
      if (!response.ok) throw new Error(data.detail || 'Could not plan this trip.')
      setResult(data)
      window.localStorage.setItem('roadwise_trip_id', data.trip_id)
    } catch (e) {
      setError(`${e.message}. Check that the FastAPI backend is running on port 8000.`)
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
      const response = await fetch(MODIFY_API, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ trip_id: result.trip_id, modification: modificationText })
      })
      const data = await response.json()
      if (!response.ok) throw new Error(data.detail || 'Could not modify this trip.')
      if (data.clarification_required) {
        setModificationNotice(data.clarification_question)
      } else {
        setResult(data.trip)
        window.localStorage.setItem('roadwise_trip_id', data.trip.trip_id)
        setModificationText('')
        setModificationNotice(`Updated: ${data.changes.join(' ')} Recalculated: ${data.recalculated_steps.join(', ')}.`)
      }
    } catch (e) {
      setModificationNotice(`${e.message}. Check that the FastAPI backend is running on port 8000.`)
    } finally {
      setModifying(false)
    }
  }

  return (
    <main className="shell">
      <nav className="nav">
        <div className="brand-mark">R</div>
        <div className="brand">roadwise<span> / AI trip companion</span></div>
        <div className="status"><i /> {result?.route?.status === 'available' ? 'LIVE ROUTE PLAN' : ['google_places', 'openstreetmap', 'geoapify'].includes(result?.data_mode) ? 'LIVE PLACE RESULTS' : 'PLANNING PREVIEW'}</div>
      </nav>

      <section className="hero">
        <p className="eyebrow">YOUR NEXT GREAT DRIVE STARTS HERE</p>
        <h1>Less planning.<br /><em>More discovering.</em></h1>
        <p className="hero-copy">Tell us what kind of road trip you want. Roadwise builds a draft plan around your interests, time, and budget.</p>
      </section>

      <section className="workspace">
        <form className="panel form-panel" onSubmit={submit}>
          <div className="panel-heading">
            <div><p className="eyebrow">01 / YOUR JOURNEY</p><h2>Plan your escape</h2></div>
            <span className="step-badge">TRIP INPUT</span>
          </div>

          <label>Starting point
            <input value={form.origin} onChange={e => update('origin', e.target.value)} required />
          </label>

          <label>Ending point
            <input value={form.end_location} onChange={e => update('end_location', e.target.value)} placeholder="Leave blank to return to starting point" />
          </label>

          <label>Stops you must visit
            <input value={form.mandatory_stops} onChange={e => update('mandatory_stops', e.target.value)} placeholder="Add places separated by commas" />
            <small>All required stops are kept in the route; their order may be optimized.</small>
          </label>

          <div className="two-col">
            <label>Start date
              <input type="date" value={form.start_date} onChange={e => update('start_date', e.target.value)} required />
            </label>
            <label>Duration (days)
              <input type="number" min="1" max="14" value={form.duration_days} onChange={e => update('duration_days', e.target.value)} required />
            </label>
          </div>

          <div className="two-col">
            <label>Travelers
              <input type="number" min="1" max="20" value={form.travelers} onChange={e => update('travelers', e.target.value)} required />
            </label>
            <label>Total budget (₹)
              <input type="number" min="1" value={form.budget_inr} onChange={e => update('budget_inr', e.target.value)} required />
            </label>
          </div>

          <label>What are you into?
            <input value={form.interests} onChange={e => update('interests', e.target.value)} placeholder="mountains, food, photography" required />
            <small>Separate interests with commas.</small>
          </label>

          <div className="two-col">
            <label>Max driving hours / day
              <input type="number" min="0.5" max="12" step="0.5" value={form.max_driving_hours_per_day} onChange={e => update('max_driving_hours_per_day', e.target.value)} required />
            </label>
            <label>Vehicle mileage (km/l)
              <input type="number" min="1" max="100" value={form.vehicle_mileage_kmpl} onChange={e => update('vehicle_mileage_kmpl', e.target.value)} required />
            </label>
          </div>

          <label>Fuel price (₹/litre)
            <input type="number" min="1" value={form.fuel_price_inr_per_litre} onChange={e => update('fuel_price_inr_per_litre', e.target.value)} required />
          </label>

          <h3 className="section-title">Budget assumptions</h3>
          <div className="two-col">
            <label>Rooms
              <input type="number" min="1" max="20" value={form.rooms} onChange={e => update('rooms', e.target.value)} required />
            </label>
            <label>Room rate (₹ / room / night)
              <input type="number" min="0" value={form.accommodation_rate_inr_per_room_per_night} onChange={e => update('accommodation_rate_inr_per_room_per_night', e.target.value)} required />
            </label>
          </div>
          <div className="two-col">
            <label>Tolls & parking (₹ / day)
              <input type="number" min="0" value={form.tolls_parking_inr_per_day} onChange={e => update('tolls_parking_inr_per_day', e.target.value)} required />
            </label>
            <label>Food allowance (₹ / person / day)
              <input type="number" min="0" value={form.food_allowance_inr_per_person_per_day} onChange={e => update('food_allowance_inr_per_person_per_day', e.target.value)} required />
            </label>
          </div>
          <div className="two-col">
            <label>Activities allowance (₹ / person / day)
              <input type="number" min="0" value={form.activities_allowance_inr_per_person_per_day} onChange={e => update('activities_allowance_inr_per_person_per_day', e.target.value)} required />
            </label>
            <label>Contingency (%)
              <input type="number" min="0" max="100" value={form.contingency_percent} onChange={e => update('contingency_percent', e.target.value)} required />
            </label>
          </div>

          <button className="primary-btn" disabled={loading}>
            {loading ? 'Building your plan…' : 'Generate trip plan'} <span>↗</span>
          </button>
          <p className="form-footnote">Live routing is available when Geoapify routing is configured. Driving time excludes activities and suggested breaks.</p>
        </form>

        <section className="panel result-panel">
          {!result && !error && (
            <div className="empty-state">
              <div className="route-illustration"><span>⌁</span><div className="route-line" /><span>✦</span></div>
              <p className="eyebrow">YOUR CANVAS</p>
              <h2>Your next adventure,<br />mapped out.</h2>
              <p>Your itinerary, budget breakdown, and planning checks will appear here.</p>
              <div className="feature-row"><span>01&nbsp; Research</span><span>02&nbsp; Plan</span><span>03&nbsp; Verify</span></div>
            </div>
          )}
          {error && <div className="error-box"><h3>We couldn't create the plan</h3><p>{error}</p></div>}
          {result && <TripResult result={result} modificationText={modificationText} setModificationText={setModificationText} modificationNotice={modificationNotice} onModify={submitModification} modifying={modifying} />}
        </section>
      </section>
      <footer><span>ROADWISE / BUILD 0.1</span><span>PLAN WITH INTENTION. TRAVEL WITH CURIOSITY.</span></footer>
    </main>
  )
}

function TripResult({ result, modificationText, setModificationText, modificationNotice, onModify, modifying }) {
  const [latestRevision, setLatestRevision] = useState(null)
  const [revisionError, setRevisionError] = useState('')
  useEffect(() => {
    let cancelled = false
    setLatestRevision(null)
    setRevisionError('')
    fetch(`http://127.0.0.1:8000/api/trips/${encodeURIComponent(result.trip_id)}/revisions`)
      .then(async response => {
        if (!response.ok) throw new Error('Revision history is unavailable.')
        return response.json()
      })
      .then(revisions => { if (!cancelled) setLatestRevision(revisions.at(-1) || null) })
      .catch(error => { if (!cancelled) setRevisionError(error.message) })
    return () => { cancelled = true }
  }, [result.trip_id, result.modification_summary?.text, result.summary])
  const money = value => value == null ? 'Unavailable' : new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 }).format(value)
  return (
    <div className="trip-result">
      <p className="eyebrow">02 / YOUR DRAFT PLAN</p>
      <h2>{result.summary}</h2>
      {result.modification_summary && <p className="form-footnote">Latest refinement: {result.modification_summary.changes.join(' ')} Recalculated: {result.modification_summary.recalculated_steps.join(', ')}.</p>}
      <div className="budget-card">
        <div><span>Estimated total</span><strong>{money(result.expenses.total_inr)}</strong></div>
        <span className={result.expenses.within_budget == null ? 'pill' : result.expenses.within_budget ? 'pill good' : 'pill bad'}>
          {result.expenses.within_budget == null ? 'Total unavailable' : result.expenses.within_budget ? 'Within budget' : 'Over budget'}
        </span>
      </div>
      <p className="form-footnote">Budget limit: {money(result.budget_inr)} · {result.expenses.currency}</p>
      <p className="form-footnote">Cost lines identify provider, user, or estimate inputs. Shared vehicle and room costs are counted once.</p>
      {(latestRevision || revisionError) && <section className="warnings revision-compare">
        <h3>Latest saved revision comparison</h3>
        {revisionError && <p>{revisionError}</p>}
        {latestRevision && <>
          <p>Revision {latestRevision.revision_number} · saved {latestRevision.created_at ? new Date(latestRevision.created_at).toLocaleString() : 'timestamp unavailable'}</p>
          <p><strong>Budget:</strong> {money(latestRevision.previous_plan?.budget_inr)} → {money(result.budget_inr)} · <strong>Destinations:</strong> {(latestRevision.previous_plan?.destinations || []).map(place => place.name).join(', ') || 'none'} → {result.destinations.map(place => place.name).join(', ') || 'none'}</p>
          <p><strong>Changes:</strong> {(latestRevision.changes || []).join(' ') || 'No change details recorded.'}</p>
          <p><strong>Current verification:</strong> {result.validation.status} · <strong>Prior verification:</strong> {latestRevision.verification_result?.status || 'status unavailable'}</p>
        </>}
      </section>}
      <h3 className="section-title">Places found</h3>
      <div className="days">
        {result.destinations.map(place => (
          <article className="day-card" key={place.provider_id || place.name}>
            <div className="day-content">
              <h3>{place.name}</h3>
              {place.primary_type && <p>{place.primary_type}</p>}
              {place.address && <p>{place.address}</p>}
              {place.rating != null && <p>Rating: {place.rating}/5 ({place.user_rating_count ?? 'count unavailable'} ratings)</p>}
              {place.latitude != null && place.longitude != null && <p>Coordinates: {place.latitude}, {place.longitude}</p>}
              {place.source_url && <a href={place.source_url} target="_blank" rel="noreferrer">View source: {place.provider === 'google_places' ? 'Google Maps' : place.provider === 'openstreetmap' ? 'OpenStreetMap' : place.provider === 'geoapify' ? 'OpenStreetMap / Geoapify' : place.provider}</a>}
              {place.attributions?.map(item => <p key={item.provider}>{item.provider_uri ? <a href={item.provider_uri} target="_blank" rel="noreferrer">{item.provider}</a> : item.provider}</p>)}
              <small>Retrieved {new Date(place.retrieved_at).toLocaleString()}</small>
            </div>
          </article>
        ))}
      </div>
      <h3 className="section-title">Weather forecast</h3>
      {result.weather.status === 'available'
        ? <div className="warnings">{result.weather.daily.map(day => <p key={day.date}>{day.date}: {day.temperature_max_c == null ? 'Temperature unavailable' : String(day.temperature_max_c) + '°C max'}, {day.precipitation_probability_max == null ? 'rain probability unavailable' : String(day.precipitation_probability_max) + '% rain probability'}</p>)}<a href={result.weather.source_url} target="_blank" rel="noreferrer">Source: Open-Meteo</a>{result.weather.retrieved_at && <small>Retrieved {new Date(result.weather.retrieved_at).toLocaleString()}</small>}</div>
        : <p>{result.weather.reason || 'Weather information unavailable.'}</p>}
      <h3 className="section-title">Road route</h3>
      {result.route?.status === 'available'
        ? <div className="warnings">
            <p><strong>Route feasibility: {result.route.feasibility_status}</strong></p>
            <p>{(result.route.total_distance_meters / 1000).toFixed(1)} km · {(result.route.total_driving_duration_seconds / 3600).toFixed(1)} driving hours · {result.route.required_driving_days} driving day(s) estimated</p>
            <p>Stops: {result.route.ordered_stops.map(stop => stop.name).join(' → ')}</p>
            {result.route.reason && <p>{result.route.reason}</p>}
            <p>{result.route.date_specific_traffic_reason}</p>
            {result.route.source_url && <a href={result.route.source_url} target="_blank" rel="noreferrer">Source: Geoapify Routing API</a>}
            {result.route.attributions?.map(item => <p key={item}><a href={item.includes('Geoapify') ? 'https://www.geoapify.com/' : 'https://www.openstreetmap.org/copyright'} target="_blank" rel="noreferrer">{item}</a></p>)}
          </div>
        : <p>{result.route?.reason || 'Road route unavailable.'}</p>}
      <h3 className="section-title">Budget breakdown · {result.expenses.per_person_inr == null ? 'per-person total unavailable' : money(result.expenses.per_person_inr) + ' per person'}</h3>
      <div className="expense-list">
        {Object.entries(result.expenses.categories || {}).map(([key, item]) => <div key={key} className="expense-category"><span><strong>{key.replaceAll('_', ' ')}</strong><small>{item.source} · {item.assumptions}</small></span><strong>{money(item.amount_inr)}</strong></div>)}
        <div><span><strong>Total · {result.expenses.estimate_status.replaceAll('_', ' ')}</strong><small>{result.expenses.remaining_budget_inr == null ? 'Remaining budget unavailable until route distance is known.' : (result.expenses.within_budget ? 'Remaining budget: ' : 'Budget exceeded by: ') + money(Math.abs(result.expenses.remaining_budget_inr))}</small></span><strong>{money(result.expenses.total_inr)}</strong></div>
      </div>
      {result.expenses.assumptions?.map((assumption, index) => <p className="form-footnote" key={index}>{assumption}</p>)}
      <h3 className="section-title">Day-by-day itinerary</h3>
      <div className="days">
        {result.itinerary.map(day => (
          <article className="day-card" key={day.day}>
            <div className="day-number">D{String(day.day).padStart(2, '0')}</div>
            <div className="day-content">
              <h3>{day.title}</h3>
              <p>Estimated driving: {day.estimated_driving_hours == null ? 'Unavailable' : String(day.estimated_driving_hours) + ' hours'}</p>
              {day.driving_distance_km != null && <p>Road distance: {day.driving_distance_km} km</p>}
              {day.within_max_driving_time != null && <p>Daily driving limit: {day.within_max_driving_time ? 'within limit' : 'exceeded'}</p>}
              {day.suggested_rest_break_count > 0 && <p>Suggested rest: {day.suggested_rest_break_count} × 15-minute break(s); not included in driving time.</p>}
              <p>Activity time: {day.activity_duration_hours == null ? 'not estimated' : `${day.activity_duration_hours} hours`}</p>
              {day.route_legs?.map(leg => <div className="stop" key={leg.sequence}><strong>{leg.from_stop} → {leg.to_stop}</strong><span>{(leg.distance / 1000).toFixed(1)} km · {(leg.duration / 3600).toFixed(1)} driving hours · {leg.source_provider}</span></div>)}
              {day.stops.map((stop, i) => <div className="stop" key={i}><strong>{stop.name}</strong><span>{stop.reason}</span></div>)}
            </div>
          </article>
        ))}
      </div>
      <h3 className="section-title">Plan verification · {result.validation.status}</h3>
      <div className="warnings">
        {result.hard_requirements?.length > 0 && <p><strong>Hard requirements:</strong> {result.hard_requirements.join(' · ')}</p>}
        {result.preferences?.length > 0 && <p><strong>Preferences:</strong> {result.preferences.join(', ')}</p>}
        {result.validation.constraints.map(item => <p key={item.code}><strong>{item.category} · {item.status}:</strong> {item.message}{item.action ? ` Action: ${item.action}` : ''}</p>)}
        {result.validation.revision_history.map((item, index) => <p key={`revision-${index}`}><strong>Revision {index + 1}:</strong> {item}</p>)}
        <small>Workflow operations — provider: {result.validation.call_counts.provider_operations ?? 0}, route plans: {result.validation.call_counts.route_plans ?? 0}, model: {result.validation.call_counts.model_calls ?? 0}</small>
      </div>
      <form className="modify-form" onSubmit={onModify}>
        <h3>Refine this trip</h3>
        <label>Describe a change
          <textarea value={modificationText} onChange={event => setModificationText(event.target.value)} placeholder="Reduce the budget to ₹9,000, add photography spots, or suggest a rain alternative for day two." minLength="3" maxLength="1000" required />
        </label>
        <button className="primary-btn" disabled={modifying}>{modifying ? 'Updating trip…' : 'Update this trip'}</button>
        {modificationNotice && <p role="status" className="form-footnote">{modificationNotice}</p>}
      </form>
      <div className="warnings">
        <h3>Planning notes</h3>
        {result.warnings.map((warning, i) => <p key={i}>• {warning}</p>)}
      </div>
    </div>
  )
}
