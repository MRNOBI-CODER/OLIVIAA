from dataclasses import dataclass, fields
from functools import lru_cache
import os
from pathlib import Path
from typing import Literal


def _parse_id_list(raw: str) -> set[int]:
    result: set[int] = set()
    for part in str(raw or "").split(","):
        cleaned = part.strip()
        if cleaned.lstrip("-").isdigit():
            result.add(int(cleaned))
    return result


def _parse_str_list(raw: str) -> list[str]:
    return [part.strip() for part in str(raw or "").split(",") if part.strip()]


def _load_dotenv_file(path: str = ".env") -> dict[str, str]:
    env_map: dict[str, str] = {}
    p = Path(path)
    if not p.is_file():
        return env_map
    try:
        for raw_line in p.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                val = val[1:-1]
            if key:
                env_map[key.upper()] = val
    except Exception:
        pass
    return env_map


def _to_bool(val: object, default: bool) -> bool:
    if isinstance(val, bool):
        return val
    s = str(val).strip().lower()
    if s in {"1", "true", "yes", "on"}:
        return True
    if s in {"0", "false", "no", "off"}:
        return False
    return default


def _to_int(val: object, default: int) -> int:
    try:
        return int(str(val).strip())
    except Exception:
        return default


def _to_float(val: object, default: float) -> float:
    try:
        return float(str(val).strip())
    except Exception:
        return default


@dataclass
class Settings:
    telegram_bot_token: str = ""
    telegram_bot_username: str = ""
    bot_mode: Literal["polling", "webhook"] = "polling"
    webhook_url: str = ""
    webhook_port: int = 8080
    port: int = 8080
    welcome_media_url: str = ""
    arcade_webapp_url: str = "https://mrnobi-coder.github.io/OLIVIAA/"

    owner_ids: str = ""
    admin_ids: str = ""
    log_group_id: int = 0

    mongo_uri: str = "mongodb://localhost:27017"
    mongo_db_name: str = "olivia"

    cerebras_api_key: str = ""
    cerebras_api_keys: str = ""
    cerebras_model: str = "qwen-3.8-27b"

    gemini_api_key: str = ""
    gemini_api_keys: str = ""
    gemini_model: str = "gemini-helium"

    groq_api_key: str = ""
    groq_api_keys: str = ""
    groq_model: str = "qwen/qwen3.8-27b"

    openrouter_api_key: str = ""
    openrouter_model: str = "openrouter/free"

    # Optional ElevenLabs for ultra-natural human voice (edge-tts used as free fallback)
    elevenlabs_api_key: str = ""
    elevenlabs_voice_id: str = ""
    voice_name: str = "en-IN-NeerjaNeural"

    ai_timeout_seconds: float = 25.0
    enable_web_search: bool = True

    worker_id: str = "olivia-main-1"
    lease_ttl_seconds: int = 60
    force_lease_takeover: bool = True

    group_join_probability: float = 0.35
    group_min_gap_seconds: int = 12
    group_max_msgs_per_10min: int = 18
    group_silence_minutes: int = 60

    @classmethod
    def from_env(cls, env_file: str = ".env") -> "Settings":
        dotenv_vals = _load_dotenv_file(env_file)
        os_vals = {k.upper(): v for k, v in os.environ.items()}
        merged = {**dotenv_vals, **os_vals}

        kwargs: dict[str, object] = {}
        for f in fields(cls):
            raw = merged.get(f.name.upper())
            if raw is None or raw == "":
                continue
            default_val = f.default
            if isinstance(default_val, bool):
                kwargs[f.name] = _to_bool(raw, default_val)
            elif isinstance(default_val, int):
                kwargs[f.name] = _to_int(raw, default_val)
            elif isinstance(default_val, float):
                kwargs[f.name] = _to_float(raw, default_val)
            else:
                kwargs[f.name] = str(raw).strip()

        instance = cls(**kwargs)
        if len(instance.telegram_bot_token.strip()) < 10:
            raise ValueError("TELEGRAM_BOT_TOKEN is missing or too short (min 10 chars).")
        instance.group_join_probability = max(0.0, min(1.0, float(instance.group_join_probability)))
        instance.group_min_gap_seconds = max(3, int(instance.group_min_gap_seconds))
        instance.group_max_msgs_per_10min = max(1, int(instance.group_max_msgs_per_10min))
        instance.group_silence_minutes = max(10, int(instance.group_silence_minutes))
        return instance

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

    @property
    def all_cerebras_keys(self) -> list[str]:
        keys = _parse_str_list(self.cerebras_api_keys)
        if self.cerebras_api_key.strip() and self.cerebras_api_key.strip() not in keys:
            keys.insert(0, self.cerebras_api_key.strip())
        return keys


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings.from_env()
