# AGENTS.md — Telegram-бот SmartChat

Общие правила проекта, состояние репозитория и запуск — в корневом `AGENTS.md`.
Здесь только всё, что относится к `bot/`.

## 1. Назначение бота

Telegram-бот — ИИ-ассистент руководителя и трекер поручений. Бот принимает текст,
forward и голосовые сообщения, сам создаёт карточки поручений (без ручного канбана),
ведёт исполнителя к результату и закрывает петлю «руководитель ↔ исполнитель».

**Текущий скоуп бота:** Этапы 1–3 — ядро в личке и групповых чатах.
**Вне скоупа:** Telegram Mini App, веб-интерфейс, утренняя сводка в 09:00,
кнопки/шторки «Демо-симуляция».

Бот пишет только таблицы с префиксом `bot_` и enum-типами `bot_*` — чтобы не
конфликтовать с web-схемой (`users`, `tasks`, ...).

## 2. Архитектура бота

```
Telegram Bot API (long polling, aiogram 3)
        │
        ├── private: /start онбординг, роль, /help
        ├── group: my_chat_member (регистрация чата), middleware маппинга участников
        └── (Этапы 2–3) текст/forward/voice → STT → LLM → карточка → scheduler
        │
        ▼
  SQLAlchemy (sync-сессии, короткие транзакции)
        │
        ▼
  PostgreSQL (таблицы bot_users, bot_team_chats, bot_tasks, bot_task_drafts,
              bot_task_proofs, bot_personal_promises, bot_pending_actions,
              bot_telegram_link_codes)
```

Компоненты:

- `bot/app/config.py` — единственный источник env-переменных (`TELEGRAM_BOT_TOKEN`,
  `DATABASE_URL` или `DB_*`, `BOT_TIMEZONE`).
- `bot/app/database.py` — движок, `SessionLocal`, `session_scope()`, `create_tables()`.
- `bot/app/models.py` — ORM-модели и enum'ы домена.
- `bot/app/services.py` — доменные операции (upsert пользователей, регистрация чата,
  создание задачи, переходы статусов, пруфы).
- `bot/app/keyboards.py` — инлайн-клавиатуры.
- `bot/app/ux.py` — UX ожидания: `send_chat_action(TYPING)`, промежуточное сообщение
  «⏳ …» с последующим редактированием.
- `bot/app/middlewares.py` — `MemberSyncMiddleware`: при активности в
  зарегистрированной группе создаёт/обновляет `User` (по умолчанию `executor`).
- `bot/app/llm.py` — Ollama-клиент: классификатор и экстрактор (JSON-only).
- `bot/app/stt.py` — скачивание voice/audio и транскрибация faster-whisper (ленивая
  загрузка модели).
- `bot/app/pipeline.py` — триггеры, буфер контекста с debounce, классификатор,
  извлечение задачи, анти-размытость, черновики и отправка карточек.
- `bot/app/handlers/start.py` — личка: `/start`, выбор роли, `/help`, `/cancel`,
  кнопка «Получить код» для привязки Telegram↔web.
- `bot/app/handlers/private.py` — приём текста/forward/voice, уточнения, прогресс.
- `bot/app/handlers/drafts.py` — инлайн-кнопки подтверждения/редактирования/отмены.
- `bot/app/handlers/group.py` — `my_chat_member`, триггерный перехват и склейка.
- `bot/app/handlers/tasks.py` — Этап 3: кнопки чек-ина, блокеры, сдача результата,
  приёмка/доработка, быстрые действия руководителя.
- `bot/app/handlers/__init__.py` — подключение роутеров.
- `bot/app/main.py` — сборка `Dispatcher`, `set_my_commands`, polling, старт планировщика.
- `bot/app/scheduler.py` — APScheduler: чек-ин исполнителю за `CHECKIN_HOURS` до дедлайна.
- `bot/app/summary.py` — утренняя сводка руководителя: `collect_digest`, `build_digest_text`, `summary_keyboard`, `send_morning_summary(manager_id)`, `broadcast_morning` (cron 09:00).
- `bot/app/demo.py` — идемпотентный демо-сид `seed_demo(session, manager_id)`: 4 задачи и 2 обещания.
- `bot/app/handlers/demo.py` — скрытая команда `/demo` и кнопки симуляции.

