"""Validated application settings loaded from the environment or backend/.env."""

from pathlib import Path
from typing import Annotated

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration. JWT_SECRET has no default on purpose."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Core
    ENV: str = "development"
    DEBUG: bool = False
    LOG_LEVEL: str = "INFO"
    APP_NAME: str = "CerviNexa"

    # Database
    DATABASE_URL: str = "sqlite:///./nextcervical_dev.db"

    # Auth
    JWT_SECRET: str = Field(..., min_length=32)
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_MINUTES: int = Field(default=15, gt=0)
    REFRESH_TOKEN_DAYS: int = Field(default=7, gt=0)
    TWO_FACTOR_TOKEN_MINUTES: int = Field(default=5, gt=0)
    PASSWORD_RESET_MINUTES: int = Field(default=30, gt=0)
    TOTP_ISSUER: str = "CerviNexa"
    LOGIN_RATE_LIMIT: str = "5/minute"
    FRONTEND_URL: str = "http://localhost:5173"

    # CORS
    CORS_ORIGINS: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )

    # Storage / uploads
    UPLOAD_DIR: Path = Path("./var/uploads")
    MAX_UPLOAD_MB: int = Field(default=20, gt=0)
    MAX_IMAGES_PER_ANALYSIS: int = Field(default=12, gt=0)

    # Model
    MODEL_PATH: Path = Path("../ml/models/model.pt")
    MODEL_SHA256: str | None = None
    # Physical pixel size of your microscope images, shown as a scale bar (Herlev: 0.201)
    MICRONS_PER_PIXEL: float | None = None

    # Optional: folder with the built frontend (npm run build -> dist). When set, the API also serves
    # the website, so the whole app runs as one process (used by the Colab demo notebook).
    FRONTEND_DIST: Path | None = None

    # Bootstrap admin (used by `python -m app.seed`)
    ADMIN_EMAIL: str | None = None
    ADMIN_PASSWORD: str | None = None

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def parse_cors_origins(cls, value):
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @field_validator("MICRONS_PER_PIXEL", "FRONTEND_DIST", mode="before")
    @classmethod
    def empty_float(cls, value):
        return None if value in ("", None) else value

    @field_validator("MODEL_SHA256", mode="before")
    @classmethod
    def validate_model_sha256(cls, value):
        if value in (None, ""):
            return None
        if len(value) != 64 or any(c not in "0123456789abcdefABCDEF" for c in value):
            raise ValueError("MODEL_SHA256 must be a 64-character hexadecimal SHA-256 digest")
        return value.lower()

    @property
    def is_production(self) -> bool:
        return self.ENV.strip().lower() == "production"

    @property
    def max_upload_bytes(self) -> int:
        return self.MAX_UPLOAD_MB * 1024 * 1024


try:
    settings = Settings()
except Exception as exc:  # pragma: no cover - startup guard
    if "JWT_SECRET" in str(exc):
        raise RuntimeError(
            "JWT_SECRET is required (minimum 32 characters). Set it in backend/.env. Generate one with: "
            'python -c "import secrets; print(secrets.token_hex(32))"'
        ) from exc
    raise
