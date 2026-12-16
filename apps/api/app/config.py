from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]


def normalize_database_url(url: str) -> str:
    """Normalize database connection URLs for PostgreSQL and SQLite.

    Ensures standard PostgreSQL URLs (e.g. from Supabase, Neon, Render) starting with
    'postgres://' or 'postgresql://' are mapped to 'postgresql+psycopg://' so the
    modern psycopg 3 driver is used without requiring legacy psycopg2.
    """
    if not url:
        return url
    trimmed = url.strip()
    if trimmed.startswith("postgres://"):
        return "postgresql+psycopg://" + trimmed[len("postgres://"):]
    if trimmed.startswith("postgresql://") and not trimmed.startswith("postgresql+"):
        return "postgresql+psycopg://" + trimmed[len("postgresql://"):]
    return trimmed




def redact_database_url(url: str) -> str:
    """Safely redacts database credentials from URL for diagnostic output and logs."""
    if not url:
        return "<empty>"
    try:
        from urllib.parse import urlsplit, urlunsplit
        parts = urlsplit(url)
        if parts.password:
            netloc = f"{parts.username or ''}:***@{parts.hostname or ''}"
            if parts.port:
                netloc += f":{parts.port}"
            return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))
        return url
    except Exception:
        return "<redacted>"


def validate_production_configuration(
    *, database_url: str, admin_api_key: str, cors_origins: str
) -> None:
    """Fail closed when production would start with development-only settings."""
    errors: list[str] = []
    normalized_db = normalize_database_url(database_url or "").lower()
    if not normalized_db or normalized_db.startswith("sqlite"):
        errors.append("DATABASE_URL must use durable PostgreSQL in production")
    if "@localhost" in normalized_db or "@127.0.0.1" in normalized_db:
        errors.append("DATABASE_URL must not point to localhost in production")

    key = (admin_api_key or "").strip()
    if key == "change-me-local-only" or len(key) < 32:
        errors.append("ADMIN_API_KEY must be a unique secret of at least 32 characters")

    origins = [origin.strip().lower() for origin in (cors_origins or "").split(",") if origin.strip()]
    if not origins or "*" in origins or any(
        "localhost" in origin or "127.0.0.1" in origin for origin in origins
    ):
        errors.append("CORS_ORIGINS must list production frontend origins only")

    if errors:
        raise RuntimeError("Production configuration invalid: " + "; ".join(errors))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(ROOT / ".env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    database_url: str = "postgresql+psycopg://newsreels:newsreels@localhost:5432/newsreels"
    redis_url: str = "redis://localhost:6379/0"
    llm_api_key: str = ""
    gemini_api_key: str = ""
    groq_api_key: str = ""
    openrouter_api_key: str = ""
    bhashini_user_id: str = ""
    bhashini_api_key: str = ""
    llm_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    llm_model: str = "gemini-3-flash-preview"
    groq_model: str = "openai/gpt-oss-20b"
    newsdata_api_key: str = ""
    locationiq_api_key: str = ""
    admin_api_key: str = "change-me-local-only"
    internal_ingestion_key: str = ""
    crawl_cooldown_seconds: int = 10
    ingest_interval_seconds: int = 900
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    cors_origins: str = "*"


settings = Settings()
