from datetime import datetime, timezone
import re
from typing import Protocol
from urllib.parse import quote

import httpx
from pydantic import AnyHttpUrl, BaseModel, Field


class PlaceAttribution(BaseModel):
    provider: str
    provider_uri: AnyHttpUrl | None = None


class PlaceResult(BaseModel):
    provider: str
    provider_id: str | None = None
    name: str = Field(min_length=1)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    address: str | None = None
    primary_type: str | None = None
    types: list[str] = Field(default_factory=list)
    rating: float | None = Field(default=None, ge=0, le=5)
    user_rating_count: int | None = Field(default=None, ge=0)
    website_url: AnyHttpUrl | None = None
    source_url: AnyHttpUrl | None = None
    attributions: list[PlaceAttribution] = Field(default_factory=list)
    retrieved_at: datetime
    data_status: str
    round_trip_km: float | None = None
    one_way_drive_hours: float | None = None


class PlacesProviderError(RuntimeError):
    pass


class PlacesRateLimitError(PlacesProviderError):
    pass


class PlacesTimeoutError(PlacesProviderError):
    pass


class PlacesNoResultsError(PlacesProviderError):
    pass


class PlacesProvider(Protocol):
    provider_name: str

    def search(self, queries: list[str], *, max_results: int = 10) -> list[PlaceResult]: ...


class MockPlacesProvider:
    """Explicit demo/test provider. It makes no external calls or factual claims."""

    provider_name = "mock"

    def search(self, queries: list[str], *, max_results: int = 10) -> list[PlaceResult]:
        now = datetime.now(timezone.utc)
        names = ["Mysuru", "Chikkamagaluru", "Sakleshpur"]
        return [
            PlaceResult(
                provider="mock",
                name=name,
                retrieved_at=now,
                data_status="mock_example",
                round_trip_km=[300, 500, 440][names.index(name)],
                one_way_drive_hours=[3.5, 5.0, 4.5][names.index(name)],
            )
            for name in names[:max_results]
        ]


class GooglePlacesProvider:
    """Adapter for Google Places API (New) Text Search."""

    provider_name = "google_places"
    endpoint = "https://places.googleapis.com/v1/places:searchText"
    field_mask = ",".join((
        "places.id",
        "places.displayName",
        "places.location",
        "places.formattedAddress",
        "places.primaryTypeDisplayName",
        "places.types",
        "places.rating",
        "places.userRatingCount",
        "places.websiteUri",
        "places.googleMapsUri",
        "places.attributions",
    ))

    def __init__(self, api_key: str, *, timeout_seconds: float = 8.0, client: httpx.Client | None = None):
        if not api_key:
            raise PlacesProviderError("GOOGLE_PLACES_API_KEY is required for PLACES_PROVIDER=google.")
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds
        self.client = client or httpx.Client(timeout=timeout_seconds)

    def search(self, queries: list[str], *, max_results: int = 10) -> list[PlaceResult]:
        retrieved_at = datetime.now(timezone.utc)
        found: dict[str, PlaceResult] = {}
        try:
            for query in queries:
                response = self.client.post(
                    self.endpoint,
                    headers={
                        "X-Goog-Api-Key": self.api_key,
                        "X-Goog-FieldMask": self.field_mask,
                    },
                    json={"textQuery": query, "pageSize": min(max_results, 20)},
                    timeout=self.timeout_seconds,
                )
                if response.status_code == 429:
                    raise PlacesRateLimitError("Google Places rate limit reached.")
                response.raise_for_status()
                for raw in response.json().get("places", []):
                    parsed = self._parse_place(raw, retrieved_at)
                    if parsed:
                        key = parsed.provider_id or f"{parsed.name}:{parsed.latitude}:{parsed.longitude}"
                        found.setdefault(key, parsed)
                if len(found) >= max_results:
                    break
        except httpx.TimeoutException as exc:
            raise PlacesTimeoutError("Google Places request timed out.") from exc
        except PlacesProviderError:
            raise
        except httpx.HTTPStatusError as exc:
            raise PlacesProviderError(f"Google Places returned HTTP {exc.response.status_code}.") from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise PlacesProviderError("Google Places returned an unreadable response.") from exc
        return list(found.values())[:max_results]

    @staticmethod
    def _parse_place(raw: dict, retrieved_at: datetime) -> PlaceResult | None:
        name = (raw.get("displayName") or {}).get("text")
        location = raw.get("location") or {}
        lat, lon = location.get("latitude"), location.get("longitude")
        if not name or lat is None or lon is None:
            return None
        source_url = raw.get("googleMapsUri")
        if not source_url:
            source_url = f"https://www.google.com/maps/search/?api=1&query={quote(name)}"
        return PlaceResult(
            provider="google_places",
            provider_id=raw.get("id"),
            name=name,
            latitude=lat,
            longitude=lon,
            address=raw.get("formattedAddress"),
            primary_type=(raw.get("primaryTypeDisplayName") or {}).get("text"),
            types=raw.get("types") or [],
            rating=raw.get("rating"),
            user_rating_count=raw.get("userRatingCount"),
            website_url=raw.get("websiteUri"),
            source_url=source_url,
            attributions=[
                PlaceAttribution(provider=item["provider"], provider_uri=item.get("providerUri"))
                for item in raw.get("attributions", [])
                if item.get("provider")
            ],
            retrieved_at=retrieved_at,
            data_status="provider_result",
        )


