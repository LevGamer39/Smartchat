# SynQ

ИИ-ассистент руководителя и трекер поручений: Telegram-бот (`bot/`) принимает
текст, пересланные сообщения и голосовые, сам создаёт карточки поручений и ведёт
исполнителя к результату; веб-кабинет (`backend/` + `frontend/`) даёт те же
поручения с JWT-входом, ролями руководителя и сотрудника, приёмкой, доработкой,
переносами срока, файлами результатов, «Моими делами» и профилем. Обе части
работают с одной PostgreSQL 18+.

## 1. Локальный запуск

### Вариант A — всё в Docker Compose (рекомендуется)

Нужны Docker и Docker Compose.

```bash
# 1. Подготовить .env (описание переменных — в разделе 2)
cp .env.example .env
$EDITOR .env

# 2. Собрать и поднять сервисы: db, ollama, ollama-init, bot, backend,
#    mailpit, nginx, certbot
docker compose up -d --build

# 3. Смотреть логи
docker compose logs -f bot backend
```

Сервисы и адреса по умолчанию:

- веб-кабинет через nginx: `https://localhost` (самоподписанный сертификат)
  или напрямую `http://127.0.0.1:8000`;
- Mailpit (письма подтверждения почты и сброса пароля):
  `http://127.0.0.1:8025/mailpit/` (через nginx — `/mailpit/`, basic-auth с
  паролем `MAILPIT_PANEL_PASSWORD`);
- PostgreSQL: `127.0.0.1:5432`, данные — в `./pg_data`;
- Ollama: внутри сети compose (`http://ollama:11434`), модель загружает
  одноразовый сервис `ollama-init` при `OLLAMA_AUTO_PULL=true`.

Остановить: `docker compose down` (данные в `./pg_data` сохраняются).

### Вариант B — запуск без Docker для разработки

Нужны Python 3.14+, PostgreSQL 18+ (`uuidv7()`), Ollama с моделью из
`OLLAMA_MODEL`.

```bash
# PostgreSQL (можно поднять только его из compose)
docker compose up -d db

# Ollama и модель
ollama serve
ollama pull qwen3:1.7b-q8_0

# Виртуальное окружение
python3.14 -m venv venv
venv/bin/pip install -r backend/requirements.txt -r bot/requirements.txt

# Бэкенд (раздаёт frontend/ и /api/*)
cd backend
../venv/bin/uvicorn app.main:app --port 8000

# Бот (в отдельном терминале)
cd bot
../venv/bin/python -m app.main
```

В `.env` для локального запуска должно быть `DB_HOST=localhost`,
`OLLAMA_URL=http://localhost:11434`, а у PostgreSQL — те же `DB_USER`/`DB_PASS`/
`DB_NAME`, что и в `.env`.

### Вариант C — только PostgreSQL

Если запускать нужно лишь тесты или миграции:

```bash
docker compose up -d db
```

### Telegram-бот: что настроить в BotFather

1. Создать бота и положить токен в `TELEGRAM_BOT_TOKEN`.
2. Выключить Group Privacy (`/setprivacy` → выбрать бота → `Disable`), иначе бот
   не видит обычные сообщения группы. Для супергрупп бот должен быть
   администратором (нужно для эфемерных ответов).
3. Команды меню бот выставляет сам при `/start` по роли пользователя.

### Проверка

```bash
# Тесты backend (нужен запущенный db)
cd backend && ../venv/bin/python -m pytest -q

# Тесты бота (нужен запущенный db)
cd bot && ../venv/bin/python -m pytest

# В браузере
# веб-кабинет: http://127.0.0.1:8000 (или https://localhost)
# здоровье API: http://127.0.0.1:8000/health
# в Telegram: /start в личке бота
```

Тесты используют отдельную БД `<DB_NAME>_test` на том же PostgreSQL и создают её
автоматически; перед каждым тестом таблицы пересоздаются.

### Домен и HTTPS (nginx + certbot)

