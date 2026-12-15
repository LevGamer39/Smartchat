"""Единственный источник конфигурации, читаемой из переменных окружения.

Раньше каждый модуль сам вызывал ``load_dotenv()`` и заново читал
``os.environ``. Из-за этого ``ACCESS_TOKEN_EXPIRE_MINUTES`` доезжал до
``timedelta()`` строкой, и любой запрос ``/api/users/login`` падал с
TypeError. Теперь значения парсятся и валидируются ровно один раз — здесь.
"""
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
DB_NAME = _str("DB_NAME", "timingdb")


def build_database_url() -> str:
    if DATABASE_URL:
        return DATABASE_URL
    return (
        f"postgresql://{DB_USER}:{DB_PASS}"
        f"@{DB_HOST}:{DB_PORT}/{DB_NAME}"
    )

# ─── Админ при первом запуске ──────────────────────────────────────────────────
ADMIN_EMAIL = _str("ADMIN_EMAIL", "admin@timing.local")
ADMIN_PASSWORD = _str("ADMIN_PASSWORD")
ADMIN_FIRST_NAME = _str("ADMIN_FIRST_NAME", "Admin")
ADMIN_LAST_NAME = _str("ADMIN_LAST_NAME", "Timing")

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


# ─── Почта ────────────────────────────────────────────────────────────────────
APP_URL = _str("APP_URL", "http://localhost:8000")
SMTP_HOST = _str("SMTP_HOST", "smtp.yandex.ru")
SMTP_PORT = _int("SMTP_PORT", 587)
SMTP_USER = _str("SMTP_USER", "")
SMTP_PASSWORD = _str("SMTP_PASSWORD", "")
# Пустое значение намеренно остаётся пустым: _str() подставил бы дефолт,
# а любой отправитель, отличный от авторизованного ящика, отвергается
# почтовым провайдером.
EMAIL_FROM = _str("EMAIL_FROM")

# Режим TLS определяется портом и переопределяется через SMTP_STARTTLS:
#   465 -> неявный TLS, smtplib.SMTP_SSL
#   587 -> STARTTLS
#   любой другой порт -> обычный SMTP без TLS
# Переопределение нужно для локальных перехватчиков: они не объявляют
# STARTTLS, и вызов starttls() на них падает.
SMTP_USE_SSL = SMTP_PORT == 465
SMTP_USE_STARTTLS = _bool("SMTP_STARTTLS", starttls_for_port(SMTP_PORT))
SMTP_TIMEOUT = _int("SMTP_TIMEOUT", 15)

