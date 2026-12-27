"""All settings come from environment variables (see .env.example)."""
import logging
import secrets
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(ROOT / ".env", ".env"), extra="ignore")

    database_url: str = f"sqlite:///{ROOT / 'twiggy.db'}"
    jwt_secret: str = ""
    token_days: int = 45  # longer than the judging window
    data_dir: Path = ROOT / "data" / "raw"
    public_url: str = "http://localhost:8000"
    # Genie reaches the MCP server over real HTTP, like any other client.
    mcp_url: str = "http://127.0.0.1:8000/mcp"

    high_value_limit: int = 2000
    confirmation_ttl_seconds: int = 600
    sim_stage_seconds: int = 45  # each order stage lasts this long
    travel_kmph: float = 20.0
    road_factor: float = 1.3  # straight line -> road distance

    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    openrouter_api_key: str = ""
    openrouter_model: str = ""

    @field_validator("data_dir")
    @classmethod
    def from_repo_root(cls, path: Path) -> Path:
        """DATA_DIR=data/raw means the repo's data/raw, wherever the server is started from."""
        return path if path.is_absolute() else ROOT / path

    @field_validator("database_url")
    @classmethod
    def use_psycopg(cls, url: str) -> str:
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url[len(prefix):]
        return url


settings = Settings()
if not settings.jwt_secret:
    logging.getLogger("twiggy").warning("JWT_SECRET is not set: tokens will stop working on restart")
    settings.jwt_secret = secrets.token_urlsafe(48)
