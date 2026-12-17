# AGENTS.md — Telegram-бот SmartChat

Общие правила проекта, состояние репозитория и запуск — в корневом `AGENTS.md`.
Здесь только всё, что относится к `bot/`.

## 1. Назначение бота

Telegram-бот — ИИ-ассистент руководителя и трекер поручений. Бот принимает текст,
forward и голосовые сообщения, сам создаёт карточки поручений (без ручного канбана),
ведёт исполнителя к результату и закрывает петлю «руководитель ↔ исполнитель».

**Текущий скоуп бота:** ядро в личке и группах, сценарии исполнителя (чек-ины,
пауза/препятствия, приёмка), утренняя сводка, `/demo`, привязка Telegram↔web.
**Вне скоупа/отложено:** Telegram Mini App, белый список доступа через сайт
(регистрация по web-профилю); права по ролям и остальные функции web-кабинета
реализованы в `backend/` + `frontend/` (см. `backend/AGENTS.md`).

**Статус (17.12.2026):** код всех этапов 1–6 + роль «Сотрудник» реализован,
`pytest` — 60 passed; живые прогоны на реальном Telegram + Ollama (`qwen3:1.7b-q8_0`)
+ PostgreSQL: личка, `/demo`, сводка, чек-ины, полный цикл задачи (черновик →
сотрудник → блокер/пауза → сдача файла/текста → доработка → приёмка), группа
(перехват, команды `/help`/`/task`/`/cancel` с `@bot`, эфемерные ответы при
боте-админе, реплай-уточнение, автосправка при добавлении бота). В боте закрыты
пункты спеки «Сотрудник»: карточка с `✓ Принял в работу` / `❓ Задать вопрос` /
`🕒 Запросить перенос` / `🌐 Открыть на сайте`, вопрос-ответ через руководителя,
запрос переноса срока (кнопка и свободный текст/голос) с согласованием, дифф срока,
автосдача файлом/фото и текстом (`is_submission`), выбор задачи при нескольких
активных, `/tasks` с кнопками открытия карточки, `/web`, утренний план дня
сотруднику. Уведомления/сводка/чек-ины/плановые карточки используют слоты
`notice:*` (удалить прошлое и отправить новое — с оповещением), код привязки —
слот `link`. Не проверено вживую: алиасы на реальной web-схеме (таблицы
`users`/`user_aliases` теперь создаёт web-часть), доставка эфемерных команд из
меню клиента. STT проверен вживую (gTTS-сэмпл, faster-whisper `small`, модель
вшита в образ; закреплён `av==16.1.0` — av 19 ломал `decode_audio`). Вне бота:
веб-кабинет сотрудника и «Мои дела» реализованы в `backend/` + `frontend/`
(`personal_notes`, `/api/personal`, `/personal`).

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
              bot_task_proofs, bot_pending_actions, bot_pending_contents,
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
- `bot/app/ui.py` — управление сообщениями: в личке слоты `notice`/`menu` и
  `notice:*` — удалить прошлое и отправить новое (с уведомлением), `main`/
  `task:<id>`/`draft:<id>` — заменить; в группе — новое сообщение, персональные
  ответы эфемерно (`EphemeralMessageParameters`: `callback_query_id` или
  `receiver_user_id`, если бот админ; иначе обычное сообщение).
- `bot/app/middlewares.py` — `MemberSyncMiddleware`: при активности в
  зарегистрированной группе создаёт/обновляет `User` (по умолчанию `executor`).
- `bot/app/llm.py` — Ollama-клиент: `classify_and_extract` (один вызов —
  классификатор + экстрактор, fallback на два вызова), `detect_blocker`
  (`has_blocker`/`is_submission`), `detect_extension`, `verify_acceptance`.
- `bot/app/stt.py` — скачивание voice/audio и транскрибация faster-whisper (ленивая
  загрузка модели).
- `bot/app/pipeline.py` — триггеры, буфер контекста с debounce, классификатор,
  извлечение задачи, анти-размытость, черновики и отправка карточек.
- `bot/app/handlers/start.py` — личка: `/start`, выбор роли, `/help` (свой текст
  для каждой роли), `/cancel`, персональное меню команд по роли
  (`apply_role_commands`), кнопка «Получить код» для привязки Telegram↔web
  (слот `link`).
- `bot/app/handlers/private.py` — приём текста/forward/voice, уточнения, прогресс,
  `/task` (только руководитель), `/tasks` (только сотрудник), `/web`, `/cancel`.
