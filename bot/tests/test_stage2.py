import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app import pipeline
from app.database import session_scope
from app.handlers import drafts, group, private
from app.llm import Classification, Extraction, LLMError, _parse_json
from app.models import DraftStatus, Task, TaskStatus, UserRole
from app.services import create_draft, register_team_chat, upsert_user

DEADLINE = datetime.now(timezone.utc) + timedelta(days=1)
DEADLINE_ISO = DEADLINE.isoformat()


class FakeBot:
    def __init__(self):
        self.id = 999
        self.actions = []
        self.sent = []
        self.edits = []
        self.deleted = []

    async def send_chat_action(self, chat_id, action):
        self.actions.append((chat_id, action))

    async def send_message(
        self, chat_id, text, reply_markup=None, ephemeral_message_parameters=None
    ):
        self.sent.append(
            SimpleNamespace(
                chat_id=chat_id,
                text=text,
                reply_markup=reply_markup,
                ephemeral=ephemeral_message_parameters,
            )
        )
        return SimpleNamespace(message_id=len(self.sent) + 100)

    async def edit_message_text(self, chat_id, message_id, text, reply_markup=None):
        self.edits.append(
            SimpleNamespace(
                chat_id=chat_id,
                message_id=message_id,
                text=text,
                reply_markup=reply_markup,
            )
        )

    async def delete_message(self, chat_id, message_id):
        self.deleted.append((chat_id, message_id))

    async def get_chat_member(self, chat_id, user_id):
        return SimpleNamespace(status="administrator")


class FakeLLM:
    def __init__(self, classification, extractions):
        self.classification = classification
        self.extractions = list(extractions)
        self.classify_calls = 0
        self.extract_calls = 0

    async def classify(self, text, context=""):
        self.classify_calls += 1
        return self.classification

    async def extract(self, text, context, now_iso):
        self.extract_calls += 1
        return self.extractions.pop(0)


def make_tg_user(user_id, username, first_name="Имя", is_bot=False):
    return SimpleNamespace(
        id=user_id,
        username=username,
        first_name=first_name,
        last_name=None,
        is_bot=is_bot,
    )


def seed_group():
    with session_scope() as db:
        manager = upsert_user(
            db,
            telegram_id=1001,
            username="boss",
            full_name="Иван",
            role=UserRole.manager,
        )
        executor = upsert_user(
            db, telegram_id=1002, username="sasha", full_name="Саша"
        )
        chat = register_team_chat(
            db, chat_id=-1001, title="Команда", manager_id=manager.id
        )
        return manager.id, manager.telegram_id, executor.id, chat.id


def complete_extraction(**overrides):
    data = dict(
        title="Прайс",
        description="Сделать прайс на новые услуги",
        executor_username="sasha",
        deadline_iso=DEADLINE_ISO,
        expected_result="PDF-прайс со всеми позициями",
        confidence=0.9,
    )
    data.update(overrides)
    return Extraction(**data)


def test_llm_json_parser_accepts_fences_and_rejects_garbage():
    assert _parse_json('```json\n{"is_task": true}\n```') == {"is_task": True}
    assert _parse_json('Ответ: {"a": 1}') == {"a": 1}
    with pytest.raises(LLMError):
        _parse_json("не json")


def test_trigger_detection():
    assert pipeline.has_trigger("@smart_bot сделай прайс")
    assert pipeline.has_trigger("Саша, подготовь отчёт")
    assert pipeline.has_trigger("задача на завтра")
    assert pipeline.has_trigger("срок до 16:00")
    assert pipeline.has_trigger("привет, как дела?") is False
    assert pipeline.has_trigger("", reply_to_bot=True)
    assert pipeline.has_trigger("Саша логист, глянь отчёт", aliases=("Саша логист",))
    assert pipeline.has_trigger("привет, как дела?", aliases=("Саша логист",)) is False


