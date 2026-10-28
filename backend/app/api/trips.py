from fastapi import APIRouter, HTTPException
from app.schemas.trip import TripPlanRequest, TripPlanResponse
from app.agents.graph import build_trip_graph
from app.services.places import PlacesNoResultsError, PlacesProviderError, PlacesRateLimitError, PlacesTimeoutError

router = APIRouter(prefix="/trips", tags=["trips"])


@router.post("/plan", response_model=TripPlanResponse)
def plan_trip(request: TripPlanRequest):
    try:
        graph = build_trip_graph()
        request_data = request.model_dump(mode="json")
        request_data["_provided_fields"] = sorted(request.model_fields_set)
        result = graph.invoke({"request": request_data, "issues": []}, config={"recursion_limit": 20})
        return TripPlanResponse(**result["response"])
    except PlacesNoResultsError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PlacesRateLimitError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except PlacesTimeoutError as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    except PlacesProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        # Avoid leaking internal exception details to API clients.
        raise HTTPException(status_code=500, detail="Trip planning failed. Check backend logs.") from exc
