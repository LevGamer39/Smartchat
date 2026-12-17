"""Сквозные проверки роутинга: все команды, кнопки и события через Dispatcher."""
from __future__ import annotations

import asyncio
import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.types import (
    CallbackQuery,
    Chat,
    ChatMemberLeft,
    ChatMemberMember,
    ChatMemberUpdated,
    Document,
    Message,
    Update,
    User as TgUser,
)

from app import pipeline, summary
from app.database import session_scope
from app.handlers import tasks
from app.llm import (
    AcceptanceCheck,
    BlockerVerdict,
    Classification,
    Extraction,
)
from app.main import build_dispatcher
from app.models import (
    DraftStatus,
    Task,
    TaskDraft,
    TaskProof,
    TaskStatus,
    TelegramLinkCode,
    User,
    UserRole,
)
from app.services import create_task, upsert_user

TOKEN = "123456789:" + "A" * 35
DEADLINE = datetime.now(timezone.utc) + timedelta(days=1)


class FakeSession(BaseSession):
    def __init__(self):
        super().__init__()
        self.calls: list[tuple[str, object]] = []
        self._message_id = 1000

    def _method_calls(self, name: str):
        return [m for n, m in self.calls if n == name]

    def messages_to(self, chat_id: int) -> list[object]:
        return [
            m
            for n, m in self.calls
            if n == "SendMessage" and getattr(m, "chat_id", None) == chat_id
        ]

    async def make_request(self, bot, method, timeout=None):
        self.calls.append((type(method).__name__, method))
        if type(method).__name__ == "GetChatMember":
            return SimpleNamespace(status="administrator")
        if type(method).__name__ == "GetMe":
            return SimpleNamespace(
                id=999, username="synq_agent_bot", active_usernames=None, is_bot=True
            )
        returning = method.__returning__
        if returning is bool:
            return True
        if returning is Message:
            self._message_id += 1
            return Message(
                message_id=self._message_id,
                date=datetime.now(timezone.utc),
                chat=Chat(id=method.chat_id, type="private"),
            )
        return True

    async def stream_content(self, *args, **kwargs):
        yield b""

    async def close(self):
        return None


class FakeLLM:
    def __init__(self, classifications, extractions):
        self.classifications = list(classifications)
        self.extractions = list(extractions)
        self.blockers: list[BlockerVerdict] = []

    async def classify(self, text, context=""):
        return self.classifications.pop(0)

    async def extract(self, text, context, now_iso):
        return self.extractions.pop(0)

    async def check_acceptance(self, expected, submitted):
        return AcceptanceCheck(
            matches=True, confidence=0.9, summary="Совпадает", gaps=[]
        )

    async def detect_blocker(self, text):
        return self.blockers.pop(0)


@pytest.fixture(scope="module")
def dispatcher():
    # Роутеры — модульные синглтоны, Dispatcher собирается один раз на модуль.
    return build_dispatcher()


@pytest.fixture
def env(dispatcher):
    bot = Bot(token=TOKEN, session=FakeSession())
    summary.set_bot(bot)
    return dispatcher, bot, bot.session, _Updater(dispatcher, bot)


class _Updater:
    def __init__(self, dp, bot):
        self.dp = dp
        self.bot = bot
        self._update_id = 1

    def tg_user(self, tg_id: int, username: str | None = None, is_bot=False):
        return TgUser(
            id=tg_id,
            is_bot=is_bot,
            first_name="User",
            username=username,
        )

    def private_message(
        self,
        tg_id: int,
        text: str | None = None,
        *,
        username: str | None = "user",
        document: Document | None = None,
    ) -> Message:
        return Message(
            message_id=self._update_id,
            date=datetime.now(timezone.utc),
            chat=Chat(id=tg_id, type="private"),
            from_user=self.tg_user(tg_id, username),
            text=text,
            document=document,
        ).as_(self.bot)

    def callback(
        self,
        tg_id: int,
        data: str,
        *,
        username: str | None = "user",
        chat_type: str = "private",
    ) -> CallbackQuery:
        message = Message(
            message_id=self._update_id,
            date=datetime.now(timezone.utc),
            chat=Chat(id=tg_id, type=chat_type),
            from_user=self.tg_user(tg_id, username),
            text="card",
        ).as_(self.bot)
        return CallbackQuery(
            id=str(self._update_id),
            from_user=self.tg_user(tg_id, username),
            chat_instance="ci",
            data=data,
            message=message,
        ).as_(self.bot)

    async def send_message(self, message: Message):
        self._update_id += 1
        await self.dp.feed_update(
            self.bot, Update(update_id=self._update_id, message=message)
        )

    async def send_callback(self, callback: CallbackQuery):
        self._update_id += 1
        await self.dp.feed_update(
            self.bot, Update(update_id=self._update_id, callback_query=callback)
        )


