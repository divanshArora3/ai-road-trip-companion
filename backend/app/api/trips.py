import json

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.exc import SQLAlchemyError
from app.schemas.trip import TripPlanRequest, TripPlanResponse, TripModificationRequest, TripModificationResult, PlanRevisionRecord
from app.agents.graph import build_trip_graph, build_trip_modification_graph
from app.observability import execute_observed_graph, iter_observed_graph
from app.services.modifications import parse_modification
from app.services.places import PlacesNoResultsError, PlacesProviderError, PlacesRateLimitError, PlacesTimeoutError
from app.services.trip_store import get_trip, get_trip_revisions, save_trip

router = APIRouter(prefix="/trips", tags=["trips"])


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str, separators=(',', ':'))}\n\n"


@router.post("/plan", response_model=TripPlanResponse)
def plan_trip(request: TripPlanRequest):
    try:
        graph = build_trip_graph()
        request_data = request.model_dump(mode="json")
        request_data["_provided_fields"] = sorted(request.model_fields_set)
        response, _observation = execute_observed_graph(graph, {"request": request_data, "issues": []}, run_type="plan")
        stored = save_trip(response)
        return TripPlanResponse(**stored)
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Trip database unavailable; plan was not saved.") from exc
    except PlacesNoResultsError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PlacesRateLimitError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except PlacesTimeoutError as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    except PlacesProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Trip request could not be processed.") from exc
    except Exception as exc:
        # Avoid leaking internal exception details to API clients.
        raise HTTPException(status_code=500, detail="Trip planning failed. Check backend logs.") from exc