- Без `APP_DOMAIN` nginx поднимается на `localhost` с самоподписанным
  сертификатом.
- Для реального домена задать `APP_DOMAIN=example.com` (DNSSEC/A-запись должна
  указывать на сервер) и выпустить сертификат Let's Encrypt:

```bash
docker compose run --rm --entrypoint certbot certbot \
  certonly --webroot -w /var/www/certbot \
  -d example.com -d www.example.com --email admin@example.com \
  --agree-tos --no-eff-email
docker compose exec nginx nginx -s reload
```

Сервис `certbot` обновляет сертификат автоматически.

## 2. Как заполнить `.env`

Скопируйте `.env.example` в `.env`. Файл `.env` — локальные секреты, в git его
коммитить нельзя.

### Обязательные для запуска

| Переменная | Значение |
|---|---|
| `TELEGRAM_BOT_TOKEN` | токен бота от BotFather (обязателен для бота) |
| `DB_USER`, `DB_PASS`, `DB_NAME` | пользователь, пароль и имя БД PostgreSQL; для `db` из compose используются при создании БД (например `user`, `change-me`, `synq`). Пароль обязателен. |
| `SECRET_KEY` | подпись JWT веб-кабинета, случайная строка от 32 символов. Вне `DEBUG=true` без неё backend не стартует. |
| `SMTP_FROM` | адрес отправителя писем, например `SynQ <noreply@synq.local>` |

### Подключение к БД и прочее

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `DB_HOST`, `DB_PORT` | `localhost`, `5432` | адрес PostgreSQL; в compose для `bot`/`backend` переопределяется на `synq_db` |
| `DATABASE_URL` | — | полный URL (`postgresql://...` или `postgresql+psycopg://...`); если задан, перекрывает `DB_*` |
| `BOT_TIMEZONE` | `Europe/Moscow` | часовой пояс дедлайнов и утренней сводки бота |
| `OLLAMA_URL`, `OLLAMA_MODEL` | `http://localhost:11434`, `qwen3:1.7b-q8_0` | LLM; в compose `OLLAMA_URL` = `http://ollama:11434` |
| `OLLAMA_AUTO_PULL` | `true` | `ollama-init` скачивает модель при старте compose |
| `ALGORITHM`, `ACCESS_TOKEN_EXPIRE_MINUTES` | `HS256`, `10080` | параметры JWT |
| `DEBUG` | `false` | разрешает dev-секрет вместо `SECRET_KEY`; только для разработки |
| `SEED_DEMO` | `true` | засеять демо-данные макета, если таблица `users` пуста |
| `APP_URL` | `http://127.0.0.1:8000` | публичный URL для CORS и ссылок в письмах |
| `APP_DOMAIN` | `localhost` | домен для nginx/certbot |
| `UPLOAD_DIR` | `backend/uploads` | каталог файлов результатов |
| `SMTP_HOST`, `SMTP_PORT` | `localhost`, `1025` | SMTP; в compose — `mailpit`, `1025` |
| `MAILPIT_PANEL_PASSWORD` | `demo2024` | пароль basic-auth для `/mailpit/` в nginx |

### Тюнинг бота (необязательно)

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `CONTEXT_TTL_SECONDS` | `180` | TTL буфера склейки сообщений |
| `CONTEXT_DEBOUNCE_SECONDS` | `10` | пауза перед разбором склеенных сообщений |
| `CLASSIFIER_MIN_CONFIDENCE` | `0.5` | порог классификатора LLM |
| `STT_MODEL`, `STT_DEVICE`, `STT_COMPUTE_TYPE`, `STT_LANGUAGE` | `small`, `cpu`, `int8`, `ru` | распознавание речи (faster-whisper) |
| `CHECKIN_HOURS` | `24` | за сколько часов до дедлайна слать чек-ин |
| `SCHEDULER_INTERVAL_SECONDS` | `300` | период сканирования планировщика |
| `MORNING_SUMMARY_HOUR` | `9` | час утренней сводки в `BOT_TIMEZONE` |
| `WEBAPP_URL` | — | ссылка на Mini App для кнопки «Фокус-панель» (пусто — кнопки нет) |
| `WEB_URL` | берётся `APP_URL` | ссылка на веб-кабинет для кнопки «Открыть на сайте» и `/web` |