def seed_manager_executor(manager_id=7003, executor_id=7004):
    with session_scope() as db:
        manager = upsert_user(
            db,
            telegram_id=manager_id,
            username="boss",
            full_name="Иван Босс",
            role=UserRole.manager,
        )
        executor = upsert_user(
            db,
            telegram_id=executor_id,
            username="sasha",
            full_name="Саша",
        )
        return manager.id, executor.id


def test_private_commands_and_role_selection(env):
    _, _, session, up = env
    new_user = 7001

    asyncio.run(up.send_message(up.private_message(new_user, "/start")))
    starts = [
        m for m in session.messages_to(new_user) if "Выберите свою роль" in m.text
    ]
    assert starts
    keyboard = starts[-1].reply_markup
    datas = [b.callback_data for row in keyboard.inline_keyboard for b in row]
    assert datas == ["role:manager", "role:executor"]

    asyncio.run(up.send_callback(up.callback(new_user, "role:manager")))
    with session_scope() as db:
        user = db.query(User).filter(User.telegram_id == new_user).one()
        assert user.role == UserRole.manager
    assert any(
        "Роль сохранена: Руководитель" in (cb.text or "")
        for cb in session._method_calls("AnswerCallbackQuery")
    )
    mgr_cmd = next(
        m
        for m in session._method_calls("SetMyCommands")
        if getattr(m.scope, "chat_id", None) == new_user
    )
    assert [c.command for c in mgr_cmd.commands] == [
        "start", "task", "web", "help", "cancel"
    ]

    asyncio.run(up.send_message(up.private_message(new_user, "/help")))
    help_msg = next(m for m in session.messages_to(new_user) if "Как пользоваться" in m.text)
    help_datas = [b.callback_data for row in help_msg.reply_markup.inline_keyboard for b in row]
    assert "tg_link:code" in help_datas
    assert "руководитель" in help_msg.text and "сотрудник" not in help_msg.text.lower()
    assert "/tasks" not in help_msg.text

    asyncio.run(up.send_callback(up.callback(new_user, "tg_link:code")))
    code_msg = next(
        m for m in session.messages_to(new_user) if "Код для привязки Telegram" in m.text
    )
    assert re.search(r"\b\d{6}\b", code_msg.text)
    with session_scope() as db:
        assert db.query(TelegramLinkCode).filter_by(telegram_id=new_user).count() == 1

    asyncio.run(up.send_message(up.private_message(new_user, "Получить код")))
    with session_scope() as db:
        assert db.query(TelegramLinkCode).filter_by(telegram_id=new_user).count() == 2

    asyncio.run(up.send_message(up.private_message(new_user, "/cancel")))
    assert any(
        "Нет активного черновика" in m.text for m in session.messages_to(new_user)
    )

    asyncio.run(up.send_message(up.private_message(9999, "привет")))
    assert any("Сначала нажмите /start" in m.text for m in session.messages_to(9999))


def test_help_and_commands_are_role_specific(env):
    _, _, session, up = env
    manager_tg, executor_tg = 7103, 7104
    seed_manager_executor(manager_id=manager_tg, executor_id=executor_tg)

    asyncio.run(up.send_message(up.private_message(executor_tg, "/help")))
    e_help = next(
        m for m in reversed(session.messages_to(executor_tg))
        if "Как пользоваться" in m.text
    )
    assert "сотрудник" in e_help.text
    assert "руководитель" not in e_help.text.lower()
    assert "/task " not in e_help.text

    asyncio.run(up.send_message(up.private_message(executor_tg, "/task тест")))
    assert any(
        "только руководителю" in m.text for m in session.messages_to(executor_tg)
    )
    asyncio.run(up.send_message(up.private_message(manager_tg, "/tasks")))
    assert any(
        "только сотруднику" in m.text for m in session.messages_to(manager_tg)
    )

    new_exec = 7105
    asyncio.run(up.send_message(up.private_message(new_exec, "/start")))
    asyncio.run(up.send_callback(up.callback(new_exec, "role:executor")))
    exec_cmd = next(
        m
        for m in session._method_calls("SetMyCommands")
        if getattr(m.scope, "chat_id", None) == new_exec
    )
    assert [c.command for c in exec_cmd.commands] == [
        "start", "tasks", "web", "help", "cancel"
    ]


