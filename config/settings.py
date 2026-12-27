from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _parse_id_list(raw: str) -> set[int]:
    result: set[int] = set()
    for part in raw.split(","):
        cleaned = part.strip()
        if cleaned.isdigit():
            result.add(int(cleaned))
    return result


def _parse_str_list(raw: str) -> list[str]:
    return [part.strip() for part in raw.split(",") if part.strip()]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    telegram_bot_token: str = Field(..., min_length=10)
    telegram_bot_username: str = ""
    bot_mode: Literal["polling", "webhook"] = "polling"
    webhook_url: str = ""
    webhook_port: int = 8080
    port: int = 8080
    welcome_media_url: str = ""

    owner_ids: str = ""
    admin_ids: str = ""
    log_group_id: int = 0

    mongo_uri: str = "mongodb://localhost:27017"
    mongo_db_name: str = "olivia"

    gemini_api_key: str = ""
    gemini_api_keys: str = ""
    gemini_model: str = "gemini-2.5-flash"

    groq_api_key: str = ""
    groq_api_keys: str = ""
    groq_model: str = "llama-3.3-70b-versatile"

    openrouter_api_key: str = ""
    openrouter_model: str = "meta-llama/llama-3.3-70b-instruct:free"

    # Optional ElevenLabs for ultra-natural human voice (edge-tts used as free fallback)
    elevenlabs_api_key: str = ""
    elevenlabs_voice_id: str = ""
    voice_name: str = "hi-IN-SwaraNeural"

    ai_timeout_seconds: float = 30.0
    enable_web_search: bool = True

    worker_id: str = "olivia-main-1"
    lease_ttl_seconds: int = 60
    force_lease_takeover: bool = True

    group_join_probability: float = Field(default=0.35, ge=0.0, le=1.0)
    group_min_gap_seconds: int = Field(default=12, ge=3)
    group_max_msgs_per_10min: int = Field(default=18, ge=1)
    group_silence_minutes: int = Field(default=60, ge=10)

    @property
    def owner_id_set(self) -> set[int]:
        return _parse_id_list(self.owner_ids)

    @property
    def admin_id_set(self) -> set[int]:
        return _parse_id_list(self.admin_ids) | self.owner_id_set

    @property
    def all_gemini_keys(self) -> list[str]:
        keys = _parse_str_list(self.gemini_api_keys)
        if self.gemini_api_key.strip() and self.gemini_api_key.strip() not in keys:
            keys.insert(0, self.gemini_api_key.strip())
        return keys

    @property
    def all_groq_keys(self) -> list[str]:
        keys = _parse_str_list(self.groq_api_keys)
        if self.groq_api_key.strip() and self.groq_api_key.strip() not in keys:
            keys.insert(0, self.groq_api_key.strip())
        return keys


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