## 3. Структура проекта

```
.
├── bot/                     # Telegram-бот (aiogram 3, long polling, APScheduler)
│   ├── app/
│   │   ├── main.py          # сборка Dispatcher, polling, старт планировщика
│   │   ├── config.py        # конфиг из env
│   │   ├── models.py        # ORM: таблицы bot_* и enum'ы bot_*
│   │   ├── services.py      # доменные операции
│   │   ├── pipeline.py      # триггеры, склейка, классификация, извлечение задачи
│   │   ├── llm.py           # Ollama: классификация/извлечение, препятствия, приёмка
│   │   ├── stt.py           # голос → текст (faster-whisper)
│   │   ├── scheduler.py     # чек-ины за N часов до дедлайна
│   │   ├── summary.py       # утренняя сводка руководителю, план дня сотруднику
│   │   ├── demo.py          # демо-сид
│   │   ├── keyboards.py, ui.py, ux.py, middlewares.py
│   │   └── handlers/        # start, private, group, tasks, drafts, demo
│   ├── tests/               # pytest (реальный PostgreSQL)
│   ├── data/                # локальные данные бота
│   ├── Dockerfile
│   └── requirements.txt
├── backend/                 # FastAPI API и раздача frontend/
│   ├── app/
│   │   ├── main.py          # сборка приложения, страницы, CORS, /health
│   │   ├── config.py        # конфиг из env
│   │   ├── database.py      # create_tables(), migrate_schema()
│   │   ├── models.py        # ORM: users, teams, projects, tasks, ...
│   │   ├── schemas.py       # Pydantic-схемы
│   │   ├── security.py      # bcrypt, JWT, CurrentUser
│   │   ├── services.py      # матрица переходов, приёмка, переносы, bootstrap
│   │   ├── mail.py          # отправка писем через SMTP
│   │   ├── seed.py          # демо-данные (SEED_DEMO)
│   │   └── routers/         # auth, data, tasks, personal
│   ├── tests/               # pytest (реальный PostgreSQL)
│   ├── uploads/             # загруженные файлы результатов
│   ├── Dockerfile
│   └── requirements.txt
├── frontend/                # статические HTML/CSS/JS без сборщика
│   ├── html/                # страницы кабинета, auth/, task/, team/, projects/, bot/
│   ├── css/
│   ├── js/                  # data.js (API), components.js, app.js, pages/*.js
│   └── assets/              # шрифты, иконки
├── nginx/                   # reverse proxy (HTTP→HTTPS), шаблон конфига, certbot
├── pg_data/                 # данные PostgreSQL (локальный том, не коммитить)
├── docker-compose.yml       # db, ollama, ollama-init, bot, backend, nginx, certbot, mailpit
├── .env.example             # шаблон переменных окружения
├── .env                     # локальные секреты (не коммитить)
├── AGENTS.md                # правила проекта, схема БД и роли
├── backend/AGENTS.md        # детали web-части
└── bot/AGENTS.md            # детали бота, сценарии и контракты
```

Префиксы в общей БД: бот — таблицы `bot_*` и enum-типы `bot_*`; web — таблицы
без префикса (`users`, `teams`, `projects`, `tasks`, `task_events`,
`task_submissions`, `personal_notes`, `user_aliases`) и enum-типы `user_role`,
`task_status`, `task_priority`. Общая таблица — `bot_telegram_link_codes`:
код создаёт бот, web читает и помечает `used_at` при привязке Telegram.

## 4. Роли и основные возможности

