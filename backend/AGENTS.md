# AGENTS.md — Веб-часть SmartChat (backend + frontend)

Общие правила проекта, состояние репозитория и запуск — в корневом `AGENTS.md`.
Здесь только web-кабинет: API в `backend/` и страницы в `frontend/`.

## 1. Архитектура

```
Browser (frontend/*.html, ES modules без сборки)
   │ fetch /api/*, JWT в Authorization: Bearer
   ▼
FastAPI (backend/app/main.py)
   ├── /api/auth/*  — register, login, me (GET/PATCH), почта/пароль/Telegram
   ├── /api/bootstrap — user, projects, team, tasks, updated_at
   ├── /api/tasks   — создание поручения
   ├── /api/tasks/{id}/status — смена статуса/комментарий
   └── страницы и статика из frontend/ (/css, /js, /assets)
```

- `backend/app/main.py` — сборка FastAPI, раздача страниц по таблице маршрутов
  (как в `frontend_raw/vercel.json`), `/` → `/home`, 404 HTML для страниц и JSON
  для `/api/*`, `/health`, CORS. `frontend/` ищется в `../../frontend` от `app/`
  (в Docker монтируется в `/frontend`).
- `backend/app/config.py` — единый конфиг backend; `SECRET_KEY` обязателен вне
  `DEBUG`.
- `backend/app/models.py` — ORM web-схемы; все id — UUIDv7 (`default=uuid.uuid7`,
  `server_default=text("uuidv7()")`), PostgreSQL 18+.
- `backend/app/schemas.py` — Pydantic-схемы запросов/ответов.
- `backend/app/security.py` — bcrypt-хеши (passlib), JWT (`python-jose`),
  зависимость `CurrentUser`.
- `backend/app/services.py` — доменные операции: создание задачи, матрица
  переходов `ALLOWED_TRANSITIONS`, `ui_status`, сериализаторы, `build_bootstrap`,
  смена почты/пароля и привязка Telegram по коду.
- `backend/app/mail.py` — отправка писем через SMTP (Mailpit) на stdlib `smtplib`.
- `backend/app/routers/{auth,data,tasks}.py` — тонкие HTTP-роутеры; все auth- и
  аккаунт-эндпоинты живут в `auth.py`.
- `backend/app/database.py` — `create_tables()` и идемпотентная `migrate_schema()`
  (`ALTER TABLE users ADD COLUMN IF NOT EXISTS telegram_id` + unique index) для
  существующих БД.
- `backend/app/seed.py` — демо-данные макета (`seed_demo`): 5 демо-сотрудников
  с недоступным паролем, команда, 3 проекта, 6 поручений; срабатывает при
  `SEED_DEMO=true`, только если таблица `users` пуста. Руководитель регистрируется
  сам через `/register`.

Web использует ту же PostgreSQL, что и бот, но таблицы без префикса (`users`,
`teams`, `projects`, `tasks`, `task_events`, `user_aliases`) и enum-типы
`user_role`, `task_status`, `task_priority`.

## 2. Web API

| Метод | Путь | Тело/ответ |
|---|---|---|
| POST | `/api/auth/register` | `{login, password, first_name, last_name, role}` → 201 `{access_token, token_type, user}`; 409 занятый логин |
| POST | `/api/auth/login` | `{login, password}` → `{access_token, token_type, user}`; 401 одинаковый текст |
| GET | `/api/auth/me` | `UserOut` |
| PATCH | `/api/auth/me` | `{first_name, last_name?}` → `UserOut` (профиль из меню) |
| POST | `/api/auth/email/request` | auth; `{email}` → 202, письмо со ссылкой `/confirm-email?token=...` на указанный адрес (24 часа); 409 почта занята |
| POST | `/api/auth/email/confirm` | auth; `{token}` → `UserOut`; ставит `email`, если токен того же аккаунта; 403 чужой аккаунт, 400 истёк |
| POST | `/api/auth/password/request` | auth; `{current_password}` → 202, письмо со ссылкой `/reset-password?token=...` на `user.email` (24 часа); 400 неверный пароль/нет почты |
| POST | `/api/auth/password/confirm` | без auth; `{token, new_password}` → 200; меняет пароль; 400 истёк/использован |
| POST | `/api/auth/telegram/link` | auth; `{code}` (6 цифр) → `UserOut`; одноразовый код из `bot_telegram_link_codes`, срок 1 час; 409 Telegram уже привязан к другому |
| GET | `/api/bootstrap` | `{user, projects, team, tasks, updated_at}` (все данные для любой страницы) |
| POST | `/api/tasks` | `{name, description?, employee_id?, project_id, deadline?, expected_result?}` → 201 task; 404 неизвестный проект/сотрудник |
| POST | `/api/tasks/{id}/status` | `{status?, comment?}` → task; 409 недопустимый переход/пустой запрос |