## 3. Схема БД бота (Этапы 1–2)

Все таблицы — префикс `bot_`, первичные ключи — UUIDv7, время — timezone-aware
UTC. Требования к БД общие для бота и web — в корневом `AGENTS.md`.

### `bot_users` (`User`)
| Поле | Тип | Примечание |
|---|---|---|
| id | UUIDv7 PK | |
| telegram_id | BigInteger unique, index | Telegram user id |
| username | String nullable | без `@` |
| full_name | String | имя для карточек |
| role | Enum `bot_user_role`: `manager` \| `executor` | по умолчанию `executor` |
| created_at | DateTime(tz) | |

### `bot_team_chats` (`TeamChat`)
| Поле | Тип | Примечание |
|---|---|---|
| id | UUIDv7 PK | |
| chat_id | BigInteger unique, index | Telegram chat id (отрицательный) |
| title | String nullable | |
| manager_id | FK `bot_users.id` | добавивший бота |
| created_at | DateTime(tz) | |

### `bot_tasks` (`Task`) — карточка поручения
| Поле | Тип | Примечание |
|---|---|---|
| id | UUIDv7 PK | |
| title | String | краткая суть |
| description | Text nullable | |
| manager_id | FK `bot_users.id` | постановщик |
| executor_id | FK `bot_users.id` | исполнитель |
| team_chat_id | FK `bot_team_chats.id` nullable | если задача из группы |
| source_chat_id | BigInteger nullable | откуда пришло |
| source_message_id | BigInteger nullable | id исходного сообщения |
| source_context | Text nullable | цитата/ссылка на исходный контекст |
| deadline | DateTime(tz) | дедлайн |
| expected_result | Text | «Ожидали» — критерий приёмки |
| submitted_result | Text nullable | «Прислали» |
| checkin_sent_at | DateTime(tz) nullable | когда отправлен чек-ин (антидубль) |
| status | Enum `bot_task_status` | см. жизненный цикл |
| created_at / updated_at | DateTime(tz) | |

Жизненный цикл статусов (переходы валидируются `services.transition_task`):

```
in_progress (В работе)
   ├──> blocked (🔴 Приостановлен)
   └──> pending_acceptance (🟣 На приёмке) ──> done (Закрыто)
blocked ──> in_progress | pending_acceptance
pending_acceptance ──> in_progress (на доработку)
done ──> ∅
```

### `bot_task_proofs` (`TaskProof`) — «Нить договорённостей»
| Поле | Тип | Примечание |
|---|---|---|
| id | UUIDv7 PK | |
| task_id | FK `bot_tasks.id` cascade delete | |
| author_id | FK `bot_users.id` | |
| kind | Enum `bot_proof_kind`: `text` \| `audio` \| `file` \| `photo` | |
| text_content | Text nullable | текст или расшифровка голосового |
| telegram_file_id | String nullable | для повторной отправки/прослушивания |
| telegram_message_id | BigInteger nullable | |
| created_at | DateTime(tz) | |

### `bot_task_drafts` (`TaskDraft`) — черновик до подтверждения
| Поле | Тип | Примечание |
|---|---|---|
| id | UUIDv7 PK | |
| manager_id | FK `bot_users.id` | кому показываем карточку |
| executor_id | FK `bot_users.id` nullable | после резолва @username |
| executor_username | String nullable | если исполнитель ещё не найден |
| team_chat_id | FK `bot_team_chats.id` nullable | |
| title / description | String / Text nullable | |
| deadline | DateTime(tz) nullable | |
| expected_result | Text nullable | |
| source_chat_id / source_message_id | BigInteger nullable | |
| source_context | Text nullable | исходный текст + уточнения |
| missing_fields | JSONB | `executor` / `deadline` / `expected_result` |
| clarification_question | Text nullable | |
| status | Enum `bot_draft_status` | `needs_clarification` \| `pending_confirmation` \| `confirmed` \| `cancelled` |
| created_at / updated_at | DateTime(tz) | |

Задача в `bot_tasks` создаётся только после нажатия «✅ Подтвердить».