- `bot/app/handlers/drafts.py` — инлайн-кнопки подтверждения/редактирования/отмены.
- `bot/app/handlers/group.py` — `my_chat_member` (регистрация чата + автосправка
  `GROUP_HELP`), триггерный перехват и склейка, групповые `/help`/`/task`/`/cancel`.
- `bot/app/handlers/tasks.py` — сценарии сотрудника и руководителя: карточка
  (`Принял`/`Сдать`/`Пауза`/`Вопрос`/`Перенос`/сайт), выбор задачи, автосдача,
  приёмка/доработка, ответы на вопросы и переносы, быстрые действия руководителя.
- `bot/app/handlers/__init__.py` — подключение роутеров.
- `bot/app/main.py` — сборка `Dispatcher`, `set_my_commands`, polling, старт планировщика.
- `bot/app/scheduler.py` — APScheduler: чек-ин исполнителю за `CHECKIN_HOURS` до дедлайна.
- `bot/app/summary.py` — утренняя сводка руководителя и план дня сотрудника:
  `collect_digest`, `build_digest_text`, `summary_keyboard`,
  `send_morning_summary(manager_id)`, `collect_executor_plan`,
  `build_executor_plan_text`, `send_executor_plan`, `broadcast_morning` (cron 09:00).
- `bot/app/demo.py` — идемпотентный демо-сид `seed_demo(session, manager_id)`: 4 задачи.
- `bot/app/handlers/demo.py` — скрытая команда `/demo` и кнопки симуляции.

## 3. Схема БД бота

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
| requested_deadline | DateTime(tz) nullable | запрошенный сотрудником перенос срока |
| request_reason | Text nullable | причина переноса |
| rework_note | Text nullable | правка руководителя при возврате на доработку |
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

### `bot_pending_actions` (`PendingAction`) — ожидание ответа на кнопку
| Поле | Тип | Примечание |
|---|---|---|
| id | UUIDv7 PK | |
| user_id | FK `bot_users.id` cascade | кому ждём ответ |
| task_id | FK `bot_tasks.id` cascade | по какой задаче |
| action | String(32) | `submit` \| `blocker` \| `rework` \| `message` \| `remind` \| `question` \| `extension` |
| created_at | DateTime(tz) | старее 1 часа ожидание игнорируется |

Хранится в БД, поэтому ожидание переживает рестарт бота; на пользователя — одно.

### `bot_pending_contents` (`PendingContent`) — контент при выборе задачи
| Поле | Тип | Примечание |
|---|---|---|
| id | UUIDv7 PK | |
| user_id | FK `bot_users.id` cascade | кому принадлежит контент |
| action | String(32) | действие, которое ждёт выбора задачи |
| text | Text nullable | текст/расшифровка |
| kind | String(16) | `text` \| `audio` \| `file` \| `photo` |
| file_id | String nullable | вложение Telegram |
| created_at | DateTime(tz) | старее 1 часа игнорируется |

Используется, когда у сотрудника несколько активных задач: контент сохраняется
в БД до нажатия кнопки выбора, переживает рестарт бота; на пользователя — одно.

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
  (`manager_id` = пригласивший), бот сам пишет в группу краткую справку (`GROUP_HELP`).
  Удаление бота чат из БД не удаляет.
- Маппинг участников: middleware на входящих сообщениях в **зарегистрированной**
  группе создаёт `User` с ролью `executor` (существующие роли не понижаются),
  обновляет `username`/`full_name`. Это позволяет резолвить `@username` → `telegram_id`.
  Ограничение: username участника, который ещё ничего не писал после добавления бота,
  неизвестен — до его первой активности или ручного сопоставления.
- **Group Privacy у бота должен быть выключен**: BotFather → `/setprivacy` →
  выбрать бота → `Disable`. Иначе бот не видит обычные сообщения группы и не может
  ловить триггеры и маппить участников. Также боту нужны права читать сообщения
  (в супергруппах — быть администратором либо отключённая privacy).
- Короткое меню команд (`set_my_commands`): роль определяет набор команд через
  персональный scope `BotCommandScopeChat` — руководитель: `/start`, `/task`,
  `/web`, `/help`, `/cancel`; сотрудник: `/start`, `/tasks`, `/web`, `/help`,
  `/cancel`. До выбора роли — только `/start`, `/help`. Группа: `/task`, `/help`,
  `/cancel`. `/help` в личке и группе показывает справку только своей роли;
  `/task` (личка и группа) — только руководителю, `/tasks` — только сотруднику.
  `/cancel` у руководителя отменяет черновик, у сотрудника — ожидание ответа.