class GeoapifyPlacesProvider:
    """Geoapify geocoding and Places APIs for live nearby attraction research."""

    provider_name = "geoapify"
    geocoding_endpoint = "https://api.geoapify.com/v1/geocode/search"
    places_endpoint = "https://api.geoapify.com/v2/places"
    categories = "tourism.attraction,tourism.sights,entertainment,natural,leisure.park,leisure.picnic"

    def __init__(self, api_key: str, *, timeout_seconds: float = 10.0, client: httpx.Client | None = None):
        if not api_key:
            raise PlacesProviderError("GEOAPIFY_API_KEY is required for PLACES_PROVIDER=geoapify.")
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds
        self.client = client or httpx.Client(timeout=timeout_seconds)

    def search(self, queries: list[str], *, max_results: int = 10) -> list[PlaceResult]:
        if not queries or max_results <= 0:
            return []
        retrieved_at = datetime.now(timezone.utc)
        headers = {"x-api-key": self.api_key}
        query_text = " ".join(queries).casefold()
        categories = self.categories.split(",")
        if any(term in query_text for term in ("food", "cuisine", "restaurant", "cafe")):
            categories.extend(("catering.restaurant", "catering.cafe"))
        try:
            origin = queries[0].split(" near ")[-1].strip()
            geocoded = self.client.get(
                self.geocoding_endpoint,
                params={"text": origin, "format": "json", "limit": 1},
                headers=headers,
                timeout=self.timeout_seconds,
            )
            self._raise_for_response(geocoded, "geocoding")
            geocoded_results = geocoded.json().get("results", [])
            if not geocoded_results:
                return []
            location = geocoded_results[0]
            latitude, longitude = float(location["lat"]), float(location["lon"])
            places_response = self.client.get(
                self.places_endpoint,
                params={
                    "categories": ",".join(categories),
                    "filter": f"circle:{longitude},{latitude},50000",
                    "bias": f"proximity:{longitude},{latitude}",
                    "limit": min(max_results, 20),
                    "lang": "en",
                },
                headers=headers,
                timeout=self.timeout_seconds,
            )
            self._raise_for_response(places_response, "places")
            results: list[PlaceResult] = []
            seen: set[str] = set()
            seen_labels: set[tuple[str, str]] = set()
            for feature in places_response.json().get("features", []):
                props = feature.get("properties") or {}
                geometry = feature.get("geometry") or {}
                coordinates = geometry.get("coordinates") or []
                lat = props.get("lat", coordinates[1] if len(coordinates) > 1 else None)
                lon = props.get("lon", coordinates[0] if coordinates else None)
                name = props.get("name") or props.get("address_line1")
                if not name or lat is None or lon is None:
                    continue
                place_id = props.get("place_id")
                unique_key = place_id or f"{name}:{lat}:{lon}"
                address = props.get("formatted")
                label_key = (
                    re.sub(r"\W+", " ", str(name).casefold()).strip(),
                    re.sub(
                        r"\W+",
                        " ",
                        str(address or f"{round(float(lat), 3)}:{round(float(lon), 3)}").casefold(),
                    ).strip(),
                )
                if unique_key in seen or label_key in seen_labels:
                    continue
                seen.add(unique_key)
                seen_labels.add(label_key)
                categories = props.get("categories") or []
                datasource = props.get("datasource") or {}
                raw = datasource.get("raw") or {}
                if _is_nonpublic_or_infrastructure(raw):
                    continue
                osm_type, osm_id = raw.get("osm_type"), raw.get("osm_id")
                osm_type = {"n": "node", "w": "way", "r": "relation"}.get(osm_type, osm_type)
                source_url = (
                    f"https://www.openstreetmap.org/{osm_type}/{osm_id}"
                    if osm_type and osm_id
                    else f"https://www.openstreetmap.org/?mlat={lat}&mlon={lon}#map=16/{lat}/{lon}"
                )
                website = props.get("website") or raw.get("website")
                results.append(PlaceResult(
                    provider=self.provider_name,
                    provider_id=place_id,
                    name=str(name),
                    latitude=lat,
                    longitude=lon,
                    address=address,
                    primary_type=categories[0] if categories else None,
                    types=categories,
                    website_url=website,
                    source_url=source_url,
                    attributions=[
                        PlaceAttribution(provider="Powered by Geoapify", provider_uri="https://www.geoapify.com/"),
                        PlaceAttribution(provider="© OpenStreetMap contributors", provider_uri="https://www.openstreetmap.org/copyright"),
                    ],
                    retrieved_at=retrieved_at,
                    data_status="provider_result",
                ))
                if len(results) >= max_results:
                    break
            return results
        except httpx.TimeoutException as exc:
            raise PlacesTimeoutError("Geoapify place research timed out.") from exc
        except PlacesProviderError:
            raise
        except httpx.HTTPStatusError as exc:
            raise PlacesProviderError(f"Geoapify returned HTTP {exc.response.status_code}.") from exc
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            raise PlacesProviderError("Geoapify returned an unreadable response.") from exc

    @staticmethod
    def _raise_for_response(response: httpx.Response, api: str) -> None:
        if response.status_code == 429:
            raise PlacesRateLimitError(f"Geoapify {api} rate limit reached.")
        response.raise_for_status()


