import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from app import scheduler as task_scheduler
from app.database import session_scope
from app.handlers import private, tasks
from app.llm import AcceptanceCheck, BlockerVerdict, LLMError
from app.models import PendingAction, Task, TaskProof, TaskStatus, UserRole
from app.services import (
    create_task,
    register_team_chat,
    set_pending_action,
    upsert_user,
)

DEADLINE = datetime.now(timezone.utc) + timedelta(hours=2)


class FakeBot:
    def __init__(self):
        self.sent = []
        self.edits = []
        self.voices = []
        self.deleted = []

    async def send_message(self, chat_id, text, reply_markup=None):
        self.sent.append(
            SimpleNamespace(chat_id=chat_id, text=text, reply_markup=reply_markup)
        )
        return SimpleNamespace(message_id=len(self.sent) + 100)

    async def edit_message_text(self, chat_id, message_id, text, reply_markup=None):
        self.edits.append(SimpleNamespace(chat_id=chat_id, text=text))

    async def delete_message(self, chat_id, message_id):
        self.deleted.append((chat_id, message_id))

    async def send_voice(self, chat_id, voice):
        self.voices.append((chat_id, voice))

    async def send_photo(self, chat_id, photo):
        self.voices.append((chat_id, photo))

    async def send_document(self, chat_id, document):
        self.voices.append((chat_id, document))

    async def send_chat_action(self, chat_id, action):
        return None


class FakeLLM:
    def __init__(self, blocker=None, acceptance=None):
        self.blocker = blocker
        self.acceptance = acceptance

    async def detect_blocker(self, text):
        return self.blocker or BlockerVerdict(has_blocker=False)

    async def check_acceptance(self, expected, submitted):
        return self.acceptance or AcceptanceCheck(matches=True)


def seed_task(deadline=DEADLINE):
    with session_scope() as db:
        manager = upsert_user(
            db,
            telegram_id=3001,
            username="boss",
            full_name="Иван",
            role=UserRole.manager,
        )
        executor = upsert_user(db, telegram_id=3002, username="sasha", full_name="Саша")
        chat = register_team_chat(
            db, chat_id=-3001, title="Команда", manager_id=manager.id
        )
        task = create_task(
            db,
            title="Прайс",
            manager_id=manager.id,
            executor_id=executor.id,
            deadline=deadline,
            expected_result="PDF-прайс со всеми позициями",
            team_chat_id=chat.id,
        )
        return (
            manager.id,
            manager.telegram_id,
            executor.id,
            executor.telegram_id,
            task.id,
        )


def private_message(tg_id, text):
    return SimpleNamespace(
        chat=SimpleNamespace(id=tg_id, type="private"),
        from_user=SimpleNamespace(id=tg_id, is_bot=False),
        text=text,
        caption=None,
        voice=None,
        audio=None,
        document=None,
        photo=None,
        message_id=1,
    )


def make_callback(tg_id, data):
    answers = []

    async def answer(*args, **kwargs):
        answers.append((args, kwargs))

    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=tg_id, is_bot=False),
        data=data,
        message=SimpleNamespace(
            chat=SimpleNamespace(id=tg_id, type="private"), message_id=50
        ),
        answer=answer,
    )
    return callback, answers


def test_checkin_sent_once_per_task():
    _, _, _, executor_tg, task_id = seed_task()
    bot = FakeBot()

    assert asyncio.run(task_scheduler.send_checkins(bot)) == 1
    message = next(m for m in bot.sent if m.chat_id == executor_tg)
    assert "Скоро дедлайн" in message.text
    assert message.reply_markup is not None
    with session_scope() as db:
        assert db.get(Task, task_id).checkin_sent_at is not None

    assert asyncio.run(task_scheduler.send_checkins(bot)) == 0


def test_free_text_blocker_marks_task_and_alerts_manager(monkeypatch):
    monkeypatch.setattr(
        tasks,
        "llm",
        FakeLLM(
            blocker=BlockerVerdict(
                has_blocker=True, reason="Ждёт доступ к CRM", confidence=0.9
            )
        ),
    )
    _, manager_tg, executor_id, executor_tg, task_id = seed_task()
    bot = FakeBot()

    asyncio.run(
        tasks.on_executor_message(
            private_message(executor_tg, "Жду доступ к CRM, без него никак"), bot, executor_id
        )
    )

    with session_scope() as db:
        assert db.get(Task, task_id).status == TaskStatus.blocked
        assert db.query(TaskProof).count() == 1
    alert = next(m for m in bot.sent if m.chat_id == manager_tg)
    assert "Препятствие" in alert.text
    assert alert.reply_markup is not None
    assert any("Похоже на препятствие" in m.text for m in bot.sent)


