from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Optional

class Settings(BaseSettings):
    PROJECT_NAME: str = "Ayurgreen Spices & Herbals - Inventory System"
    VERSION: str = "1.0.0"
    API_V1_STR: str = "/api/v1"
    
    # Defaults to SQLite async for test/standalone, supports PostgreSQL via env
    DATABASE_URL: str = "sqlite+aiosqlite:///./ayurgreen_inventory.db"
    
    # JWT & Security
    SECRET_KEY: str = "ayurgreen-super-secret-production-key-change-in-env-2026"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 12 # 12 hours
    
    TIMEZONE: str = "Asia/Kolkata"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