def _is_nonpublic_or_infrastructure(raw: dict) -> bool:
    """Exclude provider-tagged private homes and transport infrastructure."""
    access = str(raw.get("access") or "").casefold()
    if access in {"private", "no"}:
        return True
    tourism = str(raw.get("tourism") or "").casefold()
    historic = str(raw.get("historic") or "").casefold()
    if raw.get("highway") and not tourism and not historic:
        return True
    building = str(raw.get("building") or "").casefold()
    if building in {"house", "residential"} and not tourism and not historic:
        return True
    amenity = str(raw.get("amenity") or "").casefold()
    if amenity in {"bus_station", "bus_terminal", "bus_depot"} and not tourism and not historic:
        return True
    name = str(raw.get("name") or "").casefold()
    landuse = str(raw.get("landuse") or "").casefold()
    if (landuse == "cemetery" or any(term in name for term in ("graveyard", "cemetery"))) and not historic:
        return True
    return False


class OpenStreetMapProvider:
    """Keyless OSM search via Nominatim geocoding and public Overpass API."""

    provider_name = "openstreetmap"
    nominatim_endpoint = "https://nominatim.openstreetmap.org/search"
    overpass_endpoint = "https://overpass-api.de/api/interpreter"
    user_agent = "RoadwiseTripPlanner/0.1 (destination research)"

    def __init__(self, *, timeout_seconds: float = 20.0, client: httpx.Client | None = None):
        self.timeout_seconds = timeout_seconds
        self.client = client or httpx.Client(timeout=timeout_seconds)
        self.client.headers["User-Agent"] = self.user_agent

    def search(self, queries: list[str], *, max_results: int = 10) -> list[PlaceResult]:
        if not queries:
            return []
        retrieved_at = datetime.now(timezone.utc)
        try:
            origin = queries[0].split(" near ")[-1].strip()
            geocode = self.client.get(
                self.nominatim_endpoint,
                params={"q": origin, "format": "jsonv2", "limit": 1},
                timeout=self.timeout_seconds,
            )
            if geocode.status_code == 429:
                raise PlacesRateLimitError("OpenStreetMap geocoding rate limit reached.")
            geocode.raise_for_status()
            matches = geocode.json()
            if not matches:
                return []
            lat, lon = float(matches[0]["lat"]), float(matches[0]["lon"])
            radius = 50_000
            overpass_query = (
                f"[out:json][timeout:15];("
                f"nwr(around:{radius},{lat},{lon})[tourism~\"^(attraction|museum|viewpoint|zoo|theme_park|gallery|aquarium)$\"];"
                f"nwr(around:{radius},{lat},{lon})[historic~\"^(castle|monument|archaeological_site|ruins)$\"];"
                f"nwr(around:{radius},{lat},{lon})[leisure~\"^(park|nature_reserve)$\"];"
                f");out center {min(max_results, 20)};"
            )
            response = self.client.post(self.overpass_endpoint, data={"data": overpass_query}, timeout=self.timeout_seconds)
            if response.status_code == 429:
                raise PlacesRateLimitError("OpenStreetMap Overpass rate limit reached; retry later.")
            response.raise_for_status()
            results: list[PlaceResult] = []
            seen: set[str] = set()
            for raw in response.json().get("elements", []):
                tags = raw.get("tags") or {}
                name = tags.get("name")
                location = raw.get("center") or raw
                if not name or location.get("lat") is None or location.get("lon") is None:
                    continue
                element_type, element_id = raw.get("type"), raw.get("id")
                place_key = f"{element_type}/{element_id}"
                if place_key in seen:
                    continue
                seen.add(place_key)
                primary_type = next((tags.get(key) for key in ("tourism", "historic", "leisure") if tags.get(key)), None)
                results.append(PlaceResult(
                    provider=self.provider_name,
                    provider_id=place_key,
                    name=name,
                    latitude=location["lat"],
                    longitude=location["lon"],
                    address=", ".join(filter(None, [tags.get("addr:street"), tags.get("addr:city")])) or None,
                    primary_type=primary_type,
                    types=[f"{key}={tags[key]}" for key in ("tourism", "historic", "leisure", "amenity") if tags.get(key)],
                    website_url=tags.get("website"),
                    source_url=f"https://www.openstreetmap.org/{element_type}/{element_id}",
                    attributions=[PlaceAttribution(provider="© OpenStreetMap contributors", provider_uri="https://www.openstreetmap.org/copyright")],
                    retrieved_at=retrieved_at,
                    data_status="provider_result",
                ))
                if len(results) >= max_results:
                    break
            return results
        except httpx.TimeoutException as exc:
            raise PlacesTimeoutError("OpenStreetMap search timed out.") from exc
        except PlacesProviderError:
            raise
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (429, 504):
                raise PlacesRateLimitError("OpenStreetMap service is busy; retry later.") from exc
            raise PlacesProviderError(f"OpenStreetMap returned HTTP {exc.response.status_code}.") from exc
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            raise PlacesProviderError("OpenStreetMap returned an unreadable response.") from exc


def get_places_provider(provider: str, api_key: str = "", geoapify_api_key: str = "") -> PlacesProvider:
    if provider == "google":
        return GooglePlacesProvider(api_key)
    if provider == "geoapify":
        return GeoapifyPlacesProvider(geoapify_api_key)
    if provider == "mock":
        return MockPlacesProvider()
    if provider in ("osm", "openstreetmap"):
        return OpenStreetMapProvider()
    raise PlacesProviderError("PLACES_PROVIDER must be 'mock', 'osm', 'google', or 'geoapify'.")


def place_queries(origin: str, interests: list[str]) -> list[str]:
    queries = [f"tourist attractions near {origin}"]
    queries.extend(f"{interest} attractions near {origin}" for interest in interests[:2])
    return queries
