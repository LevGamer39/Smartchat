import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from app import config, summary
from app.database import session_scope
from app.handlers import private, tasks
from app.llm import AcceptanceCheck, BlockerVerdict, ExtensionVerdict, OllamaLLM
from app.models import PendingContent, Task, TaskProof, TaskStatus, UserRole
from app.services import create_task, upsert_user

DEADLINE = datetime.now(timezone.utc) + timedelta(hours=5)


class FakeBot:
    def __init__(self):
        self.sent = []
        self.edits = []
        self.deleted = []
        self.attachments = []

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
        self.attachments.append((chat_id, voice))

    async def send_photo(self, chat_id, photo):
        self.attachments.append((chat_id, photo))

    async def send_document(self, chat_id, document):
        self.attachments.append((chat_id, document))

    async def send_chat_action(self, chat_id, action):
        return None


class FakeLLM:
    def __init__(self, extension=None, blocker=None):
        self.extension = extension
        self.blocker = blocker or BlockerVerdict(has_blocker=False)

    async def detect_blocker(self, text):
        return self.blocker

    async def detect_extension(self, text, now_iso):
        if self.extension is None:
            return ExtensionVerdict(has_request=False)
        return self.extension

    async def check_acceptance(self, expected, submitted):
        return AcceptanceCheck(matches=True, confidence=0.9, summary="Ок")


def seed_task(title="Прайс", deadline=DEADLINE):
    with session_scope() as db:
        manager = upsert_user(
            db, telegram_id=5001, username="boss", full_name="Иван",
            role=UserRole.manager,
        )
        executor = upsert_user(db, telegram_id=5002, username="sasha", full_name="Саша")
        task = create_task(
            db,
            title=title,
            manager_id=manager.id,
            executor_id=executor.id,
            deadline=deadline,
            expected_result="PDF-прайс",
            source_context="Сделай прайс",
        )
        return manager.id, manager.telegram_id, executor.id, executor.telegram_id, task.id


def private_message(tg_id, text=None):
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


def test_ack_question_and_answer_flow(monkeypatch):
    monkeypatch.setattr(tasks, "llm", FakeLLM())
    manager_id, manager_tg, executor_id, executor_tg, task_id = seed_task()
    bot = FakeBot()

    callback, answers = make_callback(executor_tg, f"task:ack:{task_id}")
    asyncio.run(tasks.on_task_button(callback, bot))
    assert answers
    assert any(
        "Задача «Прайс» принята в работу" in m.text
        for m in bot.sent
        if m.chat_id == manager_tg
    )
    with session_scope() as db:
        assert db.query(TaskProof).count() == 1

    callback, answers = make_callback(executor_tg, f"task:question:{task_id}")
    asyncio.run(tasks.on_task_button(callback, bot))
    assert any("Какой вопрос" in m.text for m in bot.sent if m.chat_id == executor_tg)
    asyncio.run(
        tasks.on_executor_message(
            private_message(executor_tg, "Где взять закупочные цены?"),
            bot,
            executor_id,
        )
    )
    question = next(
        m for m in bot.sent if m.chat_id == manager_tg and "Вопрос от сотрудника" in m.text
    )
    datas = [b.callback_data for row in question.reply_markup.inline_keyboard for b in row]
    assert f"mg:answer:{task_id}" in datas
    assert any("Вопрос передал руководителю" in m.text for m in bot.sent)

    callback, answers = make_callback(manager_tg, f"mg:answer:{task_id}")
    asyncio.run(tasks.on_manager_alert(callback, bot))
    assert any("Что ответить сотруднику" in m.text for m in bot.sent)
    handled = asyncio.run(
        tasks.handle_manager_pending(
            private_message(manager_tg, "Цены в 1С, раздел закупки"),
            bot,
            manager_id,
            "Цены в 1С, раздел закупки",
        )
    )
    assert handled is True
    assert any(
        "Ответ руководителя" in m.text and "Цены в 1С" in m.text
        for m in bot.sent
        if m.chat_id == executor_tg
    )


