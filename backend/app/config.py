from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, model_validator
from pathlib import Path
from urllib.parse import urlsplit


_default_database = Path(__file__).resolve().parents[1] / "data" / "roadwise.sqlite3"
_default_observability_log = Path(__file__).resolve().parents[1] / "data" / "agent_runs.jsonl"


class Settings(BaseSettings):
    app_env: str = Field(default="development", pattern="^(development|test|production)$")
    llm_provider: str = Field(default="mock", pattern="^(mock|groq)$")
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-20b"
    places_provider: str = Field(default="mock", pattern="^(mock|google|geoapify|osm)$")
    google_places_api_key: str = ""
    geoapify_api_key: str = ""
    route_provider: str = Field(default="none", pattern="^(none|geoapify)$")
    weather_provider: str = Field(default="none", pattern="^(none|open_meteo)$")
    open_meteo_api_key: str = ""
    open_meteo_endpoint: str = "https://api.open-meteo.com/v1/forecast"
    frontend_origin: str = "http://localhost:5173"
    database_url: str = f"sqlite:///{_default_database}"
    observability_log_path: str = str(_default_observability_log)
    rate_limit_requests: int = Field(default=10, ge=1, le=10_000)
    rate_limit_window_seconds: int = Field(default=60, ge=1, le=86_400)
    max_request_body_bytes: int = Field(default=32_768, ge=1_024, le=1_048_576)

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @model_validator(mode="after")
    def validate_runtime_configuration(self):
        origins = [origin.strip() for origin in self.frontend_origin.split(",") if origin.strip()]
        if not origins:
            raise ValueError("FRONTEND_ORIGIN must contain at least one frontend origin.")
        for origin in origins:
            parsed = urlsplit(origin)
            if parsed.scheme not in ("http", "https") or not parsed.netloc or parsed.path not in ("", "/") or parsed.query or parsed.fragment:
                raise ValueError("FRONTEND_ORIGIN entries must be explicit HTTP(S) origins without paths or queries.")
            if "*" in origin:
                raise ValueError("Wildcard frontend origins are not allowed.")
        if self.app_env != "production":
            return self
        if any("localhost" in origin or "127.0.0.1" in origin for origin in origins):
            raise ValueError("Production FRONTEND_ORIGIN must list public frontend origins, not localhost.")
        if self.database_url.startswith("sqlite"):
            raise ValueError("Production requires a persistent PostgreSQL DATABASE_URL.")
        if self.llm_provider == "groq" and not self.groq_api_key:
            raise ValueError("GROQ_API_KEY is required when LLM_PROVIDER=groq.")
        if self.places_provider == "google" and not self.google_places_api_key:
            raise ValueError("GOOGLE_PLACES_API_KEY is required when PLACES_PROVIDER=google.")
        if (self.places_provider == "geoapify" or self.route_provider == "geoapify") and not self.geoapify_api_key:
            raise ValueError("GEOAPIFY_API_KEY is required for the configured Geoapify providers.")
        return self


settings = Settings()
