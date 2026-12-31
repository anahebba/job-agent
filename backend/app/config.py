"""All settings come from environment variables / the repo-root .env file."""
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_ENV = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT_ENV, extra="ignore")

    database_url: str = "postgresql+psycopg://jobagent:jobagent@localhost:5433/jobagent"
    jwt_secret: str = "change-me"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 24
    frontend_origin: str = "http://localhost:5173"

    # AI Nexus. With a key, letters, job pages, resumes and interview practice go through Nexus.
    # Only the agent still calls Claude itself, because it needs tools, and Nexus has none yet.
    nexus_base_url: str = "http://localhost:8090"
    nexus_api_key: str = ""

    # Empty = feature falls back to non-AI behaviour.
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-5-5"
    adzuna_app_id: str = ""
    adzuna_app_key: str = ""
    adzuna_country: str = "in"
    adzuna_min_interval_hours: float = 6  # don't re-fetch more often than this
    adzuna_max_calls_per_day: int = 30  # free tier is ~1,000 calls/month

    # Phase 5: agent
    agent_max_steps: int = 15  # max tool calls per run
    daily_run_enabled: bool = True
    daily_run_hour: int = 9  # local hour after which the daily run happens (once per day)
    daily_run_tz: str = "Asia/Kolkata"


settings = Settings()
