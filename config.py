"""Centralized application configuration, database settings, and API keys."""

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote_plus

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_ENV_PATH = BASE_DIR / ".env"

_MASK = "***"


@dataclass(frozen=True)
class Config:
    """
    Centralized project configuration loaded automatically from `.env` and `os.environ`.

    Note: Seller marketplace credentials (Amazon, Myntra, etc.) are stored encrypted
    per user in PostgreSQL rather than in static environment configuration.
    """

    # --- Application & Storage Paths ---
    app_env: str = "development"
    upload_dir: Path = BASE_DIR / "uploads"
    output_dir: Path = BASE_DIR / "outputs"
    max_source_upload_mb: int = 25
    max_template_upload_mb: int = 20
    max_ready_catalog_upload_mb: int = 12
    max_media_upload_mb: int = 8
    max_media_upload_count: int = 8

    # --- JWT & User Authentication ---
    jwt_secret: str = ""
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60
    bcrypt_rounds: int = 12

    # --- PostgreSQL & Credential Encryption ---
    database_url: str = ""
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "excel_matcher"
    postgres_user: str = "postgres"
    postgres_password: str = ""
    credentials_encryption_key: str = ""

    # --- AI Image Generation (Nano Banana / Gemini) ---
    gemini_api_key: str = ""
    nano_banana_model: str = "gemini-nano-banana-2.1"

    # --- Free Image Hosting (ImgBB) ---
    imgbb_api_key: str = ""
    imgbb_timeout: int = 30

    # --- Email Delivery (Resend SMTP & Generic SMTP) & OTP Authentication ---
    resend_api_key: str = ""
    resend_smtp_host: str = "smtp.resend.com"
    resend_smtp_port: int = 587
    resend_smtp_user: str = "resend"
    resend_from_email: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_use_tls: bool = True
    smtp_from_email: str = ""
    smtp_from_name: str = "Catazo"
    otp_expire_minutes: int = 10
    otp_max_attempts: int = 5
    otp_resend_cooldown_seconds: int = 60

    @classmethod
    def from_env(
        cls,
        env_file: Optional[Path | str] = DEFAULT_ENV_PATH,
        override: bool = False,
    ) -> "Config":
        """Load `.env` (if present) into environment variables and construct a Config instance."""
        if env_file is not None:
            env_path = Path(env_file)
            if env_path.is_file():
                load_dotenv(dotenv_path=env_path, override=override)

        def _env(key: str, default: str = "") -> str:
            return os.getenv(key, default).strip()

        def _env_int(key: str, default: int) -> int:
            raw = _env(key)
            if not raw:
                return default
            try:
                return int(raw)
            except ValueError as exc:
                raise ValueError(
                    f"Environment variable {key} must be an integer, got '{raw}'."
                ) from exc

        def _env_bool(key: str, default: bool) -> bool:
            raw = _env(key).lower()
            if not raw:
                return default
            return raw in ("1", "true", "yes", "on")

        return cls(
            app_env=_env("APP_ENV", "development"),
            upload_dir=Path(_env("UPLOAD_DIR", str(BASE_DIR / "uploads"))),
            output_dir=Path(_env("OUTPUT_DIR", str(BASE_DIR / "outputs"))),
            max_source_upload_mb=_env_int("MAX_SOURCE_UPLOAD_MB", 25),
            max_template_upload_mb=_env_int("MAX_TEMPLATE_UPLOAD_MB", 20),
            max_ready_catalog_upload_mb=_env_int("MAX_READY_CATALOG_UPLOAD_MB", 12),
            max_media_upload_mb=_env_int("MAX_MEDIA_UPLOAD_MB", 8),
            max_media_upload_count=_env_int("MAX_MEDIA_UPLOAD_COUNT", 8),
            jwt_secret=_env("JWT_SECRET"),
            jwt_algorithm=_env("JWT_ALGORITHM", "HS256"),
            jwt_expire_minutes=_env_int("JWT_EXPIRE_MINUTES", 60),
            bcrypt_rounds=_env_int("BCRYPT_ROUNDS", 12),
            database_url=_env("DATABASE_URL"),
            postgres_host=_env("POSTGRES_HOST", "localhost"),
            postgres_port=_env_int("POSTGRES_PORT", 5432),
            postgres_db=_env("POSTGRES_DB", "excel_matcher"),
            postgres_user=_env("POSTGRES_USER", "postgres"),
            postgres_password=_env("POSTGRES_PASSWORD"),
            credentials_encryption_key=_env("CREDENTIALS_ENCRYPTION_KEY"),
            gemini_api_key=_env("GEMINI_API_KEY") or _env("GOOGLE_API_KEY"),
            nano_banana_model=_env("NANO_BANANA_MODEL", "gemini-nano-banana-2.1"),
            imgbb_api_key=_env("IMGBB_API_KEY"),
            imgbb_timeout=_env_int("IMGBB_TIMEOUT", 30),
            resend_api_key=_env("RESEND_API_KEY"),
            resend_smtp_host=_env("RESEND_SMTP_HOST", "smtp.resend.com"),
            resend_smtp_port=_env_int("RESEND_SMTP_PORT", 587),
            resend_smtp_user=_env("RESEND_SMTP_USER", "resend"),
            resend_from_email=_env("RESEND_FROM_EMAIL"),
            smtp_host=_env("SMTP_HOST"),
            smtp_port=_env_int("SMTP_PORT", 587),
            smtp_user=_env("SMTP_USER"),
            smtp_password=_env("SMTP_PASSWORD"),
            smtp_use_tls=_env_bool("SMTP_USE_TLS", True),
            smtp_from_email=_env("SMTP_FROM_EMAIL") or _env("SMTP_USER"),
            smtp_from_name=_env("SMTP_FROM_NAME", "Catazo"),
            otp_expire_minutes=_env_int("OTP_EXPIRE_MINUTES", 10),
            otp_max_attempts=_env_int("OTP_MAX_ATTEMPTS", 5),
            otp_resend_cooldown_seconds=_env_int("OTP_RESEND_COOLDOWN_SECONDS", 60),
        )

    @property
    def resolved_database_url(self) -> str:
        """Return explicit DATABASE_URL or build a PostgreSQL DSN from POSTGRES_* settings."""
        if self.database_url:
            return self.database_url
        user = quote_plus(self.postgres_user)
        password = quote_plus(self.postgres_password)
        auth = f"{user}:{password}" if self.postgres_password else user
        return (
            f"postgresql+psycopg2://{auth}@"
            f"{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    def validate_required(self, fields: Optional[List[str]] = None) -> None:
        """Ensure required configuration attributes are populated and non-empty."""
        to_check = fields or ["jwt_secret", "credentials_encryption_key"]
        missing: List[str] = []
        for field_name in to_check:
            val = getattr(self, field_name, "")
            if not str(val or "").strip():
                missing.append(field_name)
        if missing:
            raise ValueError(
                f"Missing required configuration values: {', '.join(missing)}"
            )

    def safe_summary(self) -> Dict[str, Any]:
        """Return non-sensitive settings with secrets masked for safe logging."""
        return {
            "app_env": self.app_env,
            "upload_dir": str(self.upload_dir),
            "output_dir": str(self.output_dir),
            "max_source_upload_mb": self.max_source_upload_mb,
            "max_template_upload_mb": self.max_template_upload_mb,
            "max_ready_catalog_upload_mb": self.max_ready_catalog_upload_mb,
            "max_media_upload_mb": self.max_media_upload_mb,
            "max_media_upload_count": self.max_media_upload_count,
            "jwt_algorithm": self.jwt_algorithm,
            "jwt_expire_minutes": self.jwt_expire_minutes,
            "jwt_secret": _MASK if self.jwt_secret else "",
            "bcrypt_rounds": self.bcrypt_rounds,
            "postgres_host": self.postgres_host,
            "postgres_port": self.postgres_port,
            "postgres_db": self.postgres_db,
            "postgres_user": self.postgres_user,
            "database_url_configured": bool(self.database_url or self.postgres_host),
            "credentials_encryption_key": _MASK if self.credentials_encryption_key else "",
            "gemini_api_key": _MASK if self.gemini_api_key else "",
            "nano_banana_model": self.nano_banana_model,
            "imgbb_api_key": _MASK if self.imgbb_api_key else "",
            "imgbb_timeout": self.imgbb_timeout,
            "resend_api_key": _MASK if self.resend_api_key else "",
            "resend_smtp_host": self.resend_smtp_host,
            "resend_smtp_port": self.resend_smtp_port,
            "resend_smtp_user": self.resend_smtp_user,
            "resend_from_email": self.resend_from_email,
            "smtp_host": self.smtp_host,
            "smtp_port": self.smtp_port,
            "smtp_user": self.smtp_user,
            "smtp_password": _MASK if self.smtp_password else "",
            "smtp_use_tls": self.smtp_use_tls,
            "smtp_from_email": self.smtp_from_email,
            "otp_expire_minutes": self.otp_expire_minutes,
        }

    def __repr__(self) -> str:
        return f"Config({self.safe_summary()})"


def get_config(
    env_file: Optional[Path | str] = DEFAULT_ENV_PATH,
    override: bool = False,
) -> Config:
    """Create a fresh Config populated from `.env` and environment variables."""
    return Config.from_env(env_file=env_file, override=override)


# Default singleton loaded automatically on import.
config = Config.from_env()
