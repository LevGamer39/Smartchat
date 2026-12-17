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


def _float(name: str, default: float) -> float:
    raw = _str(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError:
        raise RuntimeError(f"{name} must be a number, got {raw!r}") from None


BOT_TOKEN = _str("TELEGRAM_BOT_TOKEN")
BOT_TIMEZONE = _str("BOT_TIMEZONE", "Europe/Moscow")

# Контекстная склейка: сколько живёт буфер и сколько ждём тишину перед разбором.
CONTEXT_TTL_SECONDS = _int("CONTEXT_TTL_SECONDS", 180)
CONTEXT_DEBOUNCE_SECONDS = _float("CONTEXT_DEBOUNCE_SECONDS", 10.0)
CLASSIFIER_MIN_CONFIDENCE = _float("CLASSIFIER_MIN_CONFIDENCE", 0.5)

# STT (faster-whisper), модель скачивается при первом голосовом.
STT_MODEL = _str("STT_MODEL", "small")
STT_DEVICE = _str("STT_DEVICE", "cpu")
STT_COMPUTE_TYPE = _str("STT_COMPUTE_TYPE", "int8")
STT_LANGUAGE = _str("STT_LANGUAGE", "ru")

DATABASE_URL = _str("DATABASE_URL")
DB_USER = _str("DB_USER", "user")
DB_PASS = _str("DB_PASS", "")
DB_HOST = _str("DB_HOST", "localhost")
DB_PORT = _int("DB_PORT", 5432)
DB_NAME = _str("DB_NAME", "smartchat")

OLLAMA_URL = _str("OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = _str("OLLAMA_MODEL", "qwen3:1.7b-q8_0")

# Этап 3: чек-ин исполнителю за N часов до дедлайна и период сканирования.
CHECKIN_HOURS = _int("CHECKIN_HOURS", 24)
SCHEDULER_INTERVAL_SECONDS = _int("SCHEDULER_INTERVAL_SECONDS", 300)

# Этап 4: Mini App для кнопки «Фокус-панель» (пусто — кнопки нет).
WEBAPP_URL = _str("WEBAPP_URL")
# Ссылка на веб-кабинет для кнопки «Открыть на сайте» и команды /web.
WEB_URL = _str("WEB_URL") or _str("APP_URL")
MORNING_SUMMARY_HOUR = _int("MORNING_SUMMARY_HOUR", 9)


def build_database_url() -> str:
    if DATABASE_URL:
        # Допускаем postgresql:// — в bot/requirements установлен psycopg3.
        if DATABASE_URL.startswith("postgresql://"):
            return "postgresql+psycopg://" + DATABASE_URL[len("postgresql://"):]
        return DATABASE_URL
    return f"postgresql+psycopg://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