def test_process_text_creates_pending_draft_and_group_notice(monkeypatch):
    manager_id, manager_tg, executor_id, team_chat_id = seed_group()
    fake = FakeLLM(
        Classification(is_task=True, is_self_task=False, confidence=0.9),
        [complete_extraction()],
    )
    monkeypatch.setattr(pipeline, "llm", fake)
    bot = FakeBot()

    result = asyncio.run(
        pipeline.process_text(
            bot,
            manager_id=manager_id,
            text="@sasha сделай прайс до завтра 16:00",
            source_chat_id=-1001,
            source_message_id=10,
            source_context="@sasha сделай прайс до завтра 16:00",
            team_chat_id=team_chat_id,
            group_chat_id=-1001,
        )
    )

    assert result == "preview"
    with session_scope() as db:
        draft = db.query(pipeline.TaskDraft).one()
        assert draft.status == DraftStatus.pending_confirmation
        assert draft.executor_id == executor_id
        assert draft.deadline is not None
        assert db.query(Task).count() == 0

    manager_msg = next(m for m in bot.sent if m.chat_id == manager_tg)
    assert "Проверьте поручение" in manager_msg.text
    assert manager_msg.reply_markup is not None
    group_msg = next(m for m in bot.sent if m.chat_id == -1001)
    assert "Поймал задачу" in group_msg.text
    assert group_msg.ephemeral.receiver_user_id == manager_tg


def test_missing_fields_ask_then_clarification_completes(monkeypatch):
    manager_id, manager_tg, _, team_chat_id = seed_group()
    fake = FakeLLM(
        Classification(is_task=True, is_self_task=False, confidence=0.9),
        [
            Extraction(title="Прайс", confidence=0.5),
            complete_extraction(),
        ],
    )
    monkeypatch.setattr(pipeline, "llm", fake)
    bot = FakeBot()

    result = asyncio.run(
        pipeline.process_text(
            bot,
            manager_id=manager_id,
            text="Сделай прайс, детали позже",
            source_chat_id=-1001,
            source_message_id=11,
            source_context="Сделай прайс, детали позже",
            team_chat_id=team_chat_id,
            group_chat_id=-1001,
        )
    )
    assert result == "clarify"
    with session_scope() as db:
        draft = db.query(pipeline.TaskDraft).one()
        assert draft.status == DraftStatus.needs_clarification
        assert set(draft.missing_fields) == {"executor", "deadline", "expected_result"}
        draft_id = draft.id

    question = next(m for m in bot.sent if m.chat_id == manager_tg)
    assert "Нужно уточнить" in question.text

    result = asyncio.run(
        pipeline.apply_clarification(
            bot,
            draft_id,
            "Саша @sasha, до завтра 16:00, нужен PDF-прайс со всеми позициями",
        )
    )
    assert result == "preview"
    with session_scope() as db:
        draft = db.get(pipeline.TaskDraft, draft_id)
        assert draft.status == DraftStatus.pending_confirmation
        assert draft.missing_fields == []
        assert draft.expected_result == "PDF-прайс со всеми позициями"


def test_personal_promise_goes_to_own_contour(monkeypatch):
    manager_id, manager_tg, _, _ = seed_group()
    fake = FakeLLM(
        Classification(is_task=True, is_self_task=True, confidence=0.9),
        [
            Extraction(
                title="Скинуть договор",
                deadline_iso=DEADLINE_ISO,
                expected_result="Договор отправлен",
            )
        ],
    )
    monkeypatch.setattr(pipeline, "llm", fake)
    bot = FakeBot()

    result = asyncio.run(
        pipeline.process_text(
            bot,
            manager_id=manager_id,
            text="Я сам скину договор завтра",
            source_chat_id=-1001,
            source_message_id=12,
            source_context="Я сам скину договор завтра",
        )
    )
    assert result == "preview"
    with session_scope() as db:
        draft = db.query(pipeline.TaskDraft).one()
        assert draft.manager_id == manager_id
        assert draft.executor_id == manager_id
        assert draft.status == DraftStatus.pending_confirmation
        assert db.query(Task).count() == 0
    assert any("Проверьте поручение" in m.text for m in bot.sent)


def test_chatter_ignored_in_private(monkeypatch):
    manager_id, manager_tg, _, _ = seed_group()
    fake = FakeLLM(
        Classification(is_task=False, is_self_task=False, confidence=0.2),
        [],
    )
    monkeypatch.setattr(pipeline, "llm", fake)
    bot = FakeBot()

    result = asyncio.run(
        pipeline.process_text(
            bot,
            manager_id=manager_id,
            text="Вчера была задача посмотреть сериал",
            source_chat_id=manager_tg,
            source_message_id=13,
            private=True,
        )
    )
    assert result == "ignored"
    assert not any("Не вижу конкретного поручения" in m.text for m in bot.sent)
    assert not any(m.chat_id == manager_tg for m in bot.sent)
    with session_scope() as db:
        assert db.query(pipeline.TaskDraft).count() == 0