def test_submit_then_manager_accepts(monkeypatch):
    monkeypatch.setattr(
        tasks,
        "llm",
        FakeLLM(
            acceptance=AcceptanceCheck(
                matches=True, confidence=0.9, summary="Всё на месте"
            )
        ),
    )
    _, manager_tg, executor_id, executor_tg, task_id = seed_task()
    bot = FakeBot()

    with session_scope() as db:
        set_pending_action(db, user_id=executor_id, action="submit", task_id=task_id)
    asyncio.run(
        tasks.on_executor_message(private_message(executor_tg, "Прайс готов: ссылка"), bot, executor_id)
    )

    with session_scope() as db:
        task = db.get(Task, task_id)
        assert task.status == TaskStatus.pending_acceptance
        assert task.submitted_result == "Прайс готов: ссылка"
    card = next(m for m in bot.sent if m.chat_id == manager_tg)
    assert "сдал результат" in card.text
    assert "совпадает" in card.text

    callback, answers = make_callback(manager_tg, f"task:accept:{task_id}")
    asyncio.run(tasks.on_task_button(callback, bot))

    assert answers
    with session_scope() as db:
        assert db.get(Task, task_id).status == TaskStatus.done
    assert any("принял задачу" in m.text for m in bot.sent if m.chat_id == executor_tg)


def test_rework_returns_task_and_forwards_correction(monkeypatch):
    monkeypatch.setattr(tasks, "llm", FakeLLM())
    manager_id, manager_tg, executor_id, executor_tg, task_id = seed_task()
    bot = FakeBot()
    with session_scope() as db:
        set_pending_action(db, user_id=executor_id, action="submit", task_id=task_id)
    asyncio.run(
        tasks.on_executor_message(private_message(executor_tg, "Черновик готов"), bot, executor_id)
    )

    callback, answers = make_callback(manager_tg, f"task:rework:{task_id}")
    asyncio.run(tasks.on_task_button(callback, bot))
    assert answers
    with session_scope() as db:
        assert db.get(Task, task_id).status == TaskStatus.in_progress
        row = db.query(PendingAction).one()
        assert (row.action, row.task_id) == ("rework", task_id)

    handled = asyncio.run(
        tasks.handle_manager_pending(
            private_message(manager_tg, "Добавь логотип и цены"),
            bot,
            manager_id,
            "Добавь логотип и цены",
        )
    )
    assert handled is True
    assert any(
        "На доработку" in m.text for m in bot.sent if m.chat_id == executor_tg
    )


def test_remind_participant_from_blocker_alert(monkeypatch):
    monkeypatch.setattr(tasks, "llm", FakeLLM())
    manager_id, manager_tg, _, _, task_id = seed_task()
    with session_scope() as db:
        upsert_user(db, telegram_id=3003, username="petya", full_name="Петя")
    bot = FakeBot()

    callback, answers = make_callback(manager_tg, f"mg:remind:{task_id}")
    asyncio.run(tasks.on_manager_alert(callback, bot))
    assert answers
    assert any("Кому напомнить" in m.text for m in bot.sent)

    handled = asyncio.run(
        tasks.handle_manager_pending(
            private_message(manager_tg, "@petya посмотри задачу по прайсу"),
            bot,
            manager_id,
            "@petya посмотри задачу по прайсу",
        )
    )
    assert handled is True
    message = next(m for m in bot.sent if m.chat_id == 3003)
    assert "Напоминание" in message.text
    assert "@petya" not in message.text


def test_submit_survives_llm_failure(monkeypatch):
    class BrokenLLM:
        async def check_acceptance(self, expected, submitted):
            raise LLMError("Ollama недоступна")

    monkeypatch.setattr(tasks, "llm", BrokenLLM())
    _, manager_tg, executor_id, executor_tg, task_id = seed_task()
    bot = FakeBot()
    with session_scope() as db:
        set_pending_action(db, user_id=executor_id, action="submit", task_id=task_id)

    asyncio.run(
        tasks.on_executor_message(private_message(executor_tg, "Результат готов"), bot, executor_id)
    )

    with session_scope() as db:
        assert db.get(Task, task_id).status == TaskStatus.pending_acceptance
    card = next(m for m in bot.sent if m.chat_id == manager_tg)
    assert "Сверка не делалась" in card.text


def test_file_submission_forwards_attachment(monkeypatch):
    monkeypatch.setattr(tasks, "llm", FakeLLM())
    _, manager_tg, executor_id, executor_tg, task_id = seed_task()
    bot = FakeBot()
    with session_scope() as db:
        set_pending_action(db, user_id=executor_id, action="submit", task_id=task_id)

    message = private_message(executor_tg, None)
    message.document = SimpleNamespace(file_id="doc-1", file_name="wb_card_v2.fig")
    asyncio.run(tasks.on_executor_message(message, bot, executor_id))

    with session_scope() as db:
        task = db.get(Task, task_id)
        assert task.status == TaskStatus.pending_acceptance
        assert task.submitted_result == "wb_card_v2.fig"
        assert db.query(TaskProof).one().telegram_file_id == "doc-1"
    card = next(m for m in bot.sent if m.chat_id == manager_tg)
    assert "Сверка не делалась" in card.text
    assert (manager_tg, "doc-1") in bot.voices


def test_cancel_clears_pending_action():
    manager_id, manager_tg, _, _, task_id = seed_task()
    with session_scope() as db:
        set_pending_action(db, user_id=manager_id, action="message", task_id=task_id)

    answers = []

    async def answer(*args, **kwargs):
        answers.append(args)

    message = SimpleNamespace(
        chat=SimpleNamespace(id=manager_tg, type="private"),
        from_user=SimpleNamespace(id=manager_tg, is_bot=False),
        answer=answer,
    )
    asyncio.run(private.cmd_cancel(message))

    assert answers
    with session_scope() as db:
        assert db.query(PendingAction).count() == 0