### `bot_personal_promises` (`PersonalPromise`) — «Зеркало личных обещаний»
| Поле | Тип | Примечание |
|---|---|---|
| id | UUIDv7 PK | |
| manager_id | FK `bot_users.id` | |
| text | Text | что обещал руководитель |
| deadline | DateTime(tz) nullable | |
| source_chat_id / source_message_id | BigInteger nullable | |
| source_context | Text nullable | |
| status | String | `open` \| `done` (по умолчанию `open`) |
| created_at | DateTime(tz) | |

### `bot_pending_actions` (`PendingAction`) — ожидание ответа на кнопку
| Поле | Тип | Примечание |
|---|---|---|
| id | UUIDv7 PK | |
| user_id | FK `bot_users.id` cascade | кому ждём ответ |
| task_id | FK `bot_tasks.id` cascade | по какой задаче |
| action | String(32) | `submit` \| `blocker` \| `rework` \| `message` \| `remind` |
| created_at | DateTime(tz) | старее 1 часа ожидание игнорируется |

Хранится в БД, поэтому ожидание переживает рестарт бота; на пользователя — одно.

### `bot_telegram_link_codes` (`TelegramLinkCode`) — код привязки Telegram↔web
| Поле | Тип | Примечание |
|---|---|---|
| id | UUIDv7 PK | |
| code | String(6) unique, index | 6 цифр, ведущие нули сохраняются |
| telegram_id | BigInteger | `from_user.id` |
| expires_at | DateTime(tz) | `created_at + 1 час` |
| used_at | DateTime(tz) nullable | web ставит при успешной привязке |
| created_at | DateTime(tz) | |

Бот только создаёт коды; одноразовость (`used_at`) и запись `users.telegram_id`
делает web (`POST /api/auth/telegram/link`). Таблица общая с web-схемой.

## 4. Роли, онбординг и группы (Этап 1)

- `/start` в личке: если пользователя нет — инлайн-выбор роли
  (`role:manager` / `role:executor`), затем запись в `bot_users`. Если есть —
  приветствие с текущей ролью и подсказкой.
- `my_chat_member` в группе/супергруппе: если бот стал `member`/`administrator`,
  пригласивший пользователь upsert'ится как `manager`, чат пишется в `bot_team_chats`
  (`manager_id` = пригласивший). Удаление бота чат из БД не удаляет.
- Маппинг участников: middleware на входящих сообщениях в **зарегистрированной**
  группе создаёт `User` с ролью `executor` (существующие роли не понижаются),
  обновляет `username`/`full_name`. Это позволяет резолвить `@username` → `telegram_id`.
  Ограничение: username участника, который ещё ничего не писал после добавления бота,
  неизвестен — до его первой активности или ручного сопоставления.
- **Group Privacy у бота должен быть выключен**: BotFather → `/setprivacy` →
  выбрать бота → `Disable`. Иначе бот не видит обычные сообщения группы и не может
  ловить триггеры и маппить участников. Также боту нужны права читать сообщения
  (в супергруппах — быть администратором либо отключённая privacy).
- Короткое меню команд (`set_my_commands`): `/start`, `/help`, `/cancel`.
  `/cancel` в личке очищает ожидание ответа на кнопку и активный черновик.
- UX ожидания: перед ответом — `send_chat_action(TYPING)` и/или промежуточное
  сообщение «⏳ …», затем редактирование через `edit_message_text`.

## 5. Логика Этапа 2 (реализовано)

### Триггеры группового перехвата
Бот читает сообщения только в зарегистрированных `TeamChat`. Быстрый префильтр —
сообщение попадает в LLM только если есть хотя бы один триггер:
1. упоминание бота (`@bot_username`, `entities` типа `mention`/`bot_command`);
2. тег участника (`@username`);
3. маркеры поручения/срока: «задача», «дедлайн», «сделай», «подготовь»,
   «к завтрашнему», «до <время/день>», «надо», «нужно», «скинь», «проверь».
Личные сообщения руководителя обрабатываются без префильтра.

### Конвейер обработки
1. Нормализация: текст / `caption` / forward-текст / голосовое → STT.
2. Классификатор (быстрый LLM): `is_task`, `is_promise` (первое лицо руководителя),
   `confidence`, `reason`. Болтовня отбрасывается молча.
