"""Единственный источник конфигурации backend, читаемой из переменных окружения."""
from __future__ import annotations

import os
import sys
from urllib.parse import quote_plus

from dotenv import load_dotenv

load_dotenv()


def _str(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name, default)
    if value is None:
        return None
    value = value.strip()
    return value or default


def _int(name: str, default: int) -> int:
    raw = _str(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        raise RuntimeError(f"{name} must be an integer, got {raw!r}") from None


def _bool(name: str, default: bool = False) -> bool:
    raw = _str(name)
    if raw is None:
        return default
    return raw.lower() in {"1", "true", "yes", "on"}


# ─── База данных ──────────────────────────────────────────────────────────────
# Полный URL важнее отдельных частей: DATABASE_URL перекрывает их все разом.
DATABASE_URL = _str("DATABASE_URL")

DB_USER = _str("DB_USER", "user")
DB_PASS = _str("DB_PASS", "")
DB_HOST = _str("DB_HOST", "localhost")
DB_PORT = _int("DB_PORT", 5432)
DB_NAME = _str("DB_NAME", "smartchat")


def build_database_url() -> str:
    """URL для SQLAlchemy поверх psycopg 3.

    ``postgresql://`` из docker-compose/.env приводится к ``postgresql+psycopg``:
    второго драйвера в requirements нет. Логин и пароль экранируются —
    они могут содержать ``@``, ``:`` и ``/``.
    """
    if DATABASE_URL:
        if DATABASE_URL.startswith("postgresql://"):
            return "postgresql+psycopg://" + DATABASE_URL[len("postgresql://"):]
        return DATABASE_URL
    return (
        f"postgresql+psycopg://{quote_plus(DB_USER or '')}:{quote_plus(DB_PASS or '')}"
        f"@{DB_HOST}:{DB_PORT}/{DB_NAME}"
    )


# ─── Авторизация ──────────────────────────────────────────────────────────────
SECRET_KEY = _str("SECRET_KEY")
ALGORITHM = _str("ALGORITHM", "HS256")
ACCESS_TOKEN_EXPIRE_MINUTES = _int("ACCESS_TOKEN_EXPIRE_MINUTES", 10080)

# ─── Прочее ───────────────────────────────────────────────────────────────────
DEBUG = _bool("DEBUG", False)

# Демо-данные из макета создаются один раз, когда в users ещё нет никого.
SEED_DEMO = _bool("SEED_DEMO", True)

APP_URL = _str("APP_URL")
PUBLIC_URL = (APP_URL or "http://127.0.0.1:8000").rstrip("/")

# ─── Файлы результатов ────────────────────────────────────────────────────────
UPLOAD_DIR = _str(
    "UPLOAD_DIR",
    os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "uploads")),
)
MAX_UPLOAD_BYTES = 20 * 1024 * 1024

# ─── Почта (Mailpit) ──────────────────────────────────────────────────────────
SMTP_HOST = _str("SMTP_HOST", "localhost")
SMTP_PORT = _int("SMTP_PORT", 1025)
SMTP_FROM = _str("SMTP_FROM", "SmartChat <noreply@smartchat.local>")

# SECRET_KEY нужен для подписи JWT. В разработке допустим встроенный ключ,
# в проде — только значение из окружения: иначе токены переживут рестарт
# с чужим секретом.
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = "dev-only-insecure-secret-key-please-change"
    else:
        raise RuntimeError("SECRET_KEY must be set (see .env.example)")
elif len(SECRET_KEY) < 32 and not DEBUG:
    print(
        "[config] WARNING: SECRET_KEY shorter than 32 characters "
        "(HS256 requires a strong secret)",
        file=sys.stderr,
    )
