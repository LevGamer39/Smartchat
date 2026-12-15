"""Конфигурация бота из переменных окружения."""
from __future__ import annotations

import os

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


BOT_TOKEN = _str("TELEGRAM_BOT_TOKEN")
BOT_TIMEZONE = _str("BOT_TIMEZONE", "Europe/Moscow")

DATABASE_URL = _str("DATABASE_URL")
DB_USER = _str("DB_USER", "user")
DB_PASS = _str("DB_PASS", "")
DB_HOST = _str("DB_HOST", "localhost")
DB_PORT = _int("DB_PORT", 5432)
DB_NAME = _str("DB_NAME", "timingdb")

OLLAMA_URL = _str("OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = _str("OLLAMA_MODEL", "qwen2.5:7b")


def build_database_url() -> str:
    if DATABASE_URL:
        # backend-конвенция допускает postgresql://, а в bot/requirements только psycopg3.
        if DATABASE_URL.startswith("postgresql://"):
            return "postgresql+psycopg://" + DATABASE_URL[len("postgresql://"):]
        return DATABASE_URL
    return f"postgresql+psycopg://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
