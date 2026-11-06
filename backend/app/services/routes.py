from datetime import datetime, timezone
from typing import Literal, Protocol

import httpx
from pydantic import AnyHttpUrl, BaseModel, Field


class RouteWaypoint(BaseModel):
    name: str = Field(min_length=1)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    stop_type: Literal["origin", "attraction", "mandatory", "end"]
    mandatory: bool = False


class RouteLeg(BaseModel):
    sequence: int = Field(ge=1)
    from_stop: str
    to_stop: str
    distance: float = Field(ge=0)
    distance_unit: Literal["m"] = "m"
    duration: float = Field(ge=0)
    duration_unit: Literal["s"] = "s"
    source_provider: str
    source_url: AnyHttpUrl
    retrieved_at: datetime
    exceeds_daily_limit: bool = False


class RouteDay(BaseModel):
    day: int = Field(ge=1)
    legs: list[RouteLeg] = Field(default_factory=list)
    distance_meters: float = Field(ge=0)
    driving_duration_seconds: float = Field(ge=0)
    max_driving_duration_seconds: float = Field(ge=0)
    exceeds_daily_limit: bool = False
    suggested_rest_break_count: int = Field(ge=0)
    suggested_rest_break_minutes: int = Field(ge=0)
    activity_duration_seconds: None = None
    activity_time_status: Literal["not_estimated"] = "not_estimated"


class RoutePlan(BaseModel):
    status: Literal["available", "unavailable"]
    feasibility_status: Literal["feasible", "infeasible", "unknown"]
    reason: str | None = None
    provider: str | None = None
    source_url: AnyHttpUrl | None = None
    retrieved_at: datetime | None = None
    start_location: str
    end_location: str
    ordered_stops: list[RouteWaypoint] = Field(default_factory=list)
    legs: list[RouteLeg] = Field(default_factory=list)
    days: list[RouteDay] = Field(default_factory=list)
    total_distance_meters: float | None = Field(default=None, ge=0)
    total_driving_duration_seconds: float | None = Field(default=None, ge=0)
    requested_days: int = Field(ge=1)
    required_driving_days: int | None = Field(default=None, ge=1)
    max_driving_duration_seconds_per_day: float = Field(gt=0)
    traffic_model: Literal["approximated", "unavailable"] = "unavailable"
    date_specific_traffic_available: bool = False
    date_specific_traffic_reason: str = "The routing provider does not accept a departure date/time; these are general route estimates, not date-specific traffic predictions."
    attributions: list[str] = Field(default_factory=list)


class RouteTrace(BaseModel):
    ordered_waypoints: list[RouteWaypoint]
    legs: list[RouteLeg]
    total_distance_meters: float = Field(ge=0)
    total_duration_seconds: float = Field(ge=0)
    provider: str
    source_url: AnyHttpUrl
    retrieved_at: datetime


class RouteProviderError(RuntimeError):
    pass


class RouteRateLimitError(RouteProviderError):
    pass


class RouteTimeoutError(RouteProviderError):
    pass


class RouteNoPathError(RouteProviderError):
    pass


class RouteProvider(Protocol):
    provider_name: str

    def geocode(self, location: str, *, stop_type: Literal["origin", "attraction", "mandatory", "end"] = "mandatory") -> RouteWaypoint | None: ...

    def route(self, waypoints: list[RouteWaypoint]) -> RouteTrace: ...