- Формат задачи для UI: `{id, title, description, project_id, project, owner_id,
  owner, deadline, status, expected_result, reason, comment, submitted_result,
  submitted_file, events: [{text, created_at, author}], updated_at}`.
- `status` в ответе — UI-код: `work` (в работе), `late` (просрочено, выводится из
  дедлайна только для `in_progress`), `block`, `review`, `revision`, `done`.
- Матрица переходов: `in_progress → blocked | pending_acceptance`,
  `blocked → in_progress | pending_acceptance`,
  `pending_acceptance → done | revision`, `revision → pending_acceptance | in_progress`,
  `done → ∅`. `comment` без `status` — уточнение (статус не меняется, пишется в
  историю); при `revision` комментарий сохраняется в `revision_comment`.
- Права по ролям не проверяются; любой авторизованный пользователь видит все
  поручения и может их создавать/менять статус.

## 3. Web-схема БД

| Таблица | Поля |
|---|---|
| `users` | id UUIDv7, login unique, email, tg_username, telegram_id BigInt unique nullable, first_name, last_name, password_hash, role `user_role` (`manager`/`employee`), team_id FK `teams.id`, role_description, created_at |
| `bot_telegram_link_codes` | id UUIDv7, code String(6) unique, telegram_id BigInt, expires_at, used_at nullable, created_at (таблицу пишет бот, web читает и ставит `used_at`; контракт — в `bot/AGENTS.md`) |
| `teams` | id, name unique |
| `projects` | id, name unique |
| `tasks` | id, name, description, author_id/employee_id FK `users.id`, project_id FK `projects.id`, deadline, status `task_status` (`in_progress`/`blocked`/`pending_acceptance`/`revision`/`done`), status_description, revision_comment, expected_result, submitted_result, submitted_file, priority `task_priority` (`low`/`medium`/`high`), created_at, updated_at |
| `task_events` | id, task_id FK `tasks.id` cascade, author_id FK `users.id`, text, created_at |
| `user_aliases` | id, user_id FK `users.id` cascade, alias |

## 4. Frontend (`frontend/`)

- Статические страницы без сборки: `html/*.html` (страницы кабинета),
  `html/auth/{login,register}.html`, `html/task/detail.html`,
  `html/team/detail.html`, `html/projects/detail.html`, `html/bot/*.html`,
  `html/404.html`; стили в `css/`, скрипты в `js/`, шрифты/иконки в `assets/`.
- `js/data.js` — API-клиент (`api`, JWT в `localStorage['smartchat.token']`),
  `bootstrap()` → `state`, форматирование дат в `Europe/Kaliningrad`,
  helpers `badge`, `button`, `heading`, `fileLink`, `dueLabel`.
- `js/theme.js` — тема `light`/`dark` до первой отрисовки, `localStorage['synq.theme']`.
- `js/inbox.js` — уведомления из `state.tasks` (`block`/`review`/`late`);
  прочитанное — `localStorage['synq.inbox.v1']`.
- `js/account.js` — кнопки в шапке (колокол + аватар), выпадающая панель
  `#flyout` (уведомления, меню профиля), диалоги профиля/расписания/темы;
  расписание и тема хранятся в браузере (`synq.account.v1`, `synq.theme`),
  имя профиля сохраняется через `PATCH /api/auth/me`.
- `js/app.js` — точка входа: `bootstrap()`, рендер `shell(pageSection(), pageContent())`,
  делегирование кликов/форм (включая `#task-status` на карточке поручения),
  обработка ошибок в `<dialog id="popup">`.
- `css/account.css` — тёмная тема (`:root[data-theme=dark]`), панель `#flyout`,
  диалоги и контролы статуса; порядок скриптов в HTML:
  `theme.js` (обычный) → `data.js` → `components.js` → страница → `inbox.js` →
  `account.js` → `app.js` (defer).
- Страницы — `js/pages/*.js`, каждая экспортирует в глобал `pageSection()` и
  `pageContent()`; общие таблицы/списки — в `js/components.js`.
- Навигация: `/home`, `/tasks`, `/mine`, `/review`, `/team`, `/projects`,
  `/settings`, `/new`, `/login`, `/register`, детали `/task/{uuid}`,
  `/team/{uuid}`, `/projects/{uuid}`, формы `/clarify?task={uuid}`,
  `/revision?task={uuid}`, документ `/document?task={uuid}`. Бот-демо экраны
  `/bot/*` и сообщения — в `sessionStorage`.