def test_demo_command_and_all_buttons(env):
    _, _, session, up = env
    manager = 7002

    asyncio.run(up.send_message(up.private_message(manager, "/demo", username="judge")))
    menu = next(m for m in session.messages_to(manager) if "Демо-режим" in m.text)
    datas = [b.callback_data for row in menu.reply_markup.inline_keyboard for b in row]
    assert datas == ["demo:morning", "demo:checkin", "demo:seed"]
    with session_scope() as db:
        user = db.query(User).filter(User.telegram_id == manager).one()
        assert user.role == UserRole.manager
        assert db.query(Task).count() == 4
        delivery_id = (
            db.query(Task).filter(Task.title == "Доставка партии WB").one().id
        )

    asyncio.run(up.send_callback(up.callback(manager, "demo:seed")))
    assert any("Демо-сценарий перезалит" in m.text for m in session.messages_to(manager))
    with session_scope() as db:
        assert db.query(Task).count() == 4
        delivery_id = (
            db.query(Task).filter(Task.title == "Доставка партии WB").one().id
        )

    asyncio.run(up.send_callback(up.callback(manager, "demo:morning")))
    digest = next(m for m in session.messages_to(manager) if "УТРЕННЯЯ СВОДКА" in m.text)
    for block in (
        "ПРЕПЯТСТВИЯ",
        "ЖДУТ ПРИЁМКИ",
        "ГОРИТ СЕГОДНЯ",
    ):
        assert block in digest.text
    assert "ОБЕЩАНИЯ" not in digest.text
    assert "wb_card_v2.fig" in digest.text
    assert "закупочные цены" in digest.text
    summary_datas = [
        b.callback_data for row in digest.reply_markup.inline_keyboard for b in row
    ]
    assert any(d.startswith("mg:resolve:") for d in summary_datas)
    assert any(d.startswith("mg:message:") for d in summary_datas)
    assert any(d.startswith("task:accept:") for d in summary_datas)
    assert any(d.startswith("task:rework:") for d in summary_datas)
    assert "summary:checkin" in summary_datas
    # WEBAPP_URL не задан в тестовом окружении — кнопки Фокус-панели нет.
    if not __import__("app.config", fromlist=["WEBAPP_URL"]).WEBAPP_URL:
        assert not any(b.web_app for row in digest.reply_markup.inline_keyboard for b in row)
    with session_scope() as db:
        # «Симулировать утро» не перезаливает демо-данные.
        assert db.get(Task, delivery_id) is not None

    asyncio.run(up.send_callback(up.callback(manager, "summary:checkin")))
    assert any("Скоро дедлайн" in m.text for m in session.messages_to(manager))
    assert any("Отправил чек-инов" in m.text for m in session.messages_to(manager))
    with session_scope() as db:
        delivery = db.query(Task).filter(Task.title == "Доставка партии WB").one()
        assert delivery.checkin_sent_at is not None