- UX ожидания: перед ответом — `send_chat_action(TYPING)` и/или промежуточное
  сообщение «⏳ …», затем редактирование через `edit_message_text`.

## 5. Логика Этапа 2 (реализовано)

### Триггеры группового перехвата
Бот читает сообщения только в зарегистрированных `TeamChat`. Быстрый префильтр —
сообщение попадает в LLM только если есть хотя бы один триггер:
1. упоминание бота (`@bot_username`, `entities` типа `mention`/`bot_command`);
2. тег участника (`@username`);
3. маркеры поручения/срока: «задача», «дедлайн», «сделай», «подготовь»,
   «к завтрашнему», «до <время/день>», «надо», «нужно», «скинь», «проверь»;
4. алиас из web-таблицы `user_aliases` (например «Саша логист») через
   `users.telegram_id` (read-only; без web-таблиц пропускается).
Личные сообщения руководителя обрабатываются без префильтра.

### Конвейер обработки
1. Нормализация: текст / `caption` / forward-текст / голосовое → STT.
2. Классификатор (быстрый LLM): `is_task`, `is_self_task` (автор о себе),
   `confidence`, `reason`. Болтовня отбрасывается молча: в личке бот не пишет
   «не вижу поручения», а промежуточное «⏳ Анализирую…» удаляет.
3. `/task [текст]` (или реплай на сообщение) пропускает классификатор и сразу
   разбирает текст как поручение.
4. Контекстная склейка: буфер сообщений (TTL, ключ `(chat_id, user_id)`), пауза
   `CONTEXT_DEBOUNCE_SECONDS`; реплай-сообщения склеиваются в одну задачу.
5. Извлечение (LLM, JSON): `title`, `description`, `executor_username`,
   `deadline_iso`, `expected_result`, `missing_fields`, `clarification_question`.
6. Поручение на себя: `is_self_task` («я сделаю», «согласую», «перезвоню»,
   «напомни мне») → исполнитель сам руководитель; сущности «обещания» нет.
7. Анти-размытость: если не хватает исполнителя, срока или размыт `expected_result` —
   короткий уточняющий вопрос руководителю в личку; подсветить, что проверить.
8. Подтверждение: превью карточки руководителю в личке с кнопками
   `✅ Подтвердить` / `✏️ Изменить` / `❌ Отменить`. Задача создаётся в БД только после
   подтверждения.
9. Анти-спам в группе: при перехвате — эфемерное сообщение автору («видите только вы»),
   вся карточка и уточнения — только в личку руководителю; если бот не админ группы,
   уведомление уходит обычным сообщением.

### Промпты LLM (JSON-only ответы)

Основной путь — один вызов `COMBINED_PROMPT`: классификация (`is_task`,
`is_self_task`, `confidence`, `reason`) + извлечение (`title`, `description`,
`executor_username`, `deadline_iso`, `expected_result`, `missing_fields`,
`clarification_question`). Если LLM-объект не умеет `classify_and_extract`
(тестовые заглушки) — fallback на отдельные `CLASSIFIER_PROMPT` и `EXTRACTOR_PROMPT`.
Отдельные промпты: `BLOCKER_PROMPT` (`has_blocker` + `is_submission`),
`EXTENSION_PROMPT` (`has_request`, `deadline_iso`, `reason`), `ACCEPTANCE_PROMPT`
(`matches`, `confidence`, `summary`, `gaps`). Тексты промптов — в `bot/app/llm.py`.

## 6. Логика Этапа 3 (реализовано)

- После подтверждения — карточка исполнителю в личку: постановщик, срок,
  `expected_result`, цитата/ссылка на исходный контекст и кнопки
  `📎 Сдать результат` / `⏸ Пауза`.
- Планировщик (`scheduler.py`, APScheduler): раз в `SCHEDULER_INTERVAL_SECONDS`
  ищет задачи `in_progress` с дедлайном в пределах `CHECKIN_HOURS`, пишет исполнителю
  с кнопками `✓ Всё по плану`, `⏸ Пауза`, `📎 Сдать результат` и ставит
  `checkin_sent_at`, чтобы не дублировать.