def test_confirm_callback_creates_task_and_notifies_executor(monkeypatch):
    manager_id, manager_tg, executor_id, team_chat_id = seed_group()
    fake = FakeLLM(
        Classification(is_task=True, is_self_task=False, confidence=0.9),
        [complete_extraction()],
    )
    monkeypatch.setattr(pipeline, "llm", fake)
    bot = FakeBot()
    asyncio.run(
        pipeline.process_text(
            bot,
            manager_id=manager_id,
            text="@sasha сделай прайс",
            source_chat_id=-1001,
            source_message_id=14,
            source_context="@sasha сделай прайс",
            team_chat_id=team_chat_id,
            group_chat_id=-1001,
        )
    )
    with session_scope() as db:
        draft_id = db.query(pipeline.TaskDraft).one().id

    answers = []

    async def answer(*args, **kwargs):
        answers.append((args, kwargs))

    callback = SimpleNamespace(
        from_user=make_tg_user(manager_tg, "boss"),
        data=f"draft:confirm:{draft_id}",
        message=SimpleNamespace(
            chat=SimpleNamespace(id=manager_tg),
            message_id=200,
        ),
        answer=answer,
    )
    asyncio.run(drafts.on_draft_action(callback, bot))

    assert answers
    with session_scope() as db:
        task = db.query(Task).one()
        assert task.status == TaskStatus.in_progress
        assert task.executor_id == executor_id
        assert db.get(pipeline.TaskDraft, draft_id).status == DraftStatus.confirmed
    assert any("Вам поставили задачу" in m.text for m in bot.sent)
    assert any("Задача создана" in e.text for e in bot.edits)


def test_cancel_callback_cancels_draft(monkeypatch):
    manager_id, manager_tg, _, team_chat_id = seed_group()
    fake = FakeLLM(
        Classification(is_task=True, is_self_task=False, confidence=0.9),
        [complete_extraction()],
    )
    monkeypatch.setattr(pipeline, "llm", fake)
    bot = FakeBot()
    asyncio.run(
        pipeline.process_text(
            bot,
            manager_id=manager_id,
            text="@sasha сделай прайс",
            source_chat_id=-1001,
            source_message_id=15,
            source_context="@sasha сделай прайс",
            team_chat_id=team_chat_id,
            group_chat_id=-1001,
        )
    )
    with session_scope() as db:
        draft_id = db.query(pipeline.TaskDraft).one().id

    async def answer(*args, **kwargs):
        return None

    callback = SimpleNamespace(
        from_user=make_tg_user(manager_tg, "boss"),
        data=f"draft:cancel:{draft_id}",
        message=SimpleNamespace(
            chat=SimpleNamespace(id=manager_tg),
            message_id=201,
        ),
        answer=answer,
    )
    asyncio.run(drafts.on_draft_action(callback, bot))
    with session_scope() as db:
        assert db.get(pipeline.TaskDraft, draft_id).status == DraftStatus.cancelled
        assert db.query(Task).count() == 0


def test_edit_callback_returns_draft_to_clarification(monkeypatch):
    manager_id, manager_tg, _, team_chat_id = seed_group()
    fake = FakeLLM(
        Classification(is_task=True, is_self_task=False, confidence=0.9),
        [complete_extraction()],
    )
    monkeypatch.setattr(pipeline, "llm", fake)
    bot = FakeBot()
    asyncio.run(
        pipeline.process_text(
            bot,
            manager_id=manager_id,
            text="@sasha сделай прайс",
            source_chat_id=-1001,
            source_message_id=17,
            source_context="@sasha сделай прайс",
            team_chat_id=team_chat_id,
            group_chat_id=-1001,
        )
    )
    with session_scope() as db:
        draft_id = db.query(pipeline.TaskDraft).one().id

    async def answer(*args, **kwargs):
        return None

    callback = SimpleNamespace(
        from_user=make_tg_user(manager_tg, "boss"),
        data=f"draft:edit:{draft_id}",
        message=SimpleNamespace(
            chat=SimpleNamespace(id=manager_tg),
            message_id=202,
        ),
        answer=answer,
    )
    asyncio.run(drafts.on_draft_action(callback, bot))
    with session_scope() as db:
        assert db.get(pipeline.TaskDraft, draft_id).status == DraftStatus.needs_clarification
    assert any("Что изменить" in e.text for e in bot.edits)


