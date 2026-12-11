import pytest

from app.config import validate_production_configuration


def test_production_configuration_accepts_durable_database_secret_and_exact_origin():
    validate_production_configuration(
        database_url="postgresql+psycopg://app:secret@db.example.com/newzz",
        admin_api_key="a" * 48,
        cors_origins="https://newzz.example.com",
    )


@pytest.mark.parametrize(
    ("database_url", "admin_api_key", "cors_origins", "message"),
    [
        ("sqlite:///newsreels.db", "a" * 48, "https://newzz.example.com", "PostgreSQL"),
        ("postgresql://app:secret@localhost/newzz", "a" * 48, "https://newzz.example.com", "localhost"),
        ("postgresql://app:secret@db.example.com/newzz", "change-me-local-only", "https://newzz.example.com", "ADMIN_API_KEY"),
        ("postgresql://app:secret@db.example.com/newzz", "a" * 48, "*", "CORS_ORIGINS"),
        ("postgresql://app:secret@db.example.com/newzz", "a" * 48, "http://localhost:3000", "CORS_ORIGINS"),
    ],
)
def test_production_configuration_rejects_development_defaults(
    database_url, admin_api_key, cors_origins, message
):
    with pytest.raises(RuntimeError, match=message):
        validate_production_configuration(
            database_url=database_url,
            admin_api_key=admin_api_key,
            cors_origins=cors_origins,
        )