def test_draft_confirm_and_task_accept_flow(env, monkeypatch):
    _, _, session, up = env
    manager_tg, executor_tg = 7003, 7004
    manager_id, executor_id = seed_manager_executor(manager_tg, executor_tg)
    fake = FakeLLM(
        [Classification(is_task=True, is_self_task=False, confidence=0.9)],
        [
            Extraction(
                title="Прайс",
                description="Сделать прайс",
                executor_username="sasha",
                deadline_iso=DEADLINE.isoformat(),
                expected_result="PDF-прайс",
                confidence=0.9,
            )
        ],
    )
    monkeypatch.setattr(pipeline, "llm", fake)
    monkeypatch.setattr(tasks, "llm", fake)
    bot = Bot(token=TOKEN, session=session)
    result = asyncio.run(
        pipeline.process_text(
            bot,
            manager_id=manager_id,
            text="Саша, сделай прайс до завтра",
            source_chat_id=manager_tg,
            source_message_id=1,
            source_context="Саша, сделай прайс до завтра",
            private=True,
        )
    )
    assert result == "preview"
    with session_scope() as db:
        draft = db.query(TaskDraft).one()
        assert draft.status == DraftStatus.pending_confirmation
        draft_id = draft.id

    asyncio.run(up.send_callback(up.callback(manager_tg, f"draft:confirm:{draft_id}")))
    with session_scope() as db:
        task = db.query(Task).one()
        assert task.status == TaskStatus.in_progress
        assert task.executor_id == executor_id
        task_id = task.id
    card = next(m for m in session.messages_to(executor_tg) if "Вам поставили задачу" in m.text)
    card_datas = [b.callback_data for row in card.reply_markup.inline_keyboard for b in row]
    assert f"task:submit:{task_id}" in card_datas
    assert f"task:blocker:{task_id}" in card_datas

    asyncio.run(up.send_callback(up.callback(executor_tg, f"task:plan:{task_id}")))
    with session_scope() as db:
        assert db.query(TaskProof).count() == 1

    asyncio.run(up.send_callback(up.callback(executor_tg, f"task:submit:{task_id}")))
    assert any(
        "Пришлите результат" in m.text for m in session.messages_to(executor_tg)
    )
    asyncio.run(
        up.send_message(
            up.private_message(executor_tg, "Прайс готов, смотрите PDF", username="sasha")
        )
    )
    with session_scope() as db:
        task = db.get(Task, task_id)
        assert task.status == TaskStatus.pending_acceptance
        assert task.submitted_result == "Прайс готов, смотрите PDF"
    acceptance = next(
        m for m in session.messages_to(manager_tg) if "Сотрудник сдал результат" in m.text
    )
    acc_datas = [b.callback_data for row in acceptance.reply_markup.inline_keyboard for b in row]
    assert {f"task:accept:{task_id}", f"task:rework:{task_id}"} <= set(acc_datas)

    asyncio.run(up.send_callback(up.callback(manager_tg, f"task:accept:{task_id}")))
    with session_scope() as db:
        assert db.get(Task, task_id).status == TaskStatus.done
    assert any(
        "Руководитель принял задачу" in m.text for m in session.messages_to(executor_tg)
    )


def test_blocker_manager_actions_and_rework(env, monkeypatch):
    _, _, session, up = env
    manager_tg, executor_tg = 7103, 7104
    manager_id, executor_id = seed_manager_executor(manager_tg, executor_tg)
    deadline = datetime.now(timezone.utc) + timedelta(hours=5)
    with session_scope() as db:
        task = create_task(
            db,
            title="Доставка",
            manager_id=manager_id,
            executor_id=executor_id,
            deadline=deadline,
            expected_result="Партия на складе",
            source_context="Доставка партии",
        )
        blocker_task_id = task.id

    asyncio.run(up.send_callback(up.callback(executor_tg, f"task:blocker:{blocker_task_id}")))
    asyncio.run(
        up.send_message(up.private_message(executor_tg, "Жду доступ к складу", username="sasha"))
    )
    with session_scope() as db:
        assert db.get(Task, blocker_task_id).status == TaskStatus.blocked
        assert db.query(TaskProof).count() == 1
    alert = next(m for m in session.messages_to(manager_tg) if "Препятствие у сотрудника" in m.text)
    assert "Жду доступ к складу" in alert.text
    mg_datas = [b.callback_data for row in alert.reply_markup.inline_keyboard for b in row]
    assert {
        f"mg:extend:{blocker_task_id}",
        f"mg:message:{blocker_task_id}",
        f"mg:remind:{blocker_task_id}",
    } <= set(mg_datas)

    asyncio.run(up.send_callback(up.callback(manager_tg, f"mg:extend:{blocker_task_id}")))
    with session_scope() as db:
        moved = db.get(Task, blocker_task_id).deadline
        assert moved == deadline + timedelta(days=1)
    assert any("новый дедлайн" in m.text for m in session.messages_to(executor_tg))

    asyncio.run(up.send_callback(up.callback(manager_tg, f"mg:message:{blocker_task_id}")))
    asyncio.run(up.send_message(up.private_message(manager_tg, "Позвони Олегу", username="boss")))
    assert any("Позвони Олегу" in m.text for m in session.messages_to(executor_tg))
    assert any("Переслал сотруднику" in m.text for m in session.messages_to(manager_tg))

    asyncio.run(up.send_callback(up.callback(manager_tg, f"mg:remind:{blocker_task_id}")))
    asyncio.run(
        up.send_message(up.private_message(manager_tg, "@sasha напомни про склад", username="boss"))
    )
    assert any("Напоминание по задаче" in m.text for m in session.messages_to(executor_tg))

    asyncio.run(up.send_callback(up.callback(manager_tg, f"mg:resolve:{blocker_task_id}")))
    with session_scope() as db:
        assert db.get(Task, blocker_task_id).status == TaskStatus.in_progress
    assert any("снял паузу" in m.text for m in session.messages_to(executor_tg))

    # Доработка + сдача файла с оригинальным именем.
    with session_scope() as db:
        rework = create_task(
            db,
            title="Макет карточки",
            manager_id=manager_id,
            executor_id=executor_id,
            deadline=deadline,
            expected_result="PNG + Figma",
            source_context="Макет",
        )
        rework.status = TaskStatus.pending_acceptance
        rework.submitted_result = "черновик"
        rework_id = rework.id
    asyncio.run(up.send_callback(up.callback(manager_tg, f"task:rework:{rework_id}")))
    with session_scope() as db:
        assert db.get(Task, rework_id).status == TaskStatus.in_progress
    assert any("Что доработать" in m.text for m in session.messages_to(manager_tg))
    asyncio.run(
        up.send_message(up.private_message(manager_tg, "Поправь шрифты", username="boss"))
    )
    assert any("На доработку по задаче" in m.text for m in session.messages_to(executor_tg))

    asyncio.run(up.send_callback(up.callback(executor_tg, f"task:submit:{rework_id}")))
    doc = Document(file_id="doc-1", file_unique_id="uniq-1", file_name="wb_card_v2.fig")
    asyncio.run(
        up.send_message(
            up.private_message(executor_tg, None, username="sasha", document=doc)
        )
    )
    with session_scope() as db:
        assert db.get(Task, rework_id).submitted_result == "wb_card_v2.fig"
        assert db.get(Task, rework_id).status == TaskStatus.pending_acceptance
    assert any(
        m.document == "doc-1" and m.chat_id == manager_tg
        for m in session._method_calls("SendDocument")
    )
    assert any(
        "wb_card_v2.fig" in m.text for m in session.messages_to(manager_tg)
    )


