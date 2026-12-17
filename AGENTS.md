# AGENTS.md — SmartChat

Общие правила проекта. Детали по частям — в отдельных файлах:

- [`bot/AGENTS.md`](bot/AGENTS.md) — Telegram-бот: архитектура, схема `bot_*`,
  логика Этапов 1–3, промпты, конвенции, env и чек-лист бота.
- [`backend/AGENTS.md`](backend/AGENTS.md) — веб-часть (`backend/` + `frontend/`):
  API, web-схема БД, фронтенд, тесты и статус web.

## 1. Назначение проекта

SmartChat — набор из двух частей на общей PostgreSQL:

- **Telegram-бот** — ИИ-ассистент руководителя и трекер поручений: принимает
  текст, forward и голосовые, сам создаёт карточки поручений, ведёт исполнителя
  к результату и закрывает петлю «руководитель ↔ исполнитель».
- **Веб-кабинет** (`backend/` API + `frontend/`) — те же поручения с JWT-входом,
  ролью руководителя и сотрудника, обзором/«Моим фокусом», приёмкой, доработкой,
  уточнениями, переносами срока, файлами результатов, «Моими делами», профилем,
  командами и проектами.
- **Бот** дополнительно: утренняя сводка в 09:00 и демо-меню `/demo` для жюри
  (сводка, принудительный чек-ин, перезалив демо-сценария). Данные для Mini App
  готовятся на стороне бота и БД.

**Текущий скоуп:** ядро бота в личке и групповых чатах (Этапы 1–3) и веб-кабинет
команды (руководитель + сотрудник).
**Вне скоупа сейчас:** Telegram Mini App, дашборды, утренняя сводка в 09:00,
кнопки/шторки «Демо-симуляция», файловые загрузки в боте/мессенджере, права по
ролям в боте.

## 2. Текущее состояние репозитория

- `bot/` — **основной активный сервис** на `aiogram 3` + `SQLAlchemy` + PostgreSQL.
- `backend/`, `frontend/` — веб-часть: FastAPI API и статические страницы,
  сервис `backend` поднят в `docker-compose.yml`.
- `frontend_raw/` — исходный макет для сверки; не использовать в рантайме.
- `nginx/` — reverse proxy на `backend:8000` (TLS) и конфиги certbot. Сертификаты
  живут в `nginx/certbot/conf` — приватные ключи не коммитить.
- `docker-compose.yml` — активные сервисы: `db` (postgres:18), `ollama`,
  `ollama-init`, `bot`, `backend`, `nginx`, `certbot`, `mailpit` (SMTP на 1025,
  панель `http://127.0.0.1:8025/mailpit/` и через nginx `/mailpit/`). Отключён
  (закомментирован): `ddns`.
- `README.md` — пустой.
- `.env` — локальные секреты (не коммитить); шаблон — `.env.example`.

Бот и web используют одну БД PostgreSQL (по умолчанию `smartchat`). Бот пишет
только таблицы с префиксом `bot_` и enum-типы `bot_*` (общая таблица
`bot_telegram_link_codes` — код создаёт бот, web читает и ставит `used_at`);
web — таблицы без префикса (`users`, `teams`, `projects`, `tasks`,
`task_events`, `user_aliases`, `task_submissions`, `personal_notes`) и
enum-типы `user_role`, `task_status`, `task_priority`. Имена не пересекаются.
`postgres:18` нужен для `uuidv7()` в web-схеме.

## 3. Общая архитектура

```
Telegram Bot API → bot/ (aiogram 3) ──┐
                                       ├──▶ PostgreSQL (bot_* + users/tasks/...)
Browser → frontend/ ──▶ backend/ (FastAPI, JWT) ──┘
```

- Бот: `cd bot && python -m app.main`, тесты `cd bot && python -m pytest`.
- Web: `cd backend && uvicorn app.main:app --port 8000`, тесты
  `cd backend && ../venv/bin/python -m pytest -q` (нужна БД из
  `docker compose up -d db`).

## 4. Общие переменные окружения

Полный список — в `.env.example` и профильных AGENTS (`bot/AGENTS.md`,
`backend/AGENTS.md`).

