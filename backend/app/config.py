from functools import lru_cache

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    GATEWAY_API_KEY: str = ""
    GATEWAY_BASE_URL: str = ""
    GATEWAY_MODEL: str = ""
    GATEWAY_FALLBACK_MODEL: str = ""
    CHAT_MODEL: str = "claude-haiku-5-5"
    GATEWAY_TIMEOUT: int = 90
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-2.5-flash"
    GEMINI_TIMEOUT: int = 45
    DATA_DIR: str = "./data"
    WORKER_COUNT: int = 2
    MAX_PAGES: int = 5
    MAX_BATCH_FILES: int = 50

    class Config:
        env_file = (".env", "../.env")
        case_sensitive = True
        extra = "ignore"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
