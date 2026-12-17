import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.database import session_scope
from app.handlers import group, start
from app.keyboards import role_keyboard, telegram_link_keyboard
from app.middlewares import MemberSyncMiddleware
from app.models import ProofKind, TaskStatus, TelegramLinkCode, UserRole
from app.services import (
    TaskTransitionError,
    add_task_proof,
    create_task,
    create_telegram_link_code,
    get_team_chat,
    get_user_by_telegram_id,
    get_user_by_username,
    register_team_chat,
    telegram_full_name,
    transition_task,
    upsert_user,
)

DEADLINE = datetime.now(timezone.utc) + timedelta(days=1)


def test_task_card_lifecycle_and_related_models(session):
    manager = upsert_user(
        session, telegram_id=1, username="Boss", full_name="Иван", role=UserRole.manager
    )
    executor = upsert_user(session, telegram_id=2, username="sasha", full_name="Саша")
    chat = register_team_chat(session, chat_id=-1001, title="Работа", manager_id=manager.id)

    task = create_task(
        session,
        title="Прайс",
        description="Сделать прайс на новые услуги",
        manager_id=manager.id,
        executor_id=executor.id,
        team_chat_id=chat.id,
        deadline=DEADLINE,
        expected_result="PDF-прайс со всеми позициями",
        source_chat_id=-1001,
        source_message_id=42,
        source_context="@sasha сделай прайс до завтра 16:00",
    )
    assert task.status == TaskStatus.in_progress
    assert task.manager_id == manager.id
    assert task.executor_id == executor.id
    assert task.expected_result == "PDF-прайс со всеми позициями"
    assert task.submitted_result is None

    proof = add_task_proof(
        session,
        task_id=task.id,
        author_id=executor.id,
        kind=ProofKind.audio,
        text_content="Жду доступ к папке",
        telegram_file_id="voice-file-id",
        telegram_message_id=77,
    )
    assert task.proofs == [proof]
    assert proof.kind == ProofKind.audio

    transition_task(session, task, TaskStatus.blocked)
    transition_task(session, task, TaskStatus.pending_acceptance)
    task.submitted_result = "Прайс.pdf"
    transition_task(session, task, TaskStatus.done)
    assert task.status == TaskStatus.done

    with pytest.raises(TaskTransitionError):
        transition_task(session, task, TaskStatus.in_progress)


def test_upsert_preserves_roles_and_resolves_username_case_insensitive(session):
    manager = upsert_user(
        session, telegram_id=10, username="Boss", full_name="Иван", role=UserRole.manager
    )
    synced = upsert_user(
        session,
        telegram_id=10,
        username="boss",
        full_name="Иван Петров",
        default_role=UserRole.executor,
    )
    assert synced.id == manager.id
    assert synced.role == UserRole.manager
    assert synced.username == "boss"
    assert synced.full_name == "Иван Петров"

    found = get_user_by_username(session, "@BOSS")
    assert found is not None and found.telegram_id == 10
    assert get_user_by_username(session, "@nobody") is None


def test_register_team_chat_updates_existing(session):
    manager = upsert_user(session, telegram_id=1, full_name="Иван", role=UserRole.manager)
    chat = register_team_chat(session, chat_id=-100, title="Old", manager_id=manager.id)
    same = register_team_chat(session, chat_id=-100, title="New", manager_id=manager.id)
    assert same.id == chat.id
    assert get_team_chat(session, -100).title == "New"


def test_telegram_full_name_variants():
    user = SimpleNamespace(first_name="Анна", last_name="Смирнова", username="anna", id=5)
    assert telegram_full_name(user) == "Анна Смирнова"
    no_last = SimpleNamespace(first_name="Анна", last_name=None, username="anna", id=5)
    assert telegram_full_name(no_last) == "Анна"
    only_username = SimpleNamespace(first_name="", last_name=None, username="anna", id=5)
    assert telegram_full_name(only_username) == "anna"


class FakeBot:
    def __init__(self):
        self.actions = []
        self.sent = []
        self.edits = []
        self.deleted = []
        self.markups = []
        self._next_id = 100

    async def send_chat_action(self, chat_id, action):
        self.actions.append((chat_id, action))

    async def send_message(self, chat_id, text, reply_markup=None):
        self.sent.append((chat_id, text))
        self.markups.append(reply_markup)
        self._next_id += 1
        return SimpleNamespace(message_id=self._next_id)

    async def edit_message_text(self, **kwargs):
        self.edits.append(kwargs)

    async def delete_message(self, chat_id, message_id):
        self.deleted.append((chat_id, message_id))


def make_tg_user(user_id, username="user", first_name="Имя", last_name=None, is_bot=False):
    return SimpleNamespace(
        id=user_id,
        username=username,
        first_name=first_name,
        last_name=last_name,
        is_bot=is_bot,
    )