3. Контекстная склейка: буфер последних сообщений чата/пользователя (TTL ~2–5 мин,
   ключ `(chat_id, user_id)`); реплай и следующие сообщения склеиваются в одну задачу.
   В группе реплай на сообщение исполнителя уточняет исполнителя/срок.
4. Извлечение (LLM, JSON): `title`, `description`, `executor_username`,
   `deadline_iso`, `expected_result`, `promise_text`, `missing_fields`,
   `needs_clarification`.
5. «Зеркало личных обещаний»: интент первого лица руководителя («я сделаю»,
   «напомни мне», «скину сам завтра») → `PersonalPromise`, не задача сотруднику.
6. Анти-размытость: если не хватает исполнителя, срока или размыт `expected_result` —
   короткий уточняющий вопрос руководителю в личку; подсветить, что проверить.
7. Подтверждение: превью карточки руководителю в личке с кнопками
   `✅ Подтвердить` / `✏️ Изменить` / `❌ Отменить`. Задача создаётся в БД только после
   подтверждения.
8. Анти-спам в группе: при перехвате — реакция/короткое сообщение в группу
   («⚡️ Поймал задачу для @username. Детали и подтверждение отправил руководителю в личку»),
   вся карточка и уточнения — только в личку руководителю.

### Промпты LLM (черновики, JSON-only ответы)

Классификатор:
```
Ты — классификатор рабочих сообщений в Telegram.
Верни строго JSON: {"is_task": bool, "is_promise": bool, "confidence": 0..1, "reason": str}.
is_task — поручение ДРУГОМУ сотруднику сделать работу к сроку: обращение к @username
или по имени сотрудника, «сделай», «подготовь», «скинь», «проверь».
is_promise — обязательство автора сделать что-то самому: глаголы 1-го лица
(«я сделаю», «согласую», «перезвоню», «отправлю») или «напомни мне»;
is_task=false, даже если указан срок. Есть few-shot примеры.
Бытовая болтовня и приветствия — is_task=false, is_promise=false.
```
Экстрактор:
```
Ты — ассистент руководителя. Извлеки поручение из текста и контекста.
Верни строго JSON с полями:
title, description, executor_username (только @username из текста без @, не имя; иначе null),
deadline_iso (ISO 8601 со смещением {timezone} или null), expected_result (критерий приёмки или null),
promise_text (если это личное обещание руководителя, иначе null),
confidence (0..1), missing_fields (список строк), clarification_question (строка или null).
Не выдумывай срок и исполнителя. Если непонятно — перечисли в missing_fields.
Относительные сроки («сегодня», «завтра», «до пятницы») считай от {now_iso}, дедлайн всегда в будущем.
Текущее время: {now_iso}. Часовой пояс: {timezone}.
```
Сверка приёмки (Этап 3):
```
Сравни ожидаемый результат и присланный. Верни JSON:
{"matches": bool, "confidence": 0..1, "summary": str, "gaps": [str]}.
```
Детектор блокеров (Этап 3):
```
Определи, есть ли в ответе исполнителя признаки простоя/блокера
(жду, не ответили, нет доступа, застрял, не прислали и т.п.).
Верни JSON: {"has_blocker": bool, "reason": str, "confidence": 0..1}.
Блокер важнее нажатой кнопки «Всё по плану».
```

## 6. Логика Этапа 3 (реализовано)

- После подтверждения — карточка исполнителю в личку: постановщик, срок,
  `expected_result`, цитата/ссылка на исходный контекст и кнопки
  `📎 Сдать результат` / `⚠ Есть блокер`.
- Планировщик (`scheduler.py`, APScheduler): раз в `SCHEDULER_INTERVAL_SECONDS`
  ищет задачи `in_progress` с дедлайном в пределах `CHECKIN_HOURS`, пишет исполнителю
  с кнопками `✓ Всё по плану`, `⚠ Есть блокер`, `📎 Сдать результат` и ставит
  `checkin_sent_at`, чтобы не дублировать.
