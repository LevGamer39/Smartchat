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
              bot_task_proofs, bot_personal_promises, bot_pending_actions)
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
- `bot/app/handlers/start.py` — личка: `/start`, выбор роли, `/help`, `/cancel`.
- `bot/app/handlers/private.py` — приём текста/forward/voice, уточнения, прогресс.
- `bot/app/handlers/drafts.py` — инлайн-кнопки подтверждения/редактирования/отмены.
- `bot/app/handlers/group.py` — `my_chat_member`, триггерный перехват и склейка.
- `bot/app/handlers/tasks.py` — Этап 3: кнопки чек-ина, блокеры, сдача результата,
  приёмка/доработка, быстрые действия руководителя.
- `bot/app/handlers/__init__.py` — подключение роутеров.
- `bot/app/main.py` — сборка `Dispatcher`, `set_my_commands`, polling, старт планировщика.
- `bot/app/scheduler.py` — APScheduler: чек-ин исполнителю за `CHECKIN_HOURS` до дедлайна.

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
is_task — поручение сотруднику (кому-то сделать работу к сроку).
is_promise — обещание самого руководителя/автора сделать что-то самому.
Бытовая болтовня со словом «задача» — is_task=false.
```
Экстрактор:
```
Ты — ассистент руководителя. Извлеки поручение из текста и контекста.
Верни строго JSON с полями:
title, description, executor_username (без @ или null),
deadline_iso (ISO 8601 или null), expected_result (критерий приёмки или null),
promise_text (если это личное обещание руководителя, иначе null),
confidence (0..1), missing_fields (список строк), clarification_question (строка или null).
Не выдумывай срок и исполнителя. Если непонятно — перечисли в missing_fields.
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
  `submitted_result`, LLM-сверка с `expected_result`, карточка приёмки руководителю:
  `✓ Принять` (`done` + уведомление исполнителю) или `🎙 На доработку`
  (принять голос/текст правки, вернуть `in_progress`, переслать правку исполнителю).
- Кнопка `✓ Всё по плану` пишет пруф «всё по плану» в нить задачи; последующий
  свободный ответ исполнителя всё равно проходит через детектор блокеров.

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
| `STT_MODEL`, `STT_DEVICE`, `STT_COMPUTE_TYPE`, `STT_LANGUAGE` | faster-whisper |

Запуск локально: `cd bot && python -m app.main`. Docker: сервис `bot`
(рядом — `db`, `ollama`, `ollama-init`, а также web-часть `backend`, `nginx`,
`certbot`).

## 9. Интеграция Telegram↔web: привязка аккаунта (будущая задача)

Web-часть уже принимает 6-значный код из бота через `POST /api/auth/telegram/link`
и записывает `users.telegram_id`. Бот должен только создавать одноразовые коды в
общей таблице `bot_telegram_link_codes` (её создаёт web-схема; модель бота должна
совпадать по колонкам и типам):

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

### План и чек-лист для будущего агента
- [ ] Добавить ORM-модель `TelegramLinkCode` (`__tablename__ = "bot_telegram_link_codes"`)
      с колонками из таблицы выше; импортировать её в `create_tables()`.
- [ ] В личке добавить кнопку «Получить код» (inline-кнопка на `/start` и `/help`,
      callback `tg_link:code`; при необходимости обработать текст «Получить код»).
- [ ] На нажатие генерировать `secrets.randbelow(10**6):06d`, проверять уникальность
      среди активных кодов (повтор при коллизии), писать строку с
      `telegram_id=from_user.id`, `expires_at=utcnow()+1 час`, `used_at=NULL`.
- [ ] Отправлять пользователю код в личку по-русски с пояснением, что он действует
      1 час и вводится на сайте в разделе «Telegram».
- [ ] Работать только в приватном чате; нажатие в группе отклонять через
      `callback.answer(..., show_alert=True)`. По желанию гасить предыдущие
      неиспользованные коды этого пользователя.
- [ ] Покрыть тестами в `bot/tests/`: генерация 6 цифр с ведущими нулями, срок
      1 час, уникальность, запись в таблицу, отказ в группе, одноразовость со
      стороны web (после `used_at` код не принимается).
- [ ] Не писать в таблицу `users`: привязку `users.telegram_id` делает только web.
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

### Этап 4. Привязка Telegram↔web (запланировано)
- [ ] Кнопка «Получить код» в личке и генерация одноразового 6-значного кода на 1 час
- [ ] Запись кодов в `bot_telegram_link_codes` по контракту из раздела 9
- [ ] Тесты генерации/срока/уникальности и приёмки кода web-частью