@router.post("/plan/stream")
def stream_plan_trip(request: TripPlanRequest):
    """Stream actual LangGraph node starts/completions followed by the persisted plan."""
    request_data = request.model_dump(mode="json")
    request_data["_provided_fields"] = sorted(request.model_fields_set)

    def events():
        try:
            graph = build_trip_graph()
            response_plan = None
            for event in iter_observed_graph(graph, {"request": request_data, "issues": []}, run_type="plan_stream"):
                if event["kind"] == "stage":
                    yield _sse("stage", {key: value for key, value in event.items() if key != "kind"})
                elif event["kind"] == "result":
                    response_plan = event["response"]
            if response_plan is None:
                raise RuntimeError("Planning workflow finished without a response.")
            yield _sse("complete", save_trip(response_plan))
        except PlacesNoResultsError as exc:
            yield _sse("error", {"status": 404, "detail": str(exc)})
        except PlacesRateLimitError as exc:
            yield _sse("error", {"status": 503, "detail": str(exc)})
        except PlacesTimeoutError as exc:
            yield _sse("error", {"status": 504, "detail": str(exc)})
        except PlacesProviderError as exc:
            yield _sse("error", {"status": 502, "detail": str(exc)})
        except SQLAlchemyError:
            yield _sse("error", {"status": 503, "detail": "Trip database unavailable; plan was not saved."})
        except Exception:
            yield _sse("error", {"status": 500, "detail": "Trip planning failed. Check backend logs."})

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/modify", response_model=TripModificationResult)
def modify_trip(request: TripModificationRequest):
    try:
        saved_plan = get_trip(request.trip_id)
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Trip database unavailable; saved plan could not be loaded.") from exc
    if saved_plan is None:
        raise HTTPException(status_code=404, detail="Saved trip not found. Create a trip plan before modifying it.")
    current_trip = TripPlanResponse.model_validate(saved_plan)
    snapshot = dict(current_trip.request_snapshot)
    provided_fields = snapshot.pop("provided_fields", [])
    try:
        base_request = TripPlanRequest.model_validate(snapshot)
    except Exception as exc:
        raise HTTPException(status_code=422, detail="The supplied trip snapshot is invalid; generate a fresh trip plan.") from exc
    plan = parse_modification(
        request.modification,
        duration_days=base_request.duration_days,
        destination_count=len(current_trip.destinations),
    )
    if plan.clarification_required:
        return TripModificationResult(clarification_required=True, clarification_question=plan.clarification_question)
    if plan.max_driving_hours_per_day is not None and plan.max_driving_hours_per_day > 12:
        return TripModificationResult(clarification_required=True, clarification_question="Daily driving must be 12 hours or less. What limit should I use?")

    modified_request = base_request.model_dump(mode="json")
    provided = set(provided_fields)
    if plan.budget_inr is not None:
        modified_request["budget_inr"] = plan.budget_inr
        provided.add("budget_inr")
    if plan.max_driving_hours_per_day is not None:
        modified_request["max_driving_hours_per_day"] = plan.max_driving_hours_per_day
        provided.add("max_driving_hours_per_day")
    if plan.add_interests:
        modified_request["interests"] = list(dict.fromkeys([*modified_request["interests"], *plan.add_interests]))

    current_destinations = [item.model_dump(mode="json") for item in current_trip.destinations]
    excluded_names: list[str] = []
    query_hint = ""
    if plan.replace_destination_index is not None:
        if plan.replace_destination_index >= len(current_destinations):
            return TripModificationResult(clarification_required=True, clarification_question="Which existing destination should I replace?")
        old_destination = current_destinations[plan.replace_destination_index]
        excluded_names = [item["name"] for item in current_destinations]
        query_hint = f"{plan.replacement_hint} for {old_destination['name']}"
    elif plan.research_query_hint:
        query_hint = plan.research_query_hint

    steps = list(plan.recalculation_steps)
    if plan.replace_destination_index is not None:
        steps.append("destination_research")
    hard_requirements = [
        f"Start date: {modified_request['start_date']}",
        f"Trip duration: {modified_request['duration_days']} day(s)",
        f"Maximum driving: {modified_request['max_driving_hours_per_day']} hours/day",
        f"Budget ceiling: ₹{modified_request['budget_inr']}",
        f"Mandatory stops: {', '.join(modified_request.get('mandatory_stops', [])) or 'none'}",
    ]
    state = {
        "request": {**modified_request, "_provided_fields": sorted(provided)},
        "hard_requirements": hard_requirements,
        "preferences": modified_request["interests"],
        "destinations": current_destinations,
        "existing_destinations": current_destinations,
        "exclude_destination_names": excluded_names,
        "destination_replacement_index": plan.replace_destination_index,
        "research_query_hint": query_hint,
        "expenses": current_trip.expenses.model_dump(mode="json"),
        "itinerary": [day.model_dump(mode="json") for day in current_trip.itinerary],
        "route": current_trip.route.model_dump(mode="json"),
        "weather": current_trip.weather.model_dump(mode="json"),
        "data_mode": current_trip.data_mode,
        "issues": [],
        "failure_messages": [],
        "revision_history": [*current_trip.validation.revision_history],
        "revision_count": 0,
        "route_revision_count": 0,
        "budget_revision_count": 0,
        "itinerary_revision_count": 0,
        "route_revision_mode": "normal",
        "call_counts": {"provider_operations": 0, "model_calls": 0, "route_plans": 0},
        "recalculation_steps": list(dict.fromkeys(steps)),
        "weather_alternative_day": plan.weather_alternative_day,
        "modification_summary": {
            "text": request.modification,
            "changes": plan.changes,
            "recalculated_steps": list(dict.fromkeys(steps)),
        },
    }
    result, _observation = execute_observed_graph(build_trip_modification_graph(), state, run_type="modify")
    if plan.replace_destination_index is not None and result["destinations"][plan.replace_destination_index]["name"] == old_destination["name"]:
        return TripModificationResult(
            clarification_required=True,
            clarification_question=f"I couldn't find a different researched option to replace {old_destination['name']}. Name a replacement or broaden the search area.",
        )
    try:
        stored = save_trip(result, trip_id=request.trip_id)
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Trip database unavailable; changes were not saved.") from exc
    trip = TripPlanResponse(**stored)
    return TripModificationResult(
        clarification_required=False,
        trip=trip,
        changes=plan.changes,
        recalculated_steps=result.get("modification_summary", {}).get("recalculated_steps", list(dict.fromkeys(steps))),
    )


@router.get("/{trip_id}", response_model=TripPlanResponse)
def get_saved_trip(trip_id: str):
    try:
        saved_plan = get_trip(trip_id)
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Trip database unavailable.") from exc
    if saved_plan is None:
        raise HTTPException(status_code=404, detail="Saved trip not found.")
    return TripPlanResponse.model_validate(saved_plan)


@router.get("/{trip_id}/revisions", response_model=list[PlanRevisionRecord])
def get_saved_trip_revisions(trip_id: str):
    try:
        revisions = get_trip_revisions(trip_id)
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Trip database unavailable.") from exc
    if revisions is None:
        raise HTTPException(status_code=404, detail="Saved trip not found.")
    return revisions
