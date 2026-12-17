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
   ├── /api/bootstrap — user, projects, team, tasks, notes, updated_at
   ├── /api/tasks   — создание, статусы, результат, файлы, переносы срока
   ├── /api/personal — личные дела/напоминания текущего пользователя
   └── страницы и статика из frontend/ (/css, /js, /assets)
```

- `backend/app/main.py` — сборка FastAPI, раздача страниц по таблице маршрутов,
  `/` → `/home`, 404 HTML для страниц и JSON для `/api/*`, `/health`, CORS.
  `frontend/` ищется в `../../frontend` от `app/` (в Docker монтируется в `/frontend`).
- `backend/app/config.py` — единый конфиг backend; `SECRET_KEY` обязателен вне
  `DEBUG`; `UPLOAD_DIR` и `MAX_UPLOAD_BYTES` (20 МБ) для файлов результатов.
- `backend/app/models.py` — ORM web-схемы; все id — UUIDv7 (`default=uuid.uuid7`,
  `server_default=text("uuidv7()")`), PostgreSQL 18+.
- `backend/app/schemas.py` — Pydantic-схемы запросов/ответов.
- `backend/app/security.py` — bcrypt-хеши, JWT, зависимость `CurrentUser`.
- `backend/app/services.py` — доменные операции: создание задачи, матрица
  переходов `ALLOWED_TRANSITIONS`, `ui_status`, роль-скоупинг `build_bootstrap`,
  сдача результата и файлы, переносы срока, личные дела, профиль, почта/пароль,
  привязка Telegram, сериализаторы.
- `backend/app/mail.py` — отправка писем через SMTP (Mailpit) на stdlib `smtplib`.
- `backend/app/routers/{auth,data,tasks,personal}.py` — тонкие HTTP-роутеры.
- `backend/app/database.py` — `create_tables()` и идемпотентная `migrate_schema()`
  (`telegram_id`, `work_start/work_end`, `requested_deadline/request_reason`) для
  существующих БД.
- `backend/app/seed.py` — демо-данные макета (`seed_demo`): 5 демо-сотрудников
  с недоступным паролем, команда, 3 проекта, 6 поручений; срабатывает при
  `SEED_DEMO=true`, только если таблица `users` пуста.

Web использует ту же PostgreSQL, что и бот, но таблицы без префикса (`users`,
`teams`, `projects`, `tasks`, `task_events`, `user_aliases`, `task_submissions`,
`personal_notes`) и enum-типы `user_role`, `task_status`, `task_priority`.
Общая с ботом таблица — `bot_telegram_link_codes` (web только читает и ставит
`used_at`).

## 2. Web API

| Метод | Путь | Тело/ответ |
|---|---|---|
| POST | `/api/auth/register` | `{login?, email?, password, first_name, last_name, role?}` → 201 `{access_token, token_type, user}`; нужен логин или почта; 409 занято |
| POST | `/api/auth/login` | `{login? \| email?, password}` → `{access_token, token_type, user}`; логин ищется по `login` или `email`; 401 одинаковый текст |
| GET | `/api/auth/me` | `UserOut`: login, email, telegram, role, role_description, work_start/end, aliases |
| PATCH | `/api/auth/me` | `{first_name?, last_name?, role_description?, work_start?, work_end?, aliases?}` → `UserOut`; часы не равны, 422 |
| POST | `/api/auth/email/request` | auth; `{email}` → 202, письмо со ссылкой `/confirm-email?token=...` (24 часа); 409 почта занята |
| POST | `/api/auth/email/confirm` | auth; `{token}` → `UserOut`; ставит `email`, если токен того же аккаунта |
| POST | `/api/auth/password/request` | auth; `{current_password}` → 202, письмо со ссылкой `/reset-password?token=...` на `user.email` |
| POST | `/api/auth/password/forgot` | без auth; `{email}` → 202 всегда, письмо только существующей почте |
| POST | `/api/auth/password/confirm` | без auth; `{token, new_password}` → 200; меняет пароль; 400 истёк/использован |
| POST | `/api/auth/telegram/link` | auth; `{code}` (6 цифр) → `UserOut`; одноразовый код из `bot_telegram_link_codes`; 409 чужой Telegram |
| DELETE | `/api/auth/telegram` | auth → `UserOut`; отвязывает Telegram; 400 если не подключён |
| GET | `/api/bootstrap` | роль-зависимо: `{user, projects, team, tasks, notes, updated_at}` |
| POST | `/api/tasks` | только руководитель; `{name, description?, employee_id?, project_id, deadline?, expected_result?}` → 201 task |
| POST | `/api/tasks/{id}/status` | `{status?, comment?}` → task; 403 чужие/запрещённые действия, 409 недопустимый переход |
| POST | `/api/tasks/{id}/result` | multipart `comment?`, `link?`, `file?` → task на приёмке; 409 если уже на приёмке/закрыто, 413 файл > 20 МБ |
| GET | `/api/tasks/{id}/submissions/{submission_id}/file` | файл результата; доступ только руководителю или владельцу задачи |
| POST | `/api/tasks/{id}/deadline-request` | исполнитель; `{deadline, reason}` → task с `requested_deadline`/`request_reason`; 409 повтор/прошлый срок |
| POST | `/api/tasks/{id}/deadline-decision` | руководитель; `{approve, comment?}` → task; согласование меняет срок, отказ пишет историю |
| GET/POST | `/api/personal` | список / создание `{title, remind_at?, done?}` личных дел текущего пользователя |
| PATCH/DELETE | `/api/personal/{id}` | изменение/удаление только своего дела; чужие → 404 |

- Формат задачи для UI: `{id, title, description, project_id, project, owner_id,
  owner, author_id, author, created_at, deadline, status, status_raw,
  next_statuses, expected_result, reason, comment, submitted_result,
  submitted_file, requested_deadline, request_reason, submissions, events,
  updated_at}`. `submissions[]` — `{id, comment, link, file_name, created_at,
  author, download_url}`.
- `status` в ответе — UI-код: `work` (в работе), `late` (просрочено, выводится из
  дедлайна только для `in_progress`), `block`, `review`, `revision`, `done`.
  `status_raw` и `next_statuses` — raw enum (`in_progress`, `blocked`,
  `pending_acceptance`, `revision`, `done`).
- Матрица переходов: `in_progress → blocked | pending_acceptance`,
  `blocked → in_progress | pending_acceptance`,
  `pending_acceptance → done | revision`,
  `revision → pending_acceptance | in_progress | blocked`, `done → ∅`.
  `comment` без `status` — уточнение (статус не меняется, пишется в историю);
  при `revision` комментарий сохраняется в `revision_comment`, при `blocked` — в
  `status_description` и отдельной строке истории «Приостановлено · причина».
- Роли: руководитель видит все задачи/команду/проекты и создаёт поручения,
  принимает результат, возвращает на доработку и решает переносы; сотрудник
  видит только свои задачи (и связанные проекты), не создаёт поручения, меняет
  только свои задачи в допустимые статусы, сдаёт результаты и запрашивает
  перенос. Статусы `done`/`revision` сотруднику запрещены. Личные дела видны
  только владельцу.
- Терминология UI: действие/кнопка/сообщение — «Есть препятствие», статус/бейдж —
  «Приостановлено», фильтр/счётчик — «Приостановлены», история —
  «Приостановлено · <причина>».

## 3. Web-схема БД

| Таблица | Поля |
|---|---|
| `users` | id UUIDv7, login unique, email, tg_username, telegram_id BigInt unique nullable, first_name, last_name, password_hash, role `user_role` (`manager`/`employee`), team_id FK `teams.id`, role_description, work_start String(5) `09:00`, work_end String(5) `18:00`, created_at |
| `bot_telegram_link_codes` | id UUIDv7, code String(6) unique, telegram_id BigInt, expires_at, used_at nullable, created_at (таблицу пишет бот, web читает и ставит `used_at`; контракт — в `bot/AGENTS.md`) |
| `teams` | id, name unique |
| `projects` | id, name unique |
| `tasks` | id, name, description, author_id/employee_id FK `users.id`, project_id FK `projects.id`, deadline, status `task_status` (`in_progress`/`blocked`/`pending_acceptance`/`revision`/`done`), status_description, revision_comment, expected_result, submitted_result, submitted_file, requested_deadline, request_reason, priority `task_priority` (`low`/`medium`/`high`), created_at, updated_at |
| `task_submissions` | id, task_id FK `tasks.id` cascade, author_id FK `users.id`, comment, link, file_name, stored_name, created_at |
| `task_events` | id, task_id FK `tasks.id` cascade, author_id FK `users.id`, text, created_at |
| `user_aliases` | id, user_id FK `users.id` cascade, alias |
| `personal_notes` | id, user_id FK `users.id` cascade, title, remind_at nullable, done bool, created_at, updated_at |

## 4. Frontend (`frontend/`)

- Статические страницы без сборки: `html/*.html` (страницы кабинета),
  `html/auth/{login,register,reset,reset-password,confirm-email}.html`,
  `html/task/detail.html`, `html/team/detail.html`, `html/projects/detail.html`,
  `html/bot/*.html`, `html/404.html`; стили в `css/`, скрипты в `js/`,
  шрифты/иконки в `assets/`. В HTML остаётся только каркас `#app` + `#popup`,
  остальное рендерит JS после `/api/bootstrap`.
- `js/data.js` — API-клиент (`api`, JWT в `localStorage['smartchat.token']`),
  `bootstrap()` → `state` (роль-зависимый `nav`), форматирование дат в
  `Europe/Kaliningrad`, helpers `badge`, `button`, `heading`, `fileLink`,
  `dueLabel`, `downloadFile`, `roleDenied`.
- `js/theme.js` — тема `light`/`dark` до первой отрисовки, `localStorage['synq.theme']`.
- `js/components.js` — роль-зависимый шелл (`desktop`/`phone`), таблицы,
  `taskRows`, фильтры, справочники команды/проектов.
- `js/inbox.js` — уведомления из `state.tasks` (`block`/`review`/`late`/`revision`);
  прочитанное — `localStorage['synq.inbox.v1']`.
- `js/account.js` — кнопки в шапке (колокол + аватар), панель `#flyout`
  (уведомления, меню профиля), диалоги темы/расписания/почты/пароля/Telegram;
  расписание и тема хранятся в браузере (`synq.account.v1`, `synq.theme`),
  данные профиля — из API.
- `js/app.js` — точка входа: `bootstrap()`, рендер `shell(pageSection(), pageContent())`,
  вызов `bindPage()` после рендера (если страница его определила), делегирование
  кликов/форм, модалки статусов/действий (результат, препятствие, перенос,
  вопрос, решение по переносу), загрузка файлов через `FormData` и скачивание с
  токеном, охрана менеджерских маршрутов для сотрудника.
- `js/pages/*.js` — `pageSection()` и `pageContent()`, при необходимости `bindPage()`.
  Сотрудник: «Мой фокус» (`home.js`), «Все задачи и архив» с вкладками/поиском
  (`tasks.js`), «Мои дела» (`personal.js`, `/api/personal`), профиль
  (`profile.js`, `PATCH /api/auth/me` + Telegram). Руководитель: обзор,
  приёмка, команда, проекты, создание поручения, карточка со статусами и
  решением по переносу. Общие детали — `task/detail.js`.
- `css/manager.css` (подключается из `style.css`) — стили дизайна SynQ для
  входа, сводки, статусов, личных дел, профиля, уведомлений и тостов.
- Порядок скриптов в HTML: `theme.js` (обычный) → `data.js` → `components.js` →
  страница → `inbox.js` → `account.js` → `app.js` (defer). Auth-страницы
  используют `data.js` + `pages/{auth,reset,password-reset,confirm-email}.js`.
- Навигация: `/home`, `/tasks`, `/mine`, `/review`, `/team`, `/projects`,
  `/personal`, `/profile`, `/settings`, `/new`, `/login`, `/register`, `/reset`,
  `/reset-password`, `/confirm-email`, детали `/task/{uuid}`, `/team/{uuid}`,
  `/projects/{uuid}`, формы `/clarify?task={uuid}`, `/revision?task={uuid}`,
  документ `/document?task={uuid}`, бот-экраны `/bot/*`.
- Вёрстка адаптивная: >760px десктопный шелл, ≤760px телефонный шелл
  (`isPhone()`); классы `desktop`/`phone` из макета.
- `frontend_raw/`, `frontend_raw_edited/`, `frontend_raw_edited2/` — только
  исходные макеты; правки кабинета вносить в `frontend/`.

## 5. Конвенции web-кода

- Python 3.14/sync SQLAlchemy 2.x, PostgreSQL only (SQLite не поддерживается —
  `uuidv7()` и `UUID`-колонки PG), pydantic v2, тонкие роутеры, доменные операции
  в `services.py`, ошибки БД не глотать.
- Фронт — vanilla скрипты без зависимостей и сборщика, тексты на русском.
  Реальное состояние — из API; демо-ключи макетов (`timing.frontend.v1`,
  `synqEmployee`, `synq.account.v1` для профиля) не использовать.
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
| `UPLOAD_DIR` | каталог файлов результатов (по умолчанию `backend/uploads`, в Docker `/app/uploads`) |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_FROM` | SMTP для писем (локально/Mailpit: `localhost`, `1025`; в compose — `mailpit:1025`) |

`MAX_UPLOAD_BYTES` — константа `20 * 1024 * 1024` в `config.py`.

## 7. Запуск и тесты web

- Тесты backend: из `backend/` запустить `../venv/bin/python -m pytest -q`
  (или `python -m pytest` в активированном venv). Нужен запущенный PostgreSQL
  из `docker compose up -d db`; тесты создают отдельную БД
  `<DB_NAME>_test` на `DB_HOST/DB_PORT` и пересоздают таблицы на каждом тесте.
- `backend/tests/conftest.py` задаёт `SECRET_KEY`, `SEED_DEMO=false` и
  подменяет `DATABASE_URL`; фикстуры `client`, `db`, `register`, `auth_headers`,
  `seed_org`. Новые API/роли/файлы/переносы/личные дела/профиль покрыты в
  `test_web_features.py`.
- Локальный запуск: `cd backend && SECRET_KEY=... uvicorn app.main:app --port 8000`
  (БД по `DB_*`/`DATABASE_URL` из `.env`), открыть `http://127.0.0.1:8000/register`.
- Docker: `docker compose up -d --build db backend nginx`; образ backend —
  `python:3.14-slim` (нужен встроенный `uuid.uuid7`), `db` — `postgres:18`.
  Файлы результатов — volume `./backend/uploads:/app/uploads`. Наружу сайт
  отдаёт `nginx` (80/443, TLS) и проксирует на `backend:8000`; сертификаты —
  volume `nginx/certbot/{conf,www}`, продлевает сервис `certbot`, домен —
  `APP_DOMAIN`. API доступен напрямую на `127.0.0.1:8000`.

## 8. Статус реализации web

- [x] JWT-авторизация (регистрация по логину или почте с выбором роли, вход по
  логину/почте, `/me`, выход на клиенте), сброс/смена пароля, подтверждение
  почты, привязка/отвязка Telegram, уведомления на почту
- [x] `/api/bootstrap` и раздача многостраничного `frontend/`; роль-скоупинг
  (руководитель/сотрудник), охрана маршрутов на клиенте и API
- [x] Создание поручения, список/фильтры, карточка, обзор, «Мой фокус»,
  вкладки/поиск «Все задачи и архив»
- [x] Приёмка, возврат на доработку, уточнение, продолжение работы, сдача
  результата файлом/ссылкой/отчётом и скачивание файлов, запрос и решение по
  переносу срока
- [x] Команда, проекты, настройки, демо-экраны бота на клиенте
- [x] Личные дела `/personal` (`personal_notes`, `/api/personal`), профиль
  `/profile` (должность, алиасы, рабочие часы, почта, пароль, Telegram)
- [x] Тёмная тема, меню профиля/уведомлений, панель настроек, смена статуса из карточки
- [x] Демо-сид из макета и тесты backend (PostgreSQL)
