"""Единственный источник конфигурации, читаемой из переменных окружения."""
from __future__ import annotations

import os
import sys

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
        raise RuntimeError(
            f"{name} must be an integer, got {raw!r}"
        ) from None


def _float(name: str, default: float) -> float:
    raw = _str(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError:
        raise RuntimeError(
            f"{name} must be a number, got {raw!r}"
        ) from None


def _bool(name: str, default: bool = False) -> bool:
    raw = _str(name)
    if raw is None:
        return default
    return raw.lower() in {"1", "true", "yes", "on"}


# ─── База данных ──────────────────────────────────────────────────────────────
# Полный URL важнее отдельных частей: DATABASE_URL перекрывает их все разом,
# поэтому сменить БД можно одной переменной, не трогая остальной код.
DATABASE_URL = _str("DATABASE_URL")

DB_USER = _str("DB_USER", "user")
DB_PASS = _str("DB_PASS", "")
DB_HOST = _str("DB_HOST", "localhost")
DB_PORT = _int("DB_PORT", 5432)
DB_NAME = _str("DB_NAME", "smartchat")


def build_database_url() -> str:
    if DATABASE_URL:
        return DATABASE_URL
    return (
        f"postgresql://{DB_USER}:{DB_PASS}"
        f"@{DB_HOST}:{DB_PORT}/{DB_NAME}"
    )


# ─── Авторизация ──────────────────────────────────────────────────────────────
SECRET_KEY = _str("SECRET_KEY")
ALGORITHM = _str("ALGORITHM", "HS256")
ACCESS_TOKEN_EXPIRE_MINUTES = _int("ACCESS_TOKEN_EXPIRE_MINUTES", 10080)

def starttls_for_port(port: int) -> bool:
    """Нужен ли STARTTLS на этом порту по умолчанию.

    465 — неявный TLS (SMTP_SSL, STARTTLS не участвует). 587 — порт
    отправки, там ожидается STARTTLS. Все остальные порты считаются
    обычным SMTP без шифрования.
    """
    return port == 587

# ─── Прочее ───────────────────────────────────────────────────────────────────
DEBUG = _bool("DEBUG", False)

# SECRET_KEY должен быть достаточно длинным для безопасного HS256.
if SECRET_KEY and len(SECRET_KEY) < 32 and not DEBUG:
    print(
        "[config] WARNING: SECRET_KEY shorter than 32 characters "
        "(HS256 requires a strong secret)",
        file=sys.stderr,
    )