- Вёрстка адаптивная: >760px десктоп-сайдбар, ≤760px телефонный шелл
  (`isPhone()`); стили не ломать, классы `desktop`/`phone` из макета.
- Сборка фронта и загрузка файлов не реализованы — формы работают через API.
- Карточка поручения `/task/{uuid}` показывает выпадающий выбор следующего
  статуса (`#task-status`) по матрице `ALLOWED_TRANSITIONS`; значения в
  `<select>` — raw enum (`in_progress`, `blocked`, `pending_acceptance`,
  `revision`, `done`), UI-коды маппятся в `detail.js`.
- `frontend_raw/` и `frontend_raw_edited/` — только исходные макеты; правки
  кабинета вносить в `frontend/`.

## 5. Конвенции web-кода

- Python 3.14/sync SQLAlchemy 2.x, PostgreSQL only (SQLite не поддерживается —
  `uuidv7()` и `UUID`-колонки PG), pydantic v2, тонкие роутеры, доменные операции
  в `services.py`, ошибки БД не глотать.
- Фронт — vanilla ES-модули/скрипты без зависимостей и сборщика, тексты на русском.
- Минимальный диф: не трогать `bot/` и `nginx/`, пока задача этого не требует.

## 6. Переменные окружения web

Общие переменные БД (`DATABASE_URL` или `DB_USER`, `DB_PASS`, `DB_HOST`,
`DB_PORT`, `DB_NAME`) — в корневом `AGENTS.md` и `.env.example`.

| Переменная | Назначение |
|---|---|
| `SECRET_KEY` | подпись JWT (обязателен вне `DEBUG`; ≥32 символов) |
| `ALGORITHM` | алгоритм JWT (по умолчанию `HS256`) |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | срок жизни токена (по умолчанию 10080) |
| `DEBUG` | `true` разрешает встроенный dev-секрет и короткий `SECRET_KEY` |
| `SEED_DEMO` | создавать демо-данные макета на пустой БД (по умолчанию `true`) |
| `APP_URL` | публичный URL для CORS и ссылок в письмах (по умолчанию `http://127.0.0.1:8000`) |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_FROM` | SMTP для писем (локально/Mailpit: `localhost`, `1025`; в compose — `mailpit:1025`) |

## 7. Запуск и тесты web

- Тесты backend: из `backend/` запустить `../venv/bin/python -m pytest -q`
  (или `python -m pytest` в активированном venv). Нужен запущенный PostgreSQL
  из `docker compose up -d db`; тесты создают отдельную БД
  `<DB_NAME>_test` на `DB_HOST/DB_PORT` и пересоздают таблицы на каждом тесте.
- `backend/tests/conftest.py` задаёт `SECRET_KEY`, `SEED_DEMO=false` и
  подменяет `DATABASE_URL`; фикстуры `client`, `db`, `register`, `auth_headers`,
  `seed_org`.
- Локальный запуск: `cd backend && SECRET_KEY=... uvicorn app.main:app --port 8000`
  (БД по `DB_*`/`DATABASE_URL` из `.env`), открыть `http://127.0.0.1:8000/register`.
- Docker: `docker compose up -d --build db backend nginx`; образ backend —
  `python:3.14-slim` (нужен встроенный `uuid.uuid7`), `db` — `postgres:18`.
  Наружу сайт отдаёт `nginx` (80/443, TLS) и проксирует на `backend:8000`;
  сертификаты — volume `nginx/certbot/{conf,www}`, продлевает сервис `certbot`,
  домен — `APP_DOMAIN` (по умолчанию `localhost` с самоподписанным сертификатом).
  API остаётся доступен напрямую на `127.0.0.1:8000`.

## 8. Статус реализации web

- [x] JWT-авторизация (регистрация с выбором роли, вход, `/me`, выход на клиенте)
- [x] `/api/bootstrap` и раздача многостраничного `frontend/`
- [x] Создание поручения, список/фильтры, карточка, обзор, мои задачи
- [x] Приёмка, возврат на доработку, уточнение, продолжение работы
- [x] Команда, проекты, настройки, демо-экраны бота на клиенте
- [x] Демо-сид из макета и тесты backend
- [x] Тёмная тема, меню профиля/уведомлений, панель настроек, смена статуса из карточки
- [x] Смена/добавление почты по ссылке из письма, смена пароля по ссылке, привязка Telegram по 6-значному коду (web-часть; кнопка «Получить код» в боте — в `bot/AGENTS.md`); уведомления на почту после смены почты (на старый адрес), пароля и привязки Telegram
- [ ] Загрузка файлов в web, права по ролям