def test_start_onboarding_and_role_selection():
    bot = FakeBot()
    tg_user = make_tg_user(501, username="boss", first_name="Иван")
    message = SimpleNamespace(
        chat=SimpleNamespace(id=501, type="private"),
        from_user=tg_user,
    )
    asyncio.run(start.cmd_start(message, bot))

    assert bot.sent[-1][0] == 501
    assert bot.sent[-1][1] == start.ONBOARDING_TEXT
    assert bot.markups[-1] == role_keyboard()
    with session_scope() as db:
        assert get_user_by_telegram_id(db, 501) is None

    callback = SimpleNamespace(
        from_user=tg_user,
        message=SimpleNamespace(
            chat=SimpleNamespace(id=501, type="private"),
            message_id=100,
        ),
        data="role:manager",
        answer_called=False,
    )

    async def answer(*args, **kwargs):
        callback.answer_called = True

    callback.answer = answer
    asyncio.run(start.choose_role(callback, bot))

    assert callback.answer_called
    with session_scope() as db:
        saved = get_user_by_telegram_id(db, 501)
        assert saved is not None
        assert saved.role == UserRole.manager
        assert "Руководитель" in bot.edits[-1]["text"]


def test_choose_role_rejects_unknown_role():
    bot = FakeBot()
    tg_user = make_tg_user(502)
    callback = SimpleNamespace(
        from_user=tg_user,
        message=SimpleNamespace(
            chat=SimpleNamespace(id=502, type="private"), message_id=1
        ),
        data="role:admin",
    )
    answers = []

    async def answer(*args, **kwargs):
        answers.append(kwargs)

    callback.answer = answer
    asyncio.run(start.choose_role(callback, bot))
    assert answers and answers[0].get("show_alert") is True
    assert not bot.edits


def test_create_telegram_link_code_leading_zero_and_ttl(session, monkeypatch):
    now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    monkeypatch.setattr("app.services.secrets.randbelow", lambda n: 42)
    link = create_telegram_link_code(session, telegram_id=555, now=now)
    assert link.code == "000042"
    assert link.telegram_id == 555
    assert link.expires_at == now + timedelta(hours=1)
    assert link.created_at == now
    assert link.used_at is None


def test_create_telegram_link_code_retries_collision(session, monkeypatch):
    now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    session.add(
        TelegramLinkCode(
            code="000001",
            telegram_id=1,
            expires_at=now + timedelta(hours=1),
        )
    )
    session.flush()
    values = iter([1, 1, 2])
    monkeypatch.setattr("app.services.secrets.randbelow", lambda n: next(values))
    link = create_telegram_link_code(session, telegram_id=2, now=now)
    assert link.code == "000002"


def test_telegram_link_code_callback_and_text(monkeypatch):
    values = iter([7, 8])
    monkeypatch.setattr("app.services.secrets.randbelow", lambda n: next(values))
    bot = FakeBot()
    tg_user = make_tg_user(503)
    answers = []

    async def answer(*args, **kwargs):
        answers.append((args, kwargs))

    callback = SimpleNamespace(
        from_user=tg_user,
        message=SimpleNamespace(
            chat=SimpleNamespace(id=503, type="private"), message_id=1
        ),
        data="tg_link:code",
        answer=answer,
    )
    asyncio.run(start.on_telegram_link_code(callback, bot))

    assert answers and answers[0][0] == ("Код готов",)
    chat_id, text = bot.sent[-1]
    assert chat_id == 503
    assert "000007" in text and "1 час" in text
    with session_scope() as db:
        row = db.query(TelegramLinkCode).filter_by(telegram_id=503).one()
        assert row.code == "000007" and row.used_at is None

    message = SimpleNamespace(
        chat=SimpleNamespace(id=504, type="private"),
        from_user=make_tg_user(504),
    )
    asyncio.run(start.on_telegram_link_text(message, bot))
    assert bot.sent[-1][0] == 504
    assert "000008" in bot.sent[-1][1]


def test_telegram_link_code_rejected_in_group():
    bot = FakeBot()
    answers = []

    async def answer(*args, **kwargs):
        answers.append((args, kwargs))

    callback = SimpleNamespace(
        from_user=make_tg_user(505),
        message=SimpleNamespace(chat=SimpleNamespace(id=-1001, type="group")),
        data="tg_link:code",
        answer=answer,
    )
    asyncio.run(start.on_telegram_link_code(callback, bot))
    assert answers and answers[0][1].get("show_alert") is True
    assert not bot.sent
    with session_scope() as db:
        assert db.query(TelegramLinkCode).count() == 0


def test_help_has_telegram_link_button():
    markup = telegram_link_keyboard()
    datas = [b.callback_data for row in markup.inline_keyboard for b in row]
    assert datas == ["tg_link:code"]


