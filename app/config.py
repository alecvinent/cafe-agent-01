from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_PROJECT_ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    mongo_url: str
    db_name: str
    ai_model: str
    llm_provider: str
    llm_api_key: str = ""
    openrouter_api_key: str = ""
    llm_model: str = ""
    cors_origins: str
    host: str
    port: int
    environment_name: str

    cafe_api_base_url: str
    cafe_api_test_secret: str = ""

    api_key: str = ""

    whatsapp_contact: str = ""


settings = Settings()