- Свободный ответ исполнителя текстом/голосом/файлом тоже обрабатывается: детектор
  «тихих препятствий» (`llm.detect_blocker`) срабатывает и без кнопки. При препятствии:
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
  свободный ответ исполнителя всё равно проходит через детектор препятствий.
- Если LLM недоступна, сдача всё равно уходит руководителю (без сверки), а свободный
  ответ исполнителя сохраняется как пруф без детекта препятствий.

## 6.1 Этапы 4–5: сводка и демо (реализовано)

- Утренняя сводка (`summary.py`): cron в планировщике по `MORNING_SUMMARY_HOUR` (09:00)
  в `BOT_TIMEZONE`, получатели — руководители, у которых есть задачи.
  `send_morning_summary(manager_id)` собирает и отправляет сводку вручную (демо).
  Блоки: `⚠ ПРЕПЯТСТВИЯ` (причина из последнего пруфа, кнопки
  `mg:message` / `mg:resolve`), `🟣 ЖДУТ ПРИЁМКИ` (`task:accept` / `task:rework`),
  `🟡 ГОРИТ СЕГОДНЯ`. Внизу — `WebAppInfo(WEBAPP_URL)` при заданном
  `WEBAPP_URL` и `🎙 Запустить чек-ин` (`summary:checkin` → принудительные чек-ины
  по задачам этого руководителя). В блоке не больше `BLOCK_LIMIT` (4) задач.
  Сотрудникам утром уходит план дня (`☀️ ПЛАН ДНЯ`): на доработке, горит
  сегодня/завтра, в работе, на паузе.
- Уведомления, сводка, план дня, чек-ины и карточки приёмки/вопросов/переносов
  отправляются в слотах `notice:*` (`ui.send_private`): старое сообщение слота
  удаляется, новое приходит с уведомлением.
- Сдача файла: `submitted_result` = имя файла (`document.file_name`), вложение
  пересылается руководителю; LLM-сверка по файлам не запускается.
- `/demo` (личка, скрытая): меню `☀️ Симулировать утро`, `⏰ Запустить чек-ин`,
  `🔄 Сбросить демо`. Команда назначает пользователя `manager`, сидит сценарий;
  `☀️` шлёт сводку без перезаливки данных, `🔄` перезаливает сид,
  `⏰` шлёт принудительные чек-ины по активным задачам этого руководителя.
- `parse_deadline(iso, text)` поправляет день по тексту («сегодня/завтра/послезавтра»,
  дни недели): qwen3:1.7b путает относительные даты.
- Сид (`demo.seed_demo`): идемпотентно перезаливает задачи с маркером
  `source_context="demo"`. Исполнители — фиктивные
  пользователи с `telegram_id` 910000001..4; задача «Доставка партии WB» назначена
  самому руководителю, чтобы демо-чек-ин приходил в его личку.
- Руководитель, у которого есть активная задача как у сотрудника, отвечает по ней
  в контуре сотрудника (`handlers/private.py`), но при открытом черновике или
  ожидании ответа руководителя (`message` / `rework` / `remind`) остаётся в контуре
  руководителя; ожидания сдачи/паузы/вопроса/переноса (`submit` / `blocker` /
  `question` / `extension`) ведут в контур сотрудника.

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
| `CONTEXT_DEBOUNCE_SECONDS` | пауза перед разбором склеенных сообщений (по умолчанию 10) |
| `CLASSIFIER_MIN_CONFIDENCE` | порог классификатора (0.5) |
| `CHECKIN_HOURS` | за сколько часов до дедлайна слать чек-ин (24) |
| `SCHEDULER_INTERVAL_SECONDS` | период сканирования задач планировщиком (300) |
| `MORNING_SUMMARY_HOUR` | час утренней сводки в `BOT_TIMEZONE` (9) |
| `WEBAPP_URL` | ссылка на Mini App для кнопки «Фокус-панель» (пусто — без кнопки) |
| `WEB_URL` | ссылка на веб-кабинет для кнопки «Открыть на сайте» и `/web` (если пусто — берётся `APP_URL`) |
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
- [x] Модели `User`, `TeamChat`, `Task`, `TaskProof`, `PendingAction`
- [x] Статусы `in_progress` → `blocked` (на паузе) → `pending_acceptance` → `done` + валидация переходов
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
- [x] LLM-классификатор реального поручения
- [x] Контекстная склейка сообщений (буфер TTL, реплай-уточнения)
- [x] Извлечение карточки задачи и `expected_result`
- [x] Поручения на себя (первое лицо) → исполнитель = автор
- [x] Анти-размытость: уточняющие вопросы руководителю
- [x] Превью-карточка с кнопками подтвердить/изменить/отменить
- [x] Анти-спам в группе: короткое уведомление, карточка — в личку
- [x] `/task [текст]` — принудительный разбор без классификатора (личка и группа)
- [x] Молчание на болтовню: без «Не вижу поручения», промежуточное сообщение удаляется
- [x] Алиасы из web (`user_aliases` + `users.telegram_id`) как триггер и резолв исполнителя
- [x] `ui.py`: слоты сообщений в личке (notice/menu — удалить+отправить, main/task/draft — заменить); в группе эфемерные ответы (`EphemeralMessageParameters`)
- [x] Реплай на вопрос-уточнение применяет ответ к своему черновику (`clarification_message_id`)
- [x] Групповые команды `/help`, `/task`, `/cancel` с эфемерным ответом; меню команд по scope: группа — эфемерные `/task /help /cancel`, личка — `/start /task /tasks /web /help /cancel`