def test_manager_as_executor_submit_and_manager_message(env, monkeypatch):
    _, _, session, up = env
    manager_tg, executor_tg = 7303, 7304
    with session_scope() as db:
        manager = upsert_user(
            db, telegram_id=manager_tg, username="boss", full_name="Босс", role=UserRole.manager
        )
        executor = upsert_user(db, telegram_id=executor_tg, username="sasha", full_name="Саша")
        own_task = create_task(
            db,
            title="Доставка",
            manager_id=manager.id,
            executor_id=manager.id,
            deadline=DEADLINE,
            expected_result="Партия на складе",
            source_context="Доставка",
        )
        other_task = create_task(
            db,
            title="Прайс",
            manager_id=manager.id,
            executor_id=executor.id,
            deadline=DEADLINE,
            expected_result="PDF",
            source_context="Прайс",
        )
        own_task_id, other_task_id = own_task.id, other_task.id
    monkeypatch.setattr(tasks, "llm", FakeLLM([], []))

    asyncio.run(
        up.send_callback(up.callback(manager_tg, f"mg:message:{other_task_id}"))
    )
    asyncio.run(
        up.send_message(up.private_message(manager_tg, "Проверь сроки", username="boss"))
    )
    assert any("Проверь сроки" in m.text for m in session.messages_to(executor_tg))

    asyncio.run(up.send_callback(up.callback(manager_tg, f"task:submit:{own_task_id}")))
    asyncio.run(
        up.send_message(up.private_message(manager_tg, "Партия на складе", username="boss"))
    )
    with session_scope() as db:
        assert db.get(Task, own_task_id).status == TaskStatus.pending_acceptance
        assert db.get(Task, own_task_id).submitted_result == "Партия на складе"
    assert any(
        "Сотрудник сдал результат" in m.text for m in session.messages_to(manager_tg)
    )