def test_ui_slots_delete_notices_and_edit_main():
    from app import ui

    bot = FakeBot()

    async def run():
        await ui.send_private(bot, 900, "уведомление 1", slot="notice")
        await ui.send_private(bot, 900, "уведомление 2", slot="notice")
        assert len(bot.deleted) == 1
        assert bot.sent[-1][1] == "уведомление 2"
        await ui.send_private(bot, 900, "основное 1", slot="main")
        await ui.send_private(bot, 900, "основное 2", slot="main")
        assert bot.edits[-1]["text"] == "основное 2"
        await ui.send_private(bot, 900, "меню 1", slot="menu")
        await ui.send_private(bot, 900, "меню 2", slot="menu")
        assert len([d for d in bot.deleted if d[0] == 900]) == 2

    asyncio.run(run())


def test_alias_resolution_maps_alias_to_bot_user(session, monkeypatch):
    from app import pipeline
    from app.services import find_users_by_alias

    manager = upsert_user(
        session, telegram_id=100, username="boss", full_name="Иван", role=UserRole.manager
    )
    executor = upsert_user(session, telegram_id=101, username="sasha", full_name="Саша")
    monkeypatch.setattr(
        "app.services.get_user_aliases", lambda s: [("Саша логист", 101)]
    )
    found = find_users_by_alias(session, "Саша логист, глянь прайс")
    assert [u.id for u in found] == [executor.id]
    assert find_users_by_alias(session, "Сашенька, привет") == []

    monkeypatch.setattr(
        pipeline, "find_users_by_alias", lambda s, t: [executor]
    )
    from app.llm import Extraction

    resolved = pipeline._resolve_executor(
        session, Extraction(title="Прайс"), "Саша логист, глянь прайс"
    )
    assert resolved is not None and resolved.id == executor.id
    assert manager.id != resolved.id


class _BotStub:
    def __init__(self):
        self.sent = []

    async def send_message(self, chat_id, text, reply_markup=None):
        self.sent.append((chat_id, text))
        return SimpleNamespace(message_id=1)


def test_group_add_registers_chat_and_manager():
    inviter = make_tg_user(600, username="Boss", first_name="Иван")
    event = SimpleNamespace(
        chat=SimpleNamespace(id=-100500, type="supergroup", title="Команда"),
        from_user=inviter,
        new_chat_member=SimpleNamespace(status="administrator"),
    )
    bot = _BotStub()
    asyncio.run(group.on_my_chat_member(event, bot))

    assert bot.sent and bot.sent[0][0] == -100500
    assert "Команды в группе" in bot.sent[0][1]
    with session_scope() as db:
        manager = get_user_by_telegram_id(db, 600)
        assert manager is not None and manager.role == UserRole.manager
        chat = get_team_chat(db, -100500)
        assert chat is not None and chat.manager_id == manager.id
        assert chat.title == "Команда"


def test_group_removal_does_not_register_chat():
    inviter = make_tg_user(601, username="Boss")
    event = SimpleNamespace(
        chat=SimpleNamespace(id=-100600, type="group", title="Чат"),
        from_user=inviter,
        new_chat_member=SimpleNamespace(status="left"),
    )
    bot = _BotStub()
    asyncio.run(group.on_my_chat_member(event, bot))
    assert not bot.sent
    with session_scope() as db:
        assert get_team_chat(db, -100600) is None


def test_member_sync_middleware_registers_only_known_group_members():
    handler_calls = []

    async def handler(event, data):
        handler_calls.append(event)

    mw = MemberSyncMiddleware()
    member = make_tg_user(700, username="sasha", first_name="Саша")

    unknown_chat_event = SimpleNamespace(
        chat=SimpleNamespace(id=-200, type="group"), from_user=member
    )
    asyncio.run(mw(handler, unknown_chat_event, {}))
    with session_scope() as db:
        assert get_user_by_telegram_id(db, 700) is None

    with session_scope() as db:
        manager = upsert_user(session=db, telegram_id=701, full_name="Босс", role=UserRole.manager)
        register_team_chat(db, chat_id=-201, title="Команда", manager_id=manager.id)

    known_chat_event = SimpleNamespace(
        chat=SimpleNamespace(id=-201, type="group"), from_user=member
    )
    asyncio.run(mw(handler, known_chat_event, {}))
    with session_scope() as db:
        synced = get_user_by_telegram_id(db, 700)
        assert synced is not None
        assert synced.role == UserRole.executor
        assert synced.username == "sasha"

    bot_event = SimpleNamespace(
        chat=SimpleNamespace(id=-201, type="group"),
        from_user=make_tg_user(702, username="bot", is_bot=True),
    )
    asyncio.run(mw(handler, bot_event, {}))
    assert len(handler_calls) == 3
    assert isinstance(member, object)