class GeoapifyRoutingProvider:
    """Geoapify Geocoding and Routing API adapter; the key stays server-side."""

    provider_name = "geoapify"
    geocoding_endpoint = "https://api.geoapify.com/v1/geocode/search"
    routing_endpoint = "https://api.geoapify.com/v1/routing"
    source_url = "https://apidocs.geoapify.com/docs/routing/"

    def __init__(self, api_key: str, *, timeout_seconds: float = 30.0, client: httpx.Client | None = None):
        if not api_key:
            raise RouteProviderError("GEOAPIFY_API_KEY is required for ROUTE_PROVIDER=geoapify.")
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds
        self.client = client or httpx.Client(timeout=timeout_seconds)

    def geocode(self, location: str, *, stop_type: Literal["origin", "attraction", "mandatory", "end"] = "mandatory") -> RouteWaypoint | None:
        try:
            response = self.client.get(
                self.geocoding_endpoint,
                params={"text": location, "format": "json", "limit": 1, "apiKey": self.api_key},
                timeout=self.timeout_seconds,
            )
            self._raise_for_response(response, "geocoding")
            results = response.json().get("results", [])
            if not results:
                return None
            result = results[0]
            if result.get("lat") is None or result.get("lon") is None:
                return None
            return RouteWaypoint(
                name=result.get("formatted") or result.get("name") or location,
                latitude=result["lat"],
                longitude=result["lon"],
                stop_type=stop_type,
                mandatory=stop_type in ("mandatory", "end"),
            )
        except httpx.TimeoutException as exc:
            raise RouteTimeoutError("Geoapify route location lookup timed out.") from exc
        except RouteProviderError:
            raise
        except httpx.HTTPStatusError as exc:
            raise RouteProviderError(f"Geoapify geocoding returned HTTP {exc.response.status_code}.") from exc
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            raise RouteProviderError("Geoapify geocoding returned an unreadable response.") from exc

    def route(self, waypoints: list[RouteWaypoint]) -> RouteTrace:
        if len(waypoints) < 2:
            raise RouteNoPathError("A route requires a start and end location.")
        retrieved_at = datetime.now(timezone.utc)
        optimize_stops = len(waypoints) >= 4
        params = {
            "waypoints": "|".join(f"{point.latitude},{point.longitude}" for point in waypoints),
            "mode": "drive",
            "format": "json",
            "units": "metric",
            "traffic": "approximated",
            "intermediate_waypoint_mode": "through_stop",
            "optimize_stops": str(optimize_stops).lower(),
            "apiKey": self.api_key,
        }
        try:
            response = self.client.get(self.routing_endpoint, params=params, timeout=self.timeout_seconds)
            self._raise_for_response(response, "routing")
            results = response.json().get("results", [])
            if not results:
                raise RouteNoPathError("Geoapify could not find a driving route for these locations.")
            route = results[0]
            raw_order = route.get("waypoints") or []
            if raw_order:
                indices = [item.get("original_index") for item in raw_order]
                if len(indices) != len(waypoints) or set(indices) != set(range(len(waypoints))):
                    raise RouteProviderError("Geoapify returned an invalid optimized waypoint order.")
                ordered = [waypoints[index] for index in indices]
            elif optimize_stops:
                raise RouteProviderError("Geoapify omitted the optimized waypoint order.")
            else:
                ordered = waypoints

            raw_legs = route.get("legs") or []
            if not raw_legs and len(ordered) == 2 and route.get("distance") is not None and route.get("time") is not None:
                raw_legs = [{"distance": route["distance"], "time": route["time"]}]
            if len(raw_legs) != len(ordered) - 1:
                raise RouteNoPathError("Geoapify returned no complete route between the requested stops.")
            legs = []
            for index, raw_leg in enumerate(raw_legs):
                distance = raw_leg.get("distance")
                duration = raw_leg.get("time")
                if distance is None or duration is None:
                    raise RouteProviderError("Geoapify returned a route leg without distance or duration.")
                if str(route.get("distance_units", "Meters")).lower() == "miles":
                    distance = float(distance) * 1609.344
                legs.append(RouteLeg(
                    sequence=index + 1,
                    from_stop=ordered[index].name,
                    to_stop=ordered[index + 1].name,
                    distance=distance,
                    duration=duration,
                    source_provider=self.provider_name,
                    source_url=self.source_url,
                    retrieved_at=retrieved_at,
                ))
            return RouteTrace(
                ordered_waypoints=ordered,
                legs=legs,
                total_distance_meters=sum(leg.distance for leg in legs),
                total_duration_seconds=sum(leg.duration for leg in legs),
                provider=self.provider_name,
                source_url=self.source_url,
                retrieved_at=retrieved_at,
            )
        except httpx.TimeoutException as exc:
            raise RouteTimeoutError("Geoapify routing request timed out.") from exc
        except RouteProviderError:
            raise
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (400, 404, 422):
                raise RouteNoPathError("Geoapify could not route one or more of these locations.") from exc
            raise RouteProviderError(f"Geoapify routing returned HTTP {exc.response.status_code}.") from exc
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            raise RouteProviderError("Geoapify routing returned an unreadable response.") from exc

    @staticmethod
    def _raise_for_response(response: httpx.Response, api: str) -> None:
        if response.status_code == 429:
            raise RouteRateLimitError(f"Geoapify {api} rate limit reached.")
        response.raise_for_status()


