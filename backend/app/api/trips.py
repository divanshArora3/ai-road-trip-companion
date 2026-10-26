from fastapi import APIRouter, HTTPException
from app.schemas.trip import TripPlanRequest, TripPlanResponse
from app.agents.graph import build_trip_graph

router = APIRouter(prefix="/trips", tags=["trips"])


@router.post("/plan", response_model=TripPlanResponse)
def plan_trip(request: TripPlanRequest):
    try:
        graph = build_trip_graph()
        result = graph.invoke({"request": request.model_dump(mode="json"), "issues": []})
        return TripPlanResponse(**result["response"])
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        # Avoid leaking internal exception details to API clients.
        raise HTTPException(status_code=500, detail="Trip planning failed. Check backend logs.") from exc