def test_private_handler_buffers_and_flushes(monkeypatch):
    manager_id, manager_tg, _, _ = seed_group()
    fake = FakeLLM(
        Classification(is_task=True, is_self_task=False, confidence=0.9),
        [complete_extraction()],
    )
    monkeypatch.setattr(pipeline, "llm", fake)
    scheduled = []
    monkeypatch.setattr(
        pipeline, "schedule_flush", lambda key, factory: scheduled.append(factory)
    )
    bot = FakeBot()
    message = SimpleNamespace(
        chat=SimpleNamespace(id=manager_tg, type="private"),
        from_user=make_tg_user(manager_tg, "boss"),
        text="Сделай прайс @sasha до завтра 16:00",
        caption=None,
        voice=None,
        audio=None,
        message_id=16,
    )

    asyncio.run(private.on_private_message(message, bot))
    assert scheduled
    assert pipeline.buffer.is_active((manager_tg, manager_tg))

    asyncio.run(scheduled[0]())
    with session_scope() as db:
        draft = db.query(pipeline.TaskDraft).one()
        assert draft.status == DraftStatus.pending_confirmation
    assert any("Карточка отправлена" in e.text for e in bot.edits)


def test_group_handler_only_buffers_triggered_messages(monkeypatch):
    manager_id, manager_tg, _, team_chat_id = seed_group()
    scheduled = []
    monkeypatch.setattr(
        pipeline, "schedule_flush", lambda key, factory: scheduled.append(factory)
    )
    bot = FakeBot()
    author = make_tg_user(2001, "sasha")

    plain = SimpleNamespace(
        chat=SimpleNamespace(id=-1001, type="supergroup"),
        from_user=author,
        text="Всем привет, как дела",
        caption=None,
        reply_to_message=None,
        voice=None,
        audio=None,
        message_id=20,
    )
    asyncio.run(group.on_group_message(plain, bot))
    assert not scheduled

    triggered = SimpleNamespace(
        chat=SimpleNamespace(id=-1001, type="supergroup"),
        from_user=author,
        text="@boss сделай прайс до завтра",
        caption=None,
        reply_to_message=None,
        voice=None,
        audio=None,
        message_id=21,
    )
    asyncio.run(group.on_group_message(triggered, bot))
    assert scheduled
    assert pipeline.buffer.is_active((-1001, author.id))


def test_parse_deadline_fixes_relative_days_from_text():
    from datetime import timedelta
    from zoneinfo import ZoneInfo

    from app import config

    tz = ZoneInfo(config.BOT_TIMEZONE)
    today = datetime.now(tz).date()
    tomorrow = today + timedelta(days=1)
    after_tomorrow = today + timedelta(days=2)

    parsed = pipeline.parse_deadline(
        f"{today.isoformat()}T16:00:00+03:00", "Саша, сделай прайс до завтра 16:00"
    )
    assert parsed.date() == tomorrow
    assert parsed.astimezone(tz).strftime("%H:%M") == "16:00"

    parsed = pipeline.parse_deadline(
        f"{after_tomorrow.isoformat()}T18:00:00+03:00", "сделай сегодня до 18:00"
    )
    assert parsed.date() == today

    parsed = pipeline.parse_deadline(
        f"{(today - timedelta(days=1)).isoformat()}T12:00:00+03:00",
        "сделай послезавтра",
    )
    assert parsed.date() == after_tomorrow

    friday = today + timedelta(days=(4 - today.weekday()) % 7)
    parsed = pipeline.parse_deadline("2026-05-15T23:59:00+03:00", "доставь до пятницы")
    assert parsed.date() == friday
    assert parsed.astimezone(tz).strftime("%H:%M") == "23:59"

    unchanged = pipeline.parse_deadline(
        f"{tomorrow.isoformat()}T16:00:00+03:00", "сделай до 16:00"
    )
    assert unchanged.date() == tomorrow


