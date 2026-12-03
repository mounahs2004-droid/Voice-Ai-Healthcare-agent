"""
config.py — centralised settings loaded from .env via pydantic-settings.
"""
from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Groq (free LLM)
    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"

    # STT / TTS
    deepgram_api_key: str = ""
    elevenlabs_api_key: str = ""
    elevenlabs_voice_en: str = "21m00Tcm4TlvDq8ikWAM"
    elevenlabs_voice_hi: str = "pNInz6obpgDQGcFmaJgB"
    elevenlabs_voice_ta: str = "onwK4e9ZLuTAKqWW03F9"

    # Redis
    redis_url: str = "redis://localhost:6379/0"
    session_ttl: int = 3600
    user_memory_ttl: int = 2592000

    # Database
    database_url: str = "sqlite+aiosqlite:///./health.db"

    # App
    app_env: str = "development"
    log_level: str = "DEBUG"
    cors_origins: str = "http://localhost:5173,http://localhost:3000"

    # Celery
    celery_broker_url: str = "redis://localhost:6379/1"
    celery_result_backend: str = "redis://localhost:6379/2"

    # Twilio
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_from_number: str = ""
    public_base_url: str = "http://localhost:8000"

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",")]

    @property
    def voice_id_for(self) -> dict[str, str]:
        return {
            "en": self.elevenlabs_voice_en,
            "hi": self.elevenlabs_voice_hi,
            "ta": self.elevenlabs_voice_ta,
        }



def get_settings() -> Settings:
    return Settings()


settings = get_settings()