import os
import sys
from datetime import timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
INSTANCE_DIR = BASE_DIR / "instance"


def resolve_database_uri() -> str:
    """Resolve database URI from DATABASE_URL, SQLITE_DB_PATH, or writable instance dir."""
    database_url = os.environ.get("DATABASE_URL", "").strip()
    if database_url:
        if database_url.startswith("postgres://"):
            database_url = database_url.replace("postgres://", "postgresql://", 1)
        return database_url

    sqlite_path = os.environ.get("SQLITE_DB_PATH", "").strip()
    if sqlite_path:
        db_path = Path(sqlite_path).resolve()
        try:
            db_path.parent.mkdir(parents=True, exist_ok=True)
            if os.access(db_path.parent, os.W_OK):
                return f"sqlite:///{db_path.as_posix()}"
            print(
                f"[EventSync] Warning: '{db_path.parent}' is not writable; "
                f"falling back to local instance directory '{INSTANCE_DIR}'.",
                file=sys.stderr,
            )
        except OSError as exc:
            print(
                f"[EventSync] Warning: cannot use SQLITE_DB_PATH '{sqlite_path}' ({exc}); "
                f"falling back to local instance directory '{INSTANCE_DIR}'.",
                file=sys.stderr,
            )

    INSTANCE_DIR.mkdir(parents=True, exist_ok=True)
    default_db = (INSTANCE_DIR / "eventsync.db").resolve()
    return f"sqlite:///{default_db.as_posix()}"


class BaseConfig:
    """Base configuration shared across environments."""

    APP_TITLE = "EventSync – Live Workshop Check-In"
    SECRET_KEY = os.environ.get("SECRET_KEY") or "dev-only-eventsync-insecure-key-change-me"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        "connect_args": {"timeout": 15, "check_same_thread": False},
        "pool_pre_ping": True,
    }
    WTF_CSRF_ENABLED = os.environ.get("WTF_CSRF_ENABLED", "true").lower() == "true"
    WTF_CSRF_TIME_LIMIT = 3600
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_DURATION = timedelta(days=7)
    PERMANENT_SESSION_LIFETIME = timedelta(hours=12)
    CHECKIN_TOKEN_TTL_SECONDS = int(os.environ.get("CHECKIN_TOKEN_TTL_SECONDS", "300"))
    AUTO_SEED = os.environ.get("AUTO_SEED", "true").lower() == "true"


class DevelopmentConfig(BaseConfig):
    """Local development configuration."""

    DEBUG = True

    @property
    def SQLALCHEMY_DATABASE_URI(self) -> str:
        return resolve_database_uri()


class TestingConfig(BaseConfig):
    """Isolated test suite configuration."""

    TESTING = True
    WTF_CSRF_ENABLED = False
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    CHECKIN_TOKEN_TTL_SECONDS = 300
    AUTO_SEED = False


class ProductionConfig(BaseConfig):
    """Production configuration for Render deployment."""

    DEBUG = False
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "true").lower() == "true"
    REMEMBER_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "true").lower() == "true"

    @property
    def SQLALCHEMY_DATABASE_URI(self) -> str:
        return resolve_database_uri()

    @classmethod
    def validate(cls) -> None:
        secret = os.environ.get("SECRET_KEY", "").strip()
        if not secret or secret == "dev-only-eventsync-insecure-key-change-me":
            raise RuntimeError(
                "SECRET_KEY environment variable must be set to a strong random value in production."
            )


CONFIG_MAP = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
}
