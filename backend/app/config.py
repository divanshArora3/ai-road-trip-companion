from pydantic_settings import BaseSettings, SettingsConfigDict
from pathlib import Path


_default_database = Path(__file__).resolve().parents[1] / "data" / "roadwise.sqlite3"
_default_observability_log = Path(__file__).resolve().parents[1] / "data" / "agent_runs.jsonl"


class Settings(BaseSettings):
    app_env: str = "development"
    llm_provider: str = "mock"
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-20b"
    places_provider: str = "mock"
    google_places_api_key: str = ""
    geoapify_api_key: str = ""
    route_provider: str = "none"
    weather_provider: str = "none"
    open_meteo_api_key: str = ""
    open_meteo_endpoint: str = "https://api.open-meteo.com/v1/forecast"
    frontend_origin: str = "http://localhost:5173"
    database_url: str = f"sqlite:///{_default_database}"
    observability_log_path: str = str(_default_observability_log)

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
