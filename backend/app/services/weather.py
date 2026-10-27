from datetime import date, datetime, timedelta, timezone
from typing import Protocol

import httpx
from pydantic import AnyHttpUrl, BaseModel, Field


class DailyForecast(BaseModel):
    date: date
    temperature_max_c: float | None = None
    precipitation_probability_max: float | None = Field(default=None, ge=0, le=100)
    precipitation_sum_mm: float | None = Field(default=None, ge=0)
    weather_code: int | None = None


class WeatherResult(BaseModel):
    provider: str | None = None
    status: str
    reason: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    daily: list[DailyForecast] = Field(default_factory=list)
    source_url: AnyHttpUrl | None = None
    retrieved_at: datetime | None = None


class WeatherProviderError(RuntimeError):
    pass


class WeatherRateLimitError(WeatherProviderError):
    pass


class WeatherTimeoutError(WeatherProviderError):
    pass


class WeatherProvider(Protocol):
    def forecast(self, *, latitude: float, longitude: float, start_date: date, duration_days: int) -> WeatherResult: ...


class OpenMeteoProvider:
    endpoint = "https://api.open-meteo.com/v1/forecast"

    def __init__(
        self,
        *,
        endpoint: str = "https://api.open-meteo.com/v1/forecast",
        api_key: str = "",
        timeout_seconds: float = 8.0,
        client: httpx.Client | None = None,
    ):
        self.endpoint = endpoint
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds
        self.client = client or httpx.Client(timeout=timeout_seconds)

    def forecast(self, *, latitude: float, longitude: float, start_date: date, duration_days: int) -> WeatherResult:
        today = date.today()
        if start_date < today or (start_date - today).days + duration_days > 16:
            return WeatherResult(
                status="unavailable",
                reason="Open-Meteo forecast is available only for dates within its 16-day forecast horizon.",
                latitude=latitude,
                longitude=longitude,
            )
        params = {
            "latitude": latitude,
            "longitude": longitude,
            "daily": "temperature_2m_max,precipitation_probability_max,precipitation_sum,weather_code",
            "timezone": "auto",
            "start_date": start_date.isoformat(),
            "end_date": (start_date + timedelta(days=duration_days - 1)).isoformat(),
        }
        if self.api_key:
            params["apikey"] = self.api_key
        try:
            response = self.client.get(self.endpoint, params=params, timeout=self.timeout_seconds)
            if response.status_code == 429:
                raise WeatherRateLimitError("Open-Meteo rate limit reached.")
            response.raise_for_status()
            body = response.json()
        except httpx.TimeoutException as exc:
            raise WeatherTimeoutError("Open-Meteo request timed out.") from exc
        except WeatherProviderError:
            raise
        except httpx.HTTPStatusError as exc:
            raise WeatherProviderError(f"Open-Meteo returned HTTP {exc.response.status_code}.") from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise WeatherProviderError("Open-Meteo returned an unreadable response.") from exc

        daily = body.get("daily") or {}
        dates = daily.get("time") or []
        forecasts = [
            DailyForecast(
                date=day,
                temperature_max_c=_at(daily.get("temperature_2m_max"), index),
                precipitation_probability_max=_at(daily.get("precipitation_probability_max"), index),
                precipitation_sum_mm=_at(daily.get("precipitation_sum"), index),
                weather_code=_at(daily.get("weather_code"), index),
            )
            for index, day in enumerate(dates)
        ]
        return WeatherResult(
            provider="open_meteo",
            status="available" if forecasts else "unavailable",
            reason=None if forecasts else "Open-Meteo returned no forecast for the requested dates.",
            latitude=body.get("latitude", latitude),
            longitude=body.get("longitude", longitude),
            daily=forecasts,
            source_url="https://open-meteo.com/",
            retrieved_at=datetime.now(timezone.utc),
        )


def get_weather_provider(
    provider: str,
    *,
    endpoint: str = "https://api.open-meteo.com/v1/forecast",
    api_key: str = "",
) -> WeatherProvider | None:
    if provider == "none":
        return None
    if provider == "open_meteo":
        return OpenMeteoProvider(endpoint=endpoint, api_key=api_key)
    raise WeatherProviderError("WEATHER_PROVIDER must be 'none' or 'open_meteo'.")


def unavailable_weather(reason: str = "Weather provider is not configured.") -> WeatherResult:
    return WeatherResult(status="unavailable", reason=reason)


def _at(values: list | None, index: int):
    return values[index] if values is not None and index < len(values) else None