def test_extension_request_approved_and_rejected(monkeypatch):
    new_deadline = datetime.now(timezone.utc) + timedelta(days=1, hours=1)
    fake = FakeLLM(
        extension=ExtensionVerdict(
            has_request=True,
            deadline_iso=new_deadline.isoformat(),
            reason="Жду цены от бухгалтерии",
            confidence=0.9,
        )
    )
    monkeypatch.setattr(tasks, "llm", fake)
    _, manager_tg, executor_id, executor_tg, task_id = seed_task()
    bot = FakeBot()

    callback, answers = make_callback(executor_tg, f"task:extension:{task_id}")
    asyncio.run(tasks.on_task_button(callback, bot))
    assert any("На какой срок перенести" in m.text for m in bot.sent)
    asyncio.run(
        tasks.on_executor_message(
            private_message(executor_tg, "Не успею, перенеси на завтра к 12:00"),
            bot,
            executor_id,
        )
    )
    request = next(
        m for m in bot.sent if m.chat_id == manager_tg and "Запрос переноса срока" in m.text
    )
    datas = [b.callback_data for row in request.reply_markup.inline_keyboard for b in row]
    assert f"mg:ext_ok:{task_id}" in datas and f"mg:ext_no:{task_id}" in datas
    with session_scope() as db:
        assert db.get(Task, task_id).requested_deadline is not None

    callback, answers = make_callback(manager_tg, f"mg:ext_ok:{task_id}")
    asyncio.run(tasks.on_manager_alert(callback, bot))
    with session_scope() as db:
        task = db.get(Task, task_id)
        assert task.deadline == new_deadline
        assert task.requested_deadline is None
    assert any(
        "Перенос согласован" in m.text and "→" in m.text
        for m in bot.sent
        if m.chat_id == executor_tg
    )

    # Повторный запрос — руководитель отклоняет.
    asyncio.run(
        tasks.on_executor_message(
            private_message(executor_tg, "Давай перенесём на завтра к 12:00"),
            bot,
            executor_id,
        )
    )
    callback, answers = make_callback(manager_tg, f"mg:ext_no:{task_id}")
    asyncio.run(tasks.on_manager_alert(callback, bot))
    with session_scope() as db:
        task = db.get(Task, task_id)
        assert task.deadline == new_deadline
        assert task.requested_deadline is None
    assert any(
        "отклонил перенос" in m.text
        for m in bot.sent
        if m.chat_id == executor_tg
    )


def test_direct_file_submit_and_multi_task_pick(monkeypatch):
    monkeypatch.setattr(tasks, "llm", FakeLLM())
    manager_id, manager_tg, executor_id, executor_tg, task_id = seed_task()
    bot = FakeBot()

    message = private_message(executor_tg)
    message.document = SimpleNamespace(file_id="doc-1", file_name="price.pdf")
    asyncio.run(tasks.on_executor_message(message, bot, executor_id))
    with session_scope() as db:
        task = db.get(Task, task_id)
        assert task.status == TaskStatus.pending_acceptance
        assert task.submitted_result == "price.pdf"
    assert any("сдал результат" in m.text for m in bot.sent if m.chat_id == manager_tg)

    # Вторая активная задача: выбор кнопкой, затем сдача фото.
    with session_scope() as db:
        manager = db.get(Task, task_id).manager
        second = create_task(
            db,
            title="Макет",
            manager_id=manager_id,
            executor_id=executor_id,
            deadline=DEADLINE,
            expected_result="PNG",
        )
        second_id = second.id
    photo_msg = private_message(executor_tg)
    photo_msg.photo = [SimpleNamespace(file_id="photo-1")]
    asyncio.run(tasks.on_executor_message(photo_msg, bot, executor_id))
    pick = next(
        m
        for m in bot.sent
        if m.chat_id == executor_tg and "несколько активных задач" in m.text
    )
    datas = [b.callback_data for row in pick.reply_markup.inline_keyboard for b in row]
    assert f"task:submit:{second_id}" in datas
    with session_scope() as db:
        assert db.get(Task, second_id).status == TaskStatus.in_progress
        assert db.query(PendingContent).count() == 1

    callback, answers = make_callback(executor_tg, f"task:submit:{second_id}")
    asyncio.run(tasks.on_task_button(callback, bot))
    with session_scope() as db:
        task = db.get(Task, second_id)
        assert task.status == TaskStatus.pending_acceptance
        assert task.submitted_result == "фото"
        assert db.query(PendingContent).count() == 0