def test_group_registration_and_trigger_routing(env, monkeypatch):
    _, bot, session, up = env
    inviter_tg, member_tg = 7203, 7204
    scheduled = []
    monkeypatch.setattr(
        pipeline, "schedule_flush", lambda key, factory: scheduled.append((key, factory))
    )
    bot_user = up.tg_user(999, "my_bot", is_bot=True)
    event = ChatMemberUpdated(
        chat=Chat(id=-100777, type="supergroup", title="Команда"),
        from_user=up.tg_user(inviter_tg, "boss"),
        date=datetime.now(timezone.utc),
        old_chat_member=ChatMemberLeft(user=bot_user),
        new_chat_member=ChatMemberMember(user=bot_user),
    )
    up._update_id += 1
    asyncio.run(
        up.dp.feed_update(bot, Update(update_id=up._update_id, my_chat_member=event))
    )
    with session_scope() as db:
        manager = db.query(User).filter(User.telegram_id == inviter_tg).one()
        assert manager.role == UserRole.manager
        from app.services import get_team_chat
        team = get_team_chat(db, -100777)
        assert team is not None and team.manager_id == manager.id

    group_chat = Chat(id=-100777, type="supergroup", title="Команда")
    plain = Message(
        message_id=1,
        date=datetime.now(timezone.utc),
        chat=group_chat,
        from_user=up.tg_user(member_tg, "sasha"),
        text="Всем привет, как дела",
    ).as_(bot)
    asyncio.run(up.send_message(plain))
    assert not scheduled
    with session_scope() as db:
        member = db.query(User).filter(User.telegram_id == member_tg).one()
        assert member.role == UserRole.executor

    triggered = Message(
        message_id=2,
        date=datetime.now(timezone.utc),
        chat=group_chat,
        from_user=up.tg_user(member_tg, "sasha"),
        text="@boss сделай прайс до завтра",
    ).as_(bot)
    asyncio.run(up.send_message(triggered))
    assert scheduled and scheduled[0][0] == (-100777, member_tg)
    assert pipeline.buffer.is_active((-100777, member_tg))


def test_group_callback_prompt_is_ephemeral(env, monkeypatch):
    _, _, session, up = env
    manager_tg, executor_tg = 7403, 7404
    manager_id, executor_id = seed_manager_executor(manager_tg, executor_tg)
    with session_scope() as db:
        task = create_task(
            db,
            title="Тест",
            manager_id=manager_id,
            executor_id=executor_id,
            deadline=DEADLINE,
            expected_result="Результат",
            source_context="Тест",
        )
        task_id = task.id
    asyncio.run(
        up.send_callback(
            up.callback(executor_tg, f"task:submit:{task_id}", chat_type="group")
        )
    )
    prompts = [
        m for m in session.messages_to(executor_tg) if "Пришлите результат" in m.text
    ]
    assert prompts
    params = prompts[-1].ephemeral_message_parameters
    assert params is not None and params.callback_query_id is not None


def test_group_commands_work_with_bot_mention(env, monkeypatch):
    _, bot, session, up = env
    inviter_tg = 7503
    with session_scope() as db:
        manager = upsert_user(
            db, telegram_id=inviter_tg, username="boss", full_name="Босс",
            role=UserRole.manager,
        )
        from app.services import register_team_chat
        register_team_chat(
            db, chat_id=-100888, title="Команды", manager_id=manager.id
        )
    group_chat = Chat(id=-100888, type="supergroup", title="Команды")
    help_msg = Message(
        message_id=1, date=datetime.now(timezone.utc), chat=group_chat,
        from_user=up.tg_user(inviter_tg, "boss"), text="/help@synq_agent_bot",
    ).as_(bot)
    asyncio.run(up.send_message(help_msg))
    sent = session.messages_to(-100888)
    assert sent and "Команды в группе" in sent[-1].text
    params = sent[-1].ephemeral_message_parameters
    assert params is not None and params.receiver_user_id == inviter_tg

    fake = FakeLLM(
        [],
        [Extraction(title="Отчёт", executor_username="sasha",
                    deadline_iso=DEADLINE.isoformat(), expected_result="PDF",
                    confidence=0.9)],
    )
    monkeypatch.setattr(pipeline, "llm", fake)
    with session_scope() as db:
        upsert_user(db, telegram_id=7504, username="sasha", full_name="Саша")
    task_msg = Message(
        message_id=2, date=datetime.now(timezone.utc), chat=group_chat,
        from_user=up.tg_user(inviter_tg, "boss"),
        text="/task@synq_agent_bot @sasha сделай отчёт до завтра",
    ).as_(bot)
    asyncio.run(up.send_message(task_msg))
    with session_scope() as db:
        assert db.query(TaskDraft).count() == 1

    sasha_msg = Message(
        message_id=3, date=datetime.now(timezone.utc), chat=group_chat,
        from_user=up.tg_user(7504, "sasha"),
        text="/task@synq_agent_bot сделай отчёт",
    ).as_(bot)
    asyncio.run(up.send_message(sasha_msg))
    with session_scope() as db:
        assert db.query(TaskDraft).count() == 1
    assert any(
        "только руководителю" in m.text for m in session.messages_to(-100888)
    )