- Свободный ответ исполнителя текстом/голосом/файлом тоже обрабатывается: детектор
  «тихих блокеров» (`llm.detect_blocker`) срабатывает и без кнопки. При блокере:
  `status=blocked`, ответ сохраняется как `TaskProof`, руководителю уходит алерт.
- Алерт руководителю в личку: причина, аудио-пруф (пересылается по `file_id`) и
  кнопки `📅 +1 день` (сдвиг дедлайна, сбрасывает чек-ин) /
  `✍️ Написать исполнителю` / `🔔 Напомнить участнику` (по `@username`).
- Сдача: кнопка `📎 Сдать результат` или текст/голос/файл → `pending_acceptance`,
  `submitted_result`, LLM-сверка с `expected_result` (для файлов и фото сверки нет —
  вложение пересылается руководителю), карточка приёмки руководителю:
  `✓ Принять` (`done` + уведомление исполнителю) или `🎙 На доработку`
  (принять голос/текст правки, вернуть `in_progress`, переслать правку исполнителю).
- Кнопка `✓ Всё по плану` пишет пруф «всё по плану» в нить задачи; последующий
  свободный ответ исполнителя всё равно проходит через детектор блокеров.
- Если LLM недоступна, сдача всё равно уходит руководителю (без сверки), а свободный
  ответ исполнителя сохраняется как пруф без блокер-детекта.

## 6.1 Этапы 4–5: сводка и демо (реализовано)

- Утренняя сводка (`summary.py`): cron в планировщике по `MORNING_SUMMARY_HOUR` (09:00)
  в `BOT_TIMEZONE`, получатели — руководители, у которых есть задачи.
  `send_morning_summary(manager_id)` собирает и отправляет сводку вручную (демо).
  Блоки: `🔴 КРИТИЧЕСКИЕ БЛОКЕРЫ` (причина из последнего пруфа, кнопки
  `mg:message` / `mg:resolve`), `🟣 ЖДУТ ПРИЁМКИ` (`task:accept` / `task:rework`),
  `🟡 ГОРИТ СЕГОДНЯ`, `⚪ МОИ ОБЕЩАНИЯ`. Внизу — `WebAppInfo(WEBAPP_URL)` при заданном
  `WEBAPP_URL` и `🎙 Запустить чек-ин` (`summary:checkin` → принудительные чек-ины
  по задачам этого руководителя).
  В блоке не больше `BLOCK_LIMIT` (4) задач.
- Сдача файла: `submitted_result` = имя файла (`document.file_name`), вложение
  пересылается руководителю; LLM-сверка по файлам не запускается.
- `/demo` (личка, скрытая): меню `☀️ Симулировать утро`, `⏰ Запустить чек-ин`,
  `🔄 Сбросить демо`. Команда назначает пользователя `manager`, сидит сценарий;
  `☀️` шлёт сводку без перезаливки данных, `🔄` перезаливает сид,
  `⏰` шлёт принудительные чек-ины по активным задачам этого руководителя.
- `parse_deadline(iso, text)` поправляет день по тексту («сегодня/завтра/послезавтра»,
  дни недели): qwen3:1.7b путает относительные даты.
- Сид (`demo.seed_demo`): идемпотентно перезаливает задачи с маркером
  `source_context="demo"` и два обещания руководителя. Исполнители — фиктивные
  пользователи с `telegram_id` 910000001..4; задача «Доставка партии WB» назначена
  самому руководителю, чтобы демо-чек-ин приходил в его личку.
- Руководитель, у которого есть активная задача как у исполнителя, отвечает по ней
  в исполнительском контуре (`handlers/private.py`), но при открытом черновике или
  ожидании ответа руководителя (`message` / `rework` / `remind`) остаётся в контуре
  руководителя; ожидание сдачи/блокера (`submit` / `blocker`) ведёт в исполнительский.

## 7. Конвенции кода бота

- Python 3.14+, async `aiogram 3`, синхронный SQLAlchemy 2.x (короткие сессии через
  `with session_scope():`), только PostgreSQL (`psycopg`); правила БД — в корневом
  `AGENTS.md`.