def test_pipeline_corrects_llm_past_deadline(monkeypatch):
    from datetime import timedelta
    from zoneinfo import ZoneInfo

    from app import config

    manager_id, manager_tg, _, team_chat_id = seed_group()
    tz = ZoneInfo(config.BOT_TIMEZONE)
    today = datetime.now(tz).date()
    wrong = f"{(today - timedelta(days=2)).isoformat()}T16:00:00+03:00"
    fake = FakeLLM(
        Classification(is_task=True, is_self_task=False, confidence=0.9),
        [complete_extraction(deadline_iso=wrong)],
    )
    monkeypatch.setattr(pipeline, "llm", fake)
    result = asyncio.run(
        pipeline.process_text(
            FakeBot(),
            manager_id=manager_id,
            text="Саша @sasha, сделай прайс до завтра 16:00",
            source_chat_id=manager_tg,
            source_message_id=99,
            private=True,
        )
    )
    assert result == "preview"
    with session_scope() as db:
        draft = db.query(pipeline.TaskDraft).one()
        local = draft.deadline.astimezone(tz)
        assert local.date() == today + timedelta(days=1)
        assert local.strftime("%H:%M") == "16:00"
        assert draft.team_chat_id is None


def test_task_command_forces_parsing_without_classifier(monkeypatch):
    manager_id, manager_tg, executor_id, _ = seed_group()
    fake = FakeLLM(
        Classification(is_task=False, is_self_task=False, confidence=0.1),
        [complete_extraction()],
    )
    monkeypatch.setattr(pipeline, "llm", fake)
    bot = FakeBot()
    message = SimpleNamespace(
        chat=SimpleNamespace(id=manager_tg, type="private"),
        from_user=make_tg_user(manager_tg, "boss"),
        text="/task @sasha сделай прайс до завтра 16:00",
        reply_to_message=None,
        message_id=50,
    )
    asyncio.run(private.cmd_task(message, bot))
    assert fake.classify_calls == 0
    assert fake.extract_calls == 1
    with session_scope() as db:
        draft = db.query(pipeline.TaskDraft).one()
        assert draft.status == DraftStatus.pending_confirmation
        assert draft.executor_id == executor_id
    assert any("Проверьте поручение" in m.text for m in bot.sent)


def test_task_command_without_text_asks_for_text():
    with session_scope() as db:
        upsert_user(
            db, telegram_id=1, username="boss", full_name="Босс",
            role=UserRole.manager,
        )
    bot = FakeBot()
    message = SimpleNamespace(
        chat=SimpleNamespace(id=1, type="private"),
        from_user=make_tg_user(1, "boss"),
        text="/task",
        reply_to_message=None,
        message_id=51,
    )
    asked = []

    async def answer(*args, **kwargs):
        asked.append(args or kwargs)

    message.answer = answer
    asyncio.run(private.cmd_task(message, bot))
    assert asked


def test_group_reply_to_clarification_applies_to_draft(monkeypatch):
    manager_id, manager_tg, executor_id, team_chat_id = seed_group()
    with session_scope() as db:
        draft = create_draft(
            db,
            manager_id=manager_id,
            title="Прайс",
            description=None,
            deadline=None,
            expected_result=None,
            source_context="Сделай прайс",
            status=DraftStatus.needs_clarification,
        )
        draft.clarification_message_id = 777
        draft_id = draft.id
    fake = FakeLLM(
        Classification(is_task=False, is_self_task=False, confidence=0.1),
        [complete_extraction()],
    )
    monkeypatch.setattr(pipeline, "llm", fake)
    bot = FakeBot()
    message = SimpleNamespace(
        chat=SimpleNamespace(id=-1001, type="supergroup"),
        from_user=make_tg_user(manager_tg, "boss"),
        text="@sasha",
        caption=None,
        voice=None,
        audio=None,
        message_id=30,
        reply_to_message=SimpleNamespace(
            message_id=777,
            from_user=SimpleNamespace(is_bot=True),
            text="❓ Нужно уточнить",
        ),
    )
    asyncio.run(group.on_group_message(message, bot))
    with session_scope() as db:
        draft = db.get(pipeline.TaskDraft, draft_id)
        assert draft.status == DraftStatus.pending_confirmation
        assert draft.executor_id == executor_id
    assert any("Проверьте поручение" in m.text for m in bot.sent)
