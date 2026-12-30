"""Unit tests for the centralized Config class, .env loading, and project wiring."""

from cryptography.fernet import Fernet
import pytest

from config import Config
from workflow.database import PostgresDatabase
from workflow.image_pipeline import ImgBBImageHost, NanoBananaAngleGenerator


def test_config_loads_values_automatically_from_env_file(tmp_path, monkeypatch):
    for key in (
        "APP_ENV",
        "JWT_SECRET",
        "JWT_EXPIRE_MINUTES",
        "BCRYPT_ROUNDS",
        "DATABASE_URL",
        "CREDENTIALS_ENCRYPTION_KEY",
        "GEMINI_API_KEY",
        "NANO_BANANA_MODEL",
        "IMGBB_API_KEY",
        "IMGBB_TIMEOUT",
    ):
        monkeypatch.delenv(key, raising=False)

    env_file = tmp_path / ".env"
    fernet_key = Fernet.generate_key().decode("utf-8")
    env_file.write_text(
        "\n".join(
            [
                "APP_ENV=production",
                "JWT_SECRET=test-jwt-secret",
                "JWT_EXPIRE_MINUTES=120",
                "BCRYPT_ROUNDS=10",
                "DATABASE_URL=postgresql+psycopg2://u:p@db:5432/prod_db",
                f"CREDENTIALS_ENCRYPTION_KEY={fernet_key}",
                "GEMINI_API_KEY=gem-key-123",
                "NANO_BANANA_MODEL=gemini-nano-banana-2.1",
                "IMGBB_API_KEY=imgbb-key-456",
                "IMGBB_TIMEOUT=45",
            ]
        ),
        encoding="utf-8",
    )

    cfg = Config.from_env(env_file=env_file, override=True)

    assert cfg.app_env == "production"
    assert cfg.jwt_secret == "test-jwt-secret"
    assert cfg.jwt_expire_minutes == 120
    assert cfg.bcrypt_rounds == 10
    assert cfg.resolved_database_url == "postgresql+psycopg2://u:p@db:5432/prod_db"
    assert cfg.gemini_api_key == "gem-key-123"
    assert cfg.nano_banana_model == "gemini-nano-banana-2.1"
    assert cfg.imgbb_api_key == "imgbb-key-456"
    assert cfg.imgbb_timeout == 45

    # Marketplace credentials belong in PostgresDatabase, not static Config
    assert not hasattr(cfg, "amazon_credentials")
    assert not hasattr(cfg, "myntra_credentials")

    # Workflow components inherit values loaded from .env via Config automatically
    host = ImgBBImageHost()
    assert host.api_key == "imgbb-key-456"
    assert host.timeout == 45

    gen = NanoBananaAngleGenerator(client=object())
    assert gen.model == "gemini-nano-banana-2.1"

    db = PostgresDatabase()
    assert db.bcrypt_rounds == 10


def test_resolved_database_url_builds_from_postgres_parts():
    cfg = Config(
        database_url="",
        postgres_host="db.internal",
        postgres_port=5433,
        postgres_db="catalog",
        postgres_user="app_user",
        postgres_password="p@ss:word/1",
    )
    assert (
        cfg.resolved_database_url
        == "postgresql+psycopg2://app_user:p%40ss%3Aword%2F1@db.internal:5433/catalog"
    )


def test_config_masks_secrets_and_validates_required():
    cfg = Config(
        jwt_secret="super-secret-jwt",
        credentials_encryption_key="super-secret-fernet",
        gemini_api_key="super-secret-gemini",
        imgbb_api_key="super-secret-imgbb",
        resend_api_key="re_super_secret",
        smtp_password="smtp-super-secret",
    )

    text = repr(cfg)
    assert "super-secret" not in text
    assert "re_super_secret" not in text
    assert cfg.safe_summary()["gemini_api_key"] == "***"
    assert cfg.safe_summary()["resend_api_key"] == "***"
    assert cfg.safe_summary()["smtp_password"] == "***"
    assert cfg.resend_smtp_host == "smtp.resend.com"
    assert cfg.resend_smtp_user == "resend"
    cfg.validate_required(["jwt_secret", "credentials_encryption_key", "gemini_api_key", "resend_api_key"])

    incomplete = Config(jwt_secret="")
    with pytest.raises(ValueError, match="jwt_secret"):
        incomplete.validate_required(["jwt_secret"])


def test_database_module_imports_using_config(monkeypatch):
    monkeypatch.setenv("CREDENTIALS_ENCRYPTION_KEY", Fernet.generate_key().decode("utf-8"))
    from config import config

    db = PostgresDatabase(engine=object(), session_factory=lambda: None)
    assert db._normalize_postgres_url(config.resolved_database_url).startswith("postgresql")


def test_api_module_imports_using_config():
    pytest.importorskip("fastapi")
    pytest.importorskip("jose")
    import api
    from config import config

    assert api.app.title == "Excel Matcher API"
    assert api.config.jwt_algorithm == config.jwt_algorithm