class RoutePlanningService:
    def __init__(self, provider: RouteProvider):
        self.provider = provider

    def plan(
        self,
        *,
        origin: str,
        end_location: str | None,
        attraction_candidates: list[dict],
        mandatory_stops: list[str],
        requested_days: int,
        max_driving_hours_per_day: float,
    ) -> RoutePlan:
        end_label = end_location.strip() if end_location and end_location.strip() else origin
        max_seconds = max_driving_hours_per_day * 3600
        try:
            start = self.provider.geocode(origin, stop_type="origin")
            if start is None:
                return _unavailable_plan(origin, end_label, requested_days, max_seconds, "The route provider could not resolve the starting location.")
            if end_label.casefold() == origin.strip().casefold():
                end = start.model_copy(update={"stop_type": "end", "mandatory": True})
            else:
                end = self.provider.geocode(end_label, stop_type="end")
            if end is None:
                return _unavailable_plan(origin, end_label, requested_days, max_seconds, "The route provider could not resolve the ending location.")

            candidates = [item for item in attraction_candidates if item.get("name")]
            candidates = candidates[: min(max(requested_days, 1), 5)]
            intermediate: list[RouteWaypoint] = []
            for candidate in candidates:
                name = str(candidate["name"])
                if candidate.get("latitude") is not None and candidate.get("longitude") is not None:
                    waypoint = RouteWaypoint(
                        name=name,
                        latitude=candidate["latitude"],
                        longitude=candidate["longitude"],
                        stop_type="attraction",
                    )
                else:
                    waypoint = self.provider.geocode(name, stop_type="attraction")
                if waypoint and not _same_location(waypoint, start) and not _same_location(waypoint, end):
                    intermediate.append(waypoint)

            for name in mandatory_stops:
                waypoint = self.provider.geocode(name, stop_type="mandatory")
                if waypoint is None:
                    return _unavailable_plan(
                        origin, end_label, requested_days, max_seconds,
                        f"The mandatory stop '{name}' could not be resolved; no route was planned.",
                    )
                if _same_location(waypoint, start) or _same_location(waypoint, end):
                    continue
                duplicate_index = next((i for i, item in enumerate(intermediate) if _same_location(item, waypoint)), None)
                if duplicate_index is None:
                    intermediate.append(waypoint)
                else:
                    intermediate[duplicate_index] = intermediate[duplicate_index].model_copy(
                        update={"stop_type": "mandatory", "mandatory": True, "name": waypoint.name}
                    )

            if not intermediate and _same_location(start, end):
                return _unavailable_plan(origin, end_label, requested_days, max_seconds, "No route stops were available between the starting and ending locations.")

            trace = self.provider.route([start, *intermediate, end])
            legs = [
                leg.model_copy(update={"exceeds_daily_limit": leg.duration > max_seconds})
                for leg in trace.legs
            ]
            route_days = _assign_legs_to_days(legs, max_seconds)
            required_days = len(route_days)
            infeasible = required_days > requested_days or any(day.exceeds_daily_limit for day in route_days)
            reason = None
            if required_days > requested_days:
                reason = f"The route needs {required_days} driving days, more than the {requested_days} requested."
            if any(day.exceeds_daily_limit for day in route_days):
                long_legs = [leg for leg in legs if leg.exceeds_daily_limit]
                long_leg_names = ", ".join(f"{leg.from_stop} to {leg.to_stop}" for leg in long_legs)
                reason = (reason + " " if reason else "") + f"A route leg exceeds the daily driving limit: {long_leg_names}. Add an overnight stop or change the route."
            return RoutePlan(
                status="available",
                feasibility_status="infeasible" if infeasible else "feasible",
                reason=reason,
                provider=trace.provider,
                source_url=trace.source_url,
                retrieved_at=trace.retrieved_at,
                start_location=origin,
                end_location=end_label,
                ordered_stops=trace.ordered_waypoints,
                legs=legs,
                days=route_days,
                total_distance_meters=trace.total_distance_meters,
                total_driving_duration_seconds=trace.total_duration_seconds,
                requested_days=requested_days,
                required_driving_days=required_days,
                max_driving_duration_seconds_per_day=max_seconds,
                traffic_model="approximated",
                attributions=["Powered by Geoapify", "© OpenStreetMap contributors"],
            )
        except RouteProviderError as exc:
            return _unavailable_plan(origin, end_label, requested_days, max_seconds, str(exc))


def _assign_legs_to_days(legs: list[RouteLeg], max_seconds: float) -> list[RouteDay]:
    groups: list[list[RouteLeg]] = []
    for leg in legs:
        if not groups or (groups[-1] and sum(item.duration for item in groups[-1]) + leg.duration > max_seconds):
            groups.append([])
        groups[-1].append(leg)
    result = []
    for day_number, day_legs in enumerate(groups, 1):
        driving_seconds = sum(leg.duration for leg in day_legs)
        break_count = int(driving_seconds // (2 * 3600))
        result.append(RouteDay(
            day=day_number,
            legs=day_legs,
            distance_meters=sum(leg.distance for leg in day_legs),
            driving_duration_seconds=driving_seconds,
            max_driving_duration_seconds=max_seconds,
            exceeds_daily_limit=driving_seconds > max_seconds,
            suggested_rest_break_count=break_count,
            suggested_rest_break_minutes=break_count * 15,
        ))
    return result


def _same_location(first: RouteWaypoint, second: RouteWaypoint, tolerance: float = 0.001) -> bool:
    return abs(first.latitude - second.latitude) <= tolerance and abs(first.longitude - second.longitude) <= tolerance


def _unavailable_plan(
    origin: str,
    end_location: str,
    requested_days: int,
    max_seconds: float,
    reason: str,
) -> RoutePlan:
    return RoutePlan(
        status="unavailable",
        feasibility_status="unknown",
        reason=reason,
        start_location=origin,
        end_location=end_location,
        requested_days=requested_days,
        max_driving_duration_seconds_per_day=max_seconds,
    )


def get_route_provider(provider: str, geoapify_api_key: str) -> RouteProvider | None:
    if provider == "none":
        return None
    if provider == "geoapify":
        return GeoapifyRoutingProvider(geoapify_api_key)
    raise RouteProviderError("ROUTE_PROVIDER must be 'none' or 'geoapify'.")


def unavailable_route(
    *, origin: str, end_location: str | None, requested_days: int, max_driving_hours_per_day: float, reason: str
) -> RoutePlan:
    return _unavailable_plan(
        origin,
        end_location.strip() if end_location and end_location.strip() else origin,
        requested_days,
        max_driving_hours_per_day * 3600,
        reason,
    )