- Конфиг только через `bot/app/config.py`; секреты — только в `.env` (не коммитить).
- Все таблицы бота — с префиксом `bot_`; enum-типы — с префиксом `bot_`.
- Доменная логика — в `services.py`, хендлеры тонкие. Ошибки БД не глотать.
- На входе из Telegram валидировать `from_user`/`chat` на `None` и тип чата.
- Тексты бота — на русском, коротко, с эмодзи-статусами (`⏳`, `🔴`, `🟣`, `✓`, `⚠`, `📎`).
- Новую нетривиальную логику покрывать тестами в `bot/tests/`
  (`pytest`, запуск из `bot/`: `python -m pytest`). Тесты идут на реальном
  PostgreSQL: нужен `docker compose up -d db`, отдельная БД `<DB_NAME>_test`
  создаётся автоматически, таблицы пересоздаются перед каждым тестом.
- Минимальный диф: не трогать `backend/`, `frontend/`, `nginx/`, пока задача этого
  не требует.

## 8. Переменные окружения бота

Общие переменные БД (`DATABASE_URL` или `DB_USER`, `DB_PASS`, `DB_HOST`,
`DB_PORT`, `DB_NAME`) — в корневом `AGENTS.md` и `.env.example`.

| Переменная | Назначение |
|---|---|
| `TELEGRAM_BOT_TOKEN` | токен бота от BotFather (обязателен для запуска) |
| `BOT_TIMEZONE` | часовой пояс для дедлайнов (по умолчанию `Europe/Moscow`) |
| `OLLAMA_URL`, `OLLAMA_MODEL` | LLM (Ollama `/api/chat`) |
| `CONTEXT_TTL_SECONDS` | TTL буфера склейки (по умолчанию 180) |
| `CONTEXT_DEBOUNCE_SECONDS` | пауза перед разбором склеенных сообщений (3.0) |
| `CLASSIFIER_MIN_CONFIDENCE` | порог классификатора (0.5) |
| `CHECKIN_HOURS` | за сколько часов до дедлайна слать чек-ин (24) |
| `SCHEDULER_INTERVAL_SECONDS` | период сканирования задач планировщиком (300) |
| `MORNING_SUMMARY_HOUR` | час утренней сводки в `BOT_TIMEZONE` (9) |
| `WEBAPP_URL` | ссылка на Mini App для кнопки «Фокус-панель» (пусто — без кнопки) |
| `STT_MODEL`, `STT_DEVICE`, `STT_COMPUTE_TYPE`, `STT_LANGUAGE` | faster-whisper |

Запуск локально: `cd bot && python -m app.main`. Docker: сервис `bot`
(рядом — `db`, `ollama`, `ollama-init`, а также web-часть `backend`, `nginx`,
`certbot`).

## 9. Интеграция Telegram↔web: привязка аккаунта (реализовано)

Web-часть принимает 6-значный код из бота через `POST /api/auth/telegram/link`
и записывает `users.telegram_id`. Бот создаёт одноразовые коды в общей таблице
`bot_telegram_link_codes` (ORM-модель `TelegramLinkCode` в `bot/app/models.py`
совпадает с web-схемой по колонкам и типам):

| Поле | Тип | Примечание |
|---|---|---|
| id | UUIDv7 PK | |
| code | String(6) unique, index | 6 цифр, ведущие нули сохраняются |
| telegram_id | BigInteger | `from_user.id` |
| expires_at | DateTime(tz) | `created_at + 1 час` |
| used_at | DateTime(tz) nullable | web ставит при успешной привязке |
| created_at | DateTime(tz) | |

Правило владения: web читает таблицу и ставит `used_at`; бот только создаёт коды.
Web при привязке также проверяет, что `telegram_id` не занят другим пользователем
(`users.telegram_id` unique); коды одноразовые и живут 1 час.

### Что сделано в боте
- `services.create_telegram_link_code(session, telegram_id=..., now=...)` —
  генерирует `secrets.randbelow(10**6):06d`, повторяет при коллизии с уже
  существующим кодом, пишет строку со сроком `1 час` и `used_at=None`.
- `keyboards.telegram_link_keyboard()` — inline-кнопка «🔗 Получить код»
  (`tg_link:code`); показывается в `/start` (для существующего профиля и после
  выбора роли) и в `/help`.