- **Руководитель** (`manager`): создаёт поручения (через бота или `/api/tasks`),
  видит все задачи, команду и проекты, принимает результаты, возвращает на
  доработку, согласует переносы срока.
- **Сотрудник** (`employee`): видит только свои задачи и связанные проекты,
  меняет их в допустимые статусы, сдаёт результат (текст/ссылка/файл до 20 МБ),
  задаёт вопросы, просит перенос срока, ведёт личные дела и профиль.
- **Бот**: онбординг `/start`, утренняя сводка, чек-ины, сценарии исполнителя,
  группы (перехват поручений с триггерами и эфемерными ответами), `/demo` для
  демонстрации, привязка Telegram↔web по одноразовому коду на 1 час.
- **Web API**: `/api/auth/*`, `/api/bootstrap`, `/api/tasks`, `/api/personal` —
  полное описание в `backend/AGENTS.md`.

## 5. Демонстрационные данные (для оценки демо)

При `SEED_DEMO=true` (по умолчанию) бэкенд при старте засеивает пустую БД
командой, 3 проектами, 6 поручениями со всеми статусами демо-сценария, задачами
«Мои дела» и историей событий. Сид идемпотентен: повторный запуск на непустой
базе ничего не меняет.

### Демо-учётки (все пароли — `demo12345`)

| Логин | Пароль | Имя | Роль | Отдел |
|---|---|---|---|---|
| `alexander` | `demo12345` | Александр К. | Руководитель | Руководитель |
| `maria` | `demo12345` | Мария Орлова | Сотрудник | Сметы и закупки |
| `ilya` | `demo12345` | Илья Волков | Сотрудник | Договоры |
| `anna` | `demo12345` | Анна Белова | Сотрудник | Планирование |
| `alexey` | `demo12345` | Алексей Смирнов | Сотрудник | Клиенты |

### Поручения (задачи)

| Название | Проект | Исполнитель | Статус | Дедлайн | Ожидаемый результат | Примечание |
|---|---|---|---|---|---|---|
| Подготовить смету | Север | Мария Орлова | Приостановлено (blocked) | +3 часа | PDF с итоговой суммой | Препятствие: ждёт цены от поставщика |
| Согласовать договор | Маяк | Илья Волков | На приёмке (pending_acceptance) | +6 часов | Договор со сроком оплаты и графиком поставок | Результат сдан: файл `Договор_Маяк_v2.pdf`, изменён срок оплаты 10→15 дней |
| Отправить письмо клиенту | Маяк | Алексей Смирнов | В работе (late, просрочено) | −3 часа | Письмо отправлено клиенту | Дедлайн прошёл, статуса нет |
| Отправить макеты | Гранит | Мария Орлова | В работе | +1 день 1 час | Ссылка на макеты | |
| Обновить план запуска | Север | Анна Белова | В работе | +1 день | Обновлённый план запуска | Учитывает сдачу сметы |
| Собрать вопросы команды | Север | Алексей Смирнов | В работе | +20 часов | Список вопросов команды | |

UI-коды статусов: `block` (приостановлено), `review` (на приёмке), `late` (просрочено, в работе), `work` (в работе).

### «Мои дела» руководителя (alexander)

- «Позвонить клиенту по смету «Север»» — не выполнено
- «Проверить отчёт «Гранит»» — выполнено

## 6. Переменные, секреты и безопасность

- Секреты (`TELEGRAM_BOT_TOKEN`, `SECRET_KEY`, пароли БД/SMTP) хранить только в
  `.env`; он в `.gitignore`.
- `DEBUG=true` включает dev-секрет и короткий `SECRET_KEY` — только для локальной
  разработки.
- Файлы результатов лежат в `UPLOAD_DIR` (по умолчанию `backend/uploads`), доступ
  к скачиванию проверяется по роли/владельцу задачи.
- Nginx при `APP_DOMAIN=localhost` использует самоподписанный сертификат; на
  реальном домене — Let's Encrypt через certbot.