| Переменная | Назначение |
|---|---|
| `DATABASE_URL` | полный URL PostgreSQL (перекрывает `DB_*`) |
| `DB_USER`, `DB_PASS`, `DB_HOST`, `DB_PORT`, `DB_NAME` | подключение к PostgreSQL (по умолчанию БД `smartchat`) |
| `TELEGRAM_BOT_TOKEN`, `BOT_TIMEZONE` | бот |
| `OLLAMA_URL`, `OLLAMA_MODEL` | LLM (Ollama) для бота |
| `WEBAPP_URL`, `MORNING_SUMMARY_HOUR` | Mini App в сводке и час утреннего дайджеста (бот) |
| `SECRET_KEY`, `ALGORITHM`, `ACCESS_TOKEN_EXPIRE_MINUTES`, `DEBUG`, `SEED_DEMO`, `APP_URL`, `UPLOAD_DIR` | веб-бэкенд (файлы результатов — `UPLOAD_DIR`, по умолчанию `backend/uploads`) |

## 5. Правила работы с БД (обязательные)

Единые требования для `bot/` и `backend/` (обе части живут в одной PostgreSQL).

1. **Только PostgreSQL 18+**, драйвер `psycopg` 3 (`postgresql+psycopg://`).
   SQLite не используется ни в проде, ни в тестах: нужны `uuidv7()`, `UUID`,
   `JSONB` и поведение PG.
2. **Первичные ключи — UUIDv7** во всех таблицах. Никаких `Integer`/`serial` PK:

   ```python
   import uuid
   from sqlalchemy import Column, text
   from sqlalchemy.dialects.postgresql import UUID

   def uuid_pk():
       return Column(
           UUID(as_uuid=True),
           primary_key=True,
           default=uuid.uuid7,
           server_default=text("uuidv7()"),
       )
   ```

   `id` — `uuid.UUID` в Python, строкой в JSON/API. `uuid.uuid7` требует
   Python 3.14+ (в том числе в Docker-образе). Внешние идентификаторы Telegram
   (`telegram_id`, `chat_id`, `message_id`) остаются `BigInteger`.
3. **Внешние ключи (FK)** — тот же тип, что у родительского PK
   (`Column(UUID(as_uuid=True), ForeignKey("...id"), ...)`). Для дочерних записей,
   удаляемых вместе с родителем, — `ondelete="CASCADE"`; необязательные связи —
   `nullable=True`. Уникальность — через `unique=True`/`UniqueConstraint`,
   индексы (`index=True`) — под реальные выборки/поиск по колонке.
4. **Время** — только timezone-aware UTC: `DateTime(timezone=True)` и
   `datetime.now(timezone.utc)`; `created_at` с `default=utcnow`, `updated_at`
   с `default=utcnow, onupdate=utcnow`. Наружу — ISO 8601 со смещением.
5. **Имена и типы**: `snake_case`; бот — таблицы `bot_*` и enum-типы `bot_*`,
   web — таблицы без префикса и enum-типы `user_role`, `task_status`,
   `task_priority`. Имена enum'ов задаются явно (`SAEnum(Enum, name="...")`).
   Короткие строки — `String(255)`, длинные/произвольные — `Text`,
   структурированные списки/объекты — `JSONB`.
6. **ORM/сессии**: синхронный SQLAlchemy 2.x, короткие сессии
   (`session_scope()` в боте, `get_db()` в backend), ошибки БД не глотать.
   Схема создаётся `Base.metadata.create_all()`; новые колонки существующих
   таблиц web добавляет идемпотентная `migrate_schema()` (`ALTER TABLE ...
   ADD COLUMN IF NOT EXISTS`) при старте backend. При изменении моделей без
   миграции существующую локальную БД нужно пересоздать.
7. **Тесты БД — на реальном PostgreSQL**: отдельная БД `<DB_NAME>_test`
   (создаётся подключением к служебной БД `postgres`, если её нет); перед каждым
   тестом `Base.metadata.drop_all()` + `create_all()`. Нужен запущенный
   `docker compose up -d db`; SQLite-фикстуры запрещены.

## 6. Общие конвенции

- Секреты — только в `.env` (не коммитить), конфиг читается профильным
  `config.py` своей части.
- Минимальный диф: не трогать чужую часть (`bot/` ↔ `backend/` + `frontend/`,
  `nginx/`), если задача этого не требует.
- Доменная логика — в `services.py`, хендлеры/роутеры тонкие; ошибки БД не глотать.
- Новую нетривиальную логику покрывать тестами в `bot/tests/` или
  `backend/tests/`.