# ─── ИИ ───────────────────────────────────────────────────────────────────────
OLLAMA_URL = _str("OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = _str("OLLAMA_MODEL", "qwen2.5:7b")

# Часовой пояс по умолчанию. Браузер присылает свой, и он важнее: в БД время
# хранится в UTC, а «завтра 18:00» значит 18:00 там, где сидит ученик.
TIMEZONE = _str("TIMEZONE", "Europe/Moscow")

# Параметры вызова модели вынесены в окружение: при переезде на более мощное
# железо меняется только .env, а не код. Ollama без num_ctx обрезает промпт
# до 2-4k токенов, поэтому значение задаётся явно.
AI_NUM_CTX = _int("AI_NUM_CTX", 8192)
AI_TIMEOUT = _int("AI_TIMEOUT", 90)
AI_TEMPERATURE = _float("AI_TEMPERATURE", 0.3)
AI_NUM_PREDICT = _int("AI_NUM_PREDICT", 700)
# -1 — модель никогда не выгружается из памяти Ollama: ответы без ожидания загрузки.
AI_KEEP_ALIVE = _str("AI_KEEP_ALIVE", "-1")

# Сколько данных попадает в базовый контекст. Всё, что за пределами, модель
# может добрать инструментами (все оценки по предмету, все задачи).
AI_CONTEXT_GRADES = _int("AI_CONTEXT_GRADES", 3)
AI_CONTEXT_TASKS = _int("AI_CONTEXT_TASKS", 30)
AI_CONTEXT_DAYS = _int("AI_CONTEXT_DAYS", 7)

# Бюджет истории в символах и параметры её сжатия. Сжатие — один запрос
# к модели и только когда история в бюджет не влезает.
AI_HISTORY_CHARS = _int("AI_HISTORY_CHARS", 8000)
AI_COMPACT_KEEP = _int("AI_COMPACT_KEEP", 20)
AI_SUMMARY_CHARS = _int("AI_SUMMARY_CHARS", 2000)
AI_CHAT_TITLE_CHARS = _int("AI_CHAT_TITLE_CHARS", 60)

# Дополнительные инструкции в system prompt: правятся без релиза кода.
AI_PROMPT_EXTRA = _str("AI_PROMPT_EXTRA", "")

# Модель на Pi 5 отвечает ~50 секунд, поэтому параллельные запросы только
# растягивают каждый ответ. Очередь: AI_MAX_CONCURRENCY одновременно,
# AI_QUEUE_MAX ждущих, дольше AI_QUEUE_TIMEOUT секунд не ждём.
# AI_ENABLED=false — ИИ выключен целиком (фронт покажет запасной ответ).
AI_ENABLED = _bool("AI_ENABLED", True)
AI_MAX_CONCURRENCY = _int("AI_MAX_CONCURRENCY", 1)
AI_QUEUE_MAX = _int("AI_QUEUE_MAX", 6)
AI_QUEUE_TIMEOUT = _int("AI_QUEUE_TIMEOUT", 90)

# ─── OAuth Яндекса ────────────────────────────────────────────────────────────
YANDEX_CLIENT_ID = _str("YANDEX_CLIENT_ID", "")
YANDEX_CLIENT_SECRET = _str("YANDEX_CLIENT_SECRET", "")
YANDEX_LOGIN_CALLBACK = _str(
    "YANDEX_LOGIN_CALLBACK", f"{APP_URL}/api/auth/yandex/callback"
)
YANDEX_LINK_CALLBACK = _str(
    "YANDEX_LINK_CALLBACK", f"{APP_URL}/api/auth/yandex/confirm-link"
)

# ─── Прочее ───────────────────────────────────────────────────────────────────
DEBUG = _bool("DEBUG", False)

# ─── MAX Bot ──────────────────────────────────────────────────────────────────
# Токен нужен только для проверки подписи запросов от бота к /auth/max-link.
# Это тот же MAX_BOT_TOKEN, который использует сервис bot/.
MAX_BOT_TOKEN = _str("MAX_BOT_TOKEN", "")
# Общая с ботом соль хеширования MAX user_id (бот считает хеш, бэкенд
# пересчитывает его же из initData мини-приложения). Пусто — соль
# выводится из MAX_BOT_TOKEN, как у бота (bot/core/security.py).
BOT_USER_ID_SALT = _str("BOT_USER_ID_SALT", "")

# Фоновые джобы: очередь писем и проверка просрочек. Выключаются в тестах и
# при разовых командах управления. С несколькими воркерами uvicorn каждый
# поднял бы свои джобы, поэтому держи включённым только на одном процессе —
# именно так запускается docker-compose.
ENABLE_SCHEDULER = _bool("ENABLE_SCHEDULER", True)

# ─── Недельная сводка ─────────────────────────────────────────────────────────
# Те же имена читает бот (bot/config.py): одна настройка на оба канала.
WEEKLY_SUMMARY_WEEKDAY = _int("WEEKLY_SUMMARY_WEEKDAY", 6)  # 0=пн .. 6=вс
WEEKLY_SUMMARY_HOUR = _int("WEEKLY_SUMMARY_HOUR", 18)

_REQUIRED = [
    ("SECRET_KEY", SECRET_KEY),
    ("ADMIN_PASSWORD", ADMIN_PASSWORD),
]
_missing = [name for name, value in _REQUIRED if not value]
if _missing and not DEBUG:
    print(
        "[config] WARNING: missing required env vars: "
        + ", ".join(_missing)
        + " (set them, or DEBUG=true to silence)",
        file=sys.stderr,
    )

# SECRET_KEY должен быть достаточно длинным для безопасного HS256.
if SECRET_KEY and len(SECRET_KEY) < 32 and not DEBUG:
    print(
        "[config] WARNING: SECRET_KEY shorter than 32 characters "
        "(HS256 requires a strong secret)",
        file=sys.stderr,
    )