def test_free_text_submission_is_detected(monkeypatch):
    monkeypatch.setattr(
        tasks,
        "llm",
        FakeLLM(blocker=BlockerVerdict(has_blocker=False, is_submission=True)),
    )
    _, manager_tg, executor_id, executor_tg, task_id = seed_task()
    bot = FakeBot()
    asyncio.run(
        tasks.on_executor_message(
            private_message(executor_tg, "Прайс готов, скинул PDF в чат"),
            bot,
            executor_id,
        )
    )
    with session_scope() as db:
        task = db.get(Task, task_id)
        assert task.status == TaskStatus.pending_acceptance
        assert task.submitted_result == "Прайс готов, скинул PDF в чат"
    assert any("сдал результат" in m.text for m in bot.sent if m.chat_id == manager_tg)


def test_tasks_and_web_commands(monkeypatch):
    _, _, executor_id, executor_tg, task_id = seed_task()
    bot = FakeBot()

    message = SimpleNamespace(
        chat=SimpleNamespace(id=executor_tg, type="private"),
        from_user=SimpleNamespace(id=executor_tg),
    )
    asyncio.run(private.cmd_tasks(message, bot))
    listing = next(
        m for m in bot.sent if "Мои активные задачи" in m.text and "Прайс" in m.text
    )
    datas = [b.callback_data for row in listing.reply_markup.inline_keyboard for b in row]
    assert f"task:card:{task_id}" in datas

    callback, answers = make_callback(executor_tg, f"task:card:{task_id}")
    asyncio.run(tasks.on_task_button(callback, bot))
    card = next(m for m in bot.sent if m.chat_id == executor_tg and "Карточка задачи" in m.text)
    card_datas = [b.callback_data for row in card.reply_markup.inline_keyboard for b in row]
    assert f"task:submit:{task_id}" in card_datas and f"task:ack:{task_id}" in card_datas

    monkeypatch.setattr(config, "WEB_URL", "https://smartchat.example")
    asyncio.run(private.cmd_web(message, bot))
    assert any("https://smartchat.example" in m.text for m in bot.sent)


def test_combined_classify_and_extract_parses_json():
    client = OllamaLLM(base_url="http://test", model="test")

    async def fake_chat(system, user, num_predict=512):
        assert "is_task" in system and "deadline_iso" in system
        return {
            "is_task": True,
            "is_self_task": False,
            "confidence": 0.9,
            "reason": "поручение",
            "title": "Прайс",
            "executor_username": "sasha",
            "deadline_iso": "2026-12-18T12:00:00+03:00",
            "expected_result": "PDF",
            "missing_fields": [],
        }

    client._chat_json = fake_chat
    classification, extraction = asyncio.run(
        client.classify_and_extract("сделай прайс", "", "2026-12-17T10:00:00+03:00")
    )
    assert classification.is_task is True
    assert extraction.title == "Прайс"
    assert extraction.executor_username == "sasha"
    assert extraction.expected_result == "PDF"


def test_executor_morning_plan(monkeypatch):
    now = datetime.now(timezone.utc)
    manager_id, manager_tg, executor_id, executor_tg, task_id = seed_task(
        title="Базовая", deadline=now + timedelta(days=10)
    )
    with session_scope() as db:
        rework = create_task(
            db,
            title="Прайс",
            manager_id=manager_id,
            executor_id=executor_id,
            deadline=now + timedelta(days=3),
            expected_result="PDF",
        )
        rework.rework_note = "Добавь логотип"
        create_task(
            db,
            title="Срочное",
            manager_id=manager_id,
            executor_id=executor_id,
            deadline=now + timedelta(hours=2),
            expected_result="Отчёт",
        )
        create_task(
            db,
            title="Дальнее",
            manager_id=manager_id,
            executor_id=executor_id,
            deadline=now + timedelta(days=5),
            expected_result="План",
        )

    plan = summary.collect_executor_plan(executor_id, now=now)
    assert [task.title for task, _ in plan.rework] == ["Прайс"]
    assert plan.rework[0][1] == "Добавь логотип"
    assert [task.title for task in plan.today] == ["Срочное"]
    assert [task.title for task in plan.work] == ["Дальнее", "Базовая"]

    text = summary.build_executor_plan_text(plan, now=now)
    assert "ПЛАН ДНЯ" in text
    assert "ВЕРНУЛИ НА ДОРАБОТКУ" in text
    assert "Добавь логотип" in text
    assert "ГОРИТ СЕГОДНЯ / ЗАВТРА" in text
    assert "В РАБОТЕ" in text

    bot = FakeBot()
    monkeypatch.setattr(summary, "_bot", bot)
    assert asyncio.run(summary.send_executor_plan(executor_id)) is True
    assert any(m.chat_id == executor_tg and "ПЛАН ДНЯ" in m.text for m in bot.sent)