- `handlers/start.py`: callback `tg_link:code` и текст «Получить код» в личке
  присылают пользователю 6-значный код с пояснением, что он действует 1 час и
  вводится на сайте в разделе «Telegram». В группе callback отклоняется
  `show_alert`.
- Тесты: `test_core.py` (ведущие нули, TTL, повтор при коллизии, callback/текст,
  отказ в группе), `test_routing.py` (кнопка в `/help`, callback и текст через
  `Dispatcher`, запись в БД).
- Не пишет в таблицу `users`: привязку `users.telegram_id` делает только web.
  Для будущего сопоставления в сценариях бота читать `users.telegram_id`
  (read-only).

## 10. Чек-лист разработки бота

### Этап 1. Фундамент (выполнено)
- [x] Модели `User`, `TeamChat`, `Task`, `TaskProof`, `PersonalPromise`
- [x] Статусы `in_progress` → `blocked` → `pending_acceptance` → `done` + валидация переходов
- [x] Поля карточки: постановщик, исполнитель, дедлайн, описание, исходный контекст,
      `expected_result`, `submitted_result`, пруфы
- [x] Онбординг `/start` с выбором роли в личке
- [x] `my_chat_member`: регистрация группы и назначение руководителя
- [x] Автоматический маппинг участников группы middleware'ом
- [x] Короткое меню команд `set_my_commands`
- [x] UX ожидания: typing + промежуточное сообщение с редактированием
- [x] Dockerfile/compose для сервиса `bot`, `.env.example`, тесты

### Этап 2. Интеллектуальный ввод (выполнено)
- [x] Приём текста, forward и голосовых в личке руководителя
- [x] STT: скачивание voice/audio → транскрибация → текст в LLM
- [x] Триггерный префильтр в зарегистрированных группах
- [x] LLM-классификатор реального поручения/обещания
- [x] Контекстная склейка сообщений (буфер TTL, реплай-уточнения)
- [x] Извлечение карточки задачи и `expected_result`
- [x] «Зеркало личных обещаний» → `PersonalPromise`
- [x] Анти-размытость: уточняющие вопросы руководителю
- [x] Превью-карточка с кнопками подтвердить/изменить/отменить
- [x] Анти-спам в группе: короткое уведомление, карточка — в личку

### Этап 3. Сценарии исполнителя и закрытие петель (выполнено)
- [x] Базовая карточка нового поручения исполнителю в личку (расширить в Этапе 3)
- [x] APScheduler и проактивный чек-ин за 24 часа до дедлайна
- [x] Кнопки `Всё по плану` / `Есть блокер` / `Сдать результат`
- [x] Свободный ответ исполнителя текстом/голосом
- [x] Детектор «тихих блокеров» + `TaskProof` + `blocked`
- [x] Алерт руководителю с аудио-пруфом и быстрыми действиями
- [x] Контур приёмки: `pending_acceptance`, LLM-сверка, `Принять` / `На доработку`
- [x] Возврат на доработку с голосовой/текстовой правкой

### Этап 4. Утренняя сводка (выполнено)
- [x] Cron 09:00 по `MORNING_SUMMARY_HOUR`, рассылка руководителям с задачами
- [x] `send_morning_summary(manager_id)` для демо и ручного вызова
- [x] Блоки: блокеры, приёмки, дедлайны сегодня, обещания; лимит 4 на блок
- [x] Кнопки `mg:message` / `mg:resolve`, `task:accept` / `task:rework`
- [x] `[🎯 Фокус-панель]` при `WEBAPP_URL`, `[🎙 Запустить чек-ин]`

### Этап 5. Демо (выполнено)
- [x] Скрытая `/demo` с меню симуляции (утро, чек-ин, сброс)
- [x] Идемпотентный `demo.seed_demo` (4 задачи, 2 обещания, пруф блокера)
- [x] Имя файла в `submitted_result` + пересылка вложения руководителю

### Этап 6. Привязка Telegram↔web (выполнено)
- [x] Кнопка «Получить код» в личке и генерация одноразового 6-значного кода на 1 час
- [x] Запись кодов в `bot_telegram_link_codes` по контракту из раздела 9
- [x] Тесты генерации/срока/уникальности и приёмки кода web-частью