### Этап 3. Сценарии исполнителя и закрытие петель (выполнено)
- [x] Базовая карточка нового поручения исполнителю в личку (расширить в Этапе 3)
- [x] APScheduler и проактивный чек-ин за 24 часа до дедлайна
- [x] Кнопки `Всё по плану` / `Пауза` / `Сдать результат`
- [x] Свободный ответ исполнителя текстом/голосом
- [x] Детектор «тихих препятствий» + `TaskProof` + `blocked` (на паузе)
- [x] Алерт руководителю с аудио-пруфом и быстрыми действиями
- [x] Контур приёмки: `pending_acceptance`, LLM-сверка, `Принять` / `На доработку`
- [x] Возврат на доработку с голосовой/текстовой правкой

### Этап 4. Утренняя сводка (выполнено)
- [x] Cron 09:00 по `MORNING_SUMMARY_HOUR`, рассылка руководителям с задачами
- [x] `send_morning_summary(manager_id)` для демо и ручного вызова
- [x] Блоки: препятствия, приёмки, дедлайны сегодня; лимит 4 на блок
- [x] Кнопки `mg:message` / `mg:resolve`, `task:accept` / `task:rework`
- [x] `[🎯 Фокус-панель]` при `WEBAPP_URL`, `[🎙 Запустить чек-ин]`

### Этап 5. Демо (выполнено)
- [x] Скрытая `/demo` с меню симуляции (утро, чек-ин, сброс)
- [x] Идемпотентный `demo.seed_demo` (4 задачи, пруф препятствия)
- [x] Имя файла в `submitted_result` + пересылка вложения руководителю

### Этап 6. Привязка Telegram↔web (выполнено)
- [x] Кнопка «Получить код» в личке и генерация одноразового 6-значного кода на 1 час
- [x] Запись кодов в `bot_telegram_link_codes` по контракту из раздела 9
- [x] Тесты генерации/срока/уникальности и приёмки кода web-частью
- [x] Групповые команды и эфемерные ответы; меню команд раздельно по scope
- [x] Спека «Сотрудник»: карточка (`✓ Принял в работу`, `❓ Задать вопрос`, `🕒 Запросить перенос`, `🌐 Открыть на сайте`), вопрос → ответ руководителя (`mg:answer`), перенос срока (`requested_deadline`/`request_reason`, `mg:ext_ok`/`mg:ext_no`, дифф срока), автосдача файлом/фото и текстом (`is_submission` в детекторе), выбор задачи при нескольких активных (контент в `bot_pending_contents`), `/tasks` с кнопками открытия карточки (`task:card`), `/web`, утренний план дня сотруднику (`plan`), `rework_note` для блока «Вернули на доработку»
- [x] Слияние классификатора и экстрактора в один LLM-вызов (`classify_and_extract`, fallback на два вызова), слот `link` для кода привязки (не затирается notice), STT-модель в образе, `av==16.1.0`
- [x] Слоты `notice:*` (удалить прошлое + отправить новое с уведомлением) для сводки/плана/чек-инов/карточек; автосправка в группе при добавлении бота; краткий `/help` по ролям; терминология «Сотрудник» в текстах
- [x] Ролевые ограничения: персональное меню команд Telegram по роли (`BotCommandScopeChat`, при старте для всех пользователей и при выборе роли), `/help` только своей роли, `/task` только руководителю, `/tasks` только сотруднику
