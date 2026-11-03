import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

from app.config import settings


router = APIRouter(prefix="/maps", tags=["maps"])
GEOAPIFY_TILE_URL = "https://maps.geoapify.com/v1/tile/osm-carto/{z}/{x}/{y}.png"


class MapConfig(BaseModel):
    provider: str = "geoapify"
    configured: bool
    tiles_url_template: str | None = None
    attribution: str = "Powered by Geoapify | © OpenStreetMap contributors"


@router.get("/config", response_model=MapConfig)
def map_config():
    configured = bool(settings.geoapify_api_key)
    return MapConfig(
        configured=configured,
        tiles_url_template="/api/maps/tiles/{z}/{x}/{y}.png" if configured else None,
    )


@router.get("/tiles/{z}/{x}/{y}.png", include_in_schema=False)
def geoapify_tile(z: int, x: int, y: int):
    """Proxy a Geoapify raster tile so the API key never reaches browser code."""
    if z < 0 or z > 20 or x < 0 or y < 0 or x >= 2**z or y >= 2**z:
        raise HTTPException(status_code=404, detail="Map tile not found.")
    if not settings.geoapify_api_key:
        raise HTTPException(status_code=503, detail="Geoapify map tiles are unavailable; configure GEOAPIFY_API_KEY on the backend.")
    try:
        response = httpx.get(
            GEOAPIFY_TILE_URL.format(z=z, x=x, y=y),
            params={"apiKey": settings.geoapify_api_key},
            timeout=8.0,
        )
    except httpx.TimeoutException as exc:
        raise HTTPException(status_code=504, detail="Map tile provider timed out.") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="Map tile provider request failed.") from exc
    if response.status_code == 429:
        raise HTTPException(status_code=503, detail="Map tile provider rate limit reached.")
    if response.status_code != 200 or not response.headers.get("content-type", "").startswith("image/png"):
        raise HTTPException(status_code=502, detail="Map tile provider returned an unavailable tile.")
    return Response(
        content=response.content,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=86400"},
    )
