"""Validated application settings loaded from environment or backend/.env."""

from pathlib import Path
from typing import Optional

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration. JWT_SECRET is deliberately required."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    DATABASE_URL: str = "sqlite:///./cervicare_dev.db"
    JWT_SECRET: str = Field(..., min_length=32)
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_MINUTES: int = Field(default=15, gt=0)
    REFRESH_TOKEN_DAYS: int = Field(default=7, gt=0)
    CORS_ORIGINS: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://localhost:3000",
            "http://127.0.0.1:5173",
        ]
    )
    UPLOAD_DIR: Path = Path("./var/uploads")
    MAX_UPLOAD_MB: int = Field(default=20, gt=0)
    MODEL_PATH: Path = Path("../ml/models/model.pt")
    MODEL_SHA256: Optional[str] = None
    DEBUG: bool = False
    ENV: str = "development"

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def parse_cors_origins(cls, value):
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @field_validator("MODEL_SHA256")
    @classmethod
    def validate_model_sha256(cls, value):
        if value is not None and (len(value) != 64 or any(c not in "0123456789abcdefABCDEF" for c in value)):
            raise ValueError("MODEL_SHA256 must be a 64-character hexadecimal SHA-256 digest")
        return value.lower() if value else value

    @property
    def is_production(self) -> bool:
        return self.ENV.strip().lower() == "production"


try:
    settings = Settings()
except Exception as exc:
    if "JWT_SECRET" in str(exc):
        raise RuntimeError(
            "JWT_SECRET is required (minimum 32 characters). Set it in backend/.env "
            "or in the process environment before starting the API."
        ) from exc
    raise
