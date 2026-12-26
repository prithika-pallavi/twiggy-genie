"""All settings in one place.

Values come from environment variables, or from a file called .env in the project root.
Nothing here is secret by default, so the app runs on a fresh laptop with no setup.
"""

import os
from pathlib import Path

from pydantic import ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=PROJECT_DIR / ".env", env_file_encoding="utf-8", extra="ignore", validate_default=True)

    # Where the data lives. Blank means a SQLite file, which needs no setup. Use a Postgres URL when deployed.
    database_url: str = ""

    # The address people use to reach this server. Render sets RENDER_EXTERNAL_URL for us.
    public_url: str = ""
    host: str = "127.0.0.1"  # only this computer. The Dockerfile sets 0.0.0.0, so the deployed server is reachable.
    port: int = 8000

    # Delivery time. ETA = kitchen time + road distance / speed.
    travel_speed_kmh: float = 25.0
    road_factor: float = 1.3  # roads are about 30% longer than a straight line

    # Order simulator. 12 means one minute of delivery time passes every 5 real seconds.
    sim_speed: float = 12.0

    # Confirmation rules.
    confirmation_minutes: int = 10
    second_confirm_above: int = 2000

    # The dataset has a live is_open flag and advertised hours. The flag decides who can take orders.
    # Turn this on to also refuse orders outside the advertised hours.
    enforce_open_hours: bool = False

    # Optional LLM keys. Genie works without any of them. The first key found is tried first.
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    groq_backup_model: str = "openai/gpt-oss-20b"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"
    openrouter_api_key: str = ""
    openrouter_model: str = "openai/gpt-oss-120b"
    # Any other service that speaks the OpenAI chat format, for example a model on your own computer.
    llm_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    # Price of the model in US dollars per million tokens. Used only to report cost in the evals.
    llm_input_price: float = 0.0
    llm_output_price: float = 0.0

    # "auto" uses the rules first and the LLM for what the rules cannot read. "rules" never calls an LLM.
    genie_mode: str = "auto"

    @field_validator("database_url", "groq_api_key", "gemini_api_key", "openrouter_api_key", "llm_url")
    @classmethod
    def blank_means_unset(cls, value: str, field: ValidationInfo) -> str:
        """Some hosts do not allow an empty value, so "none" counts as empty too."""
        value = "" if value.strip().lower() == "none" else value.strip()
        if field.field_name == "database_url" and not value:
            return f"sqlite+aiosqlite:///{(BACKEND_DIR / 'twiggy.db').as_posix()}"
        return value

    @property
    def base_url(self) -> str:
        url = self.public_url or os.environ.get("RENDER_EXTERNAL_URL") or f"http://localhost:{self.port}"
        return url.rstrip("/")

    @property
    def is_https(self) -> bool:
        return self.base_url.startswith("https://")


settings = Settings()
