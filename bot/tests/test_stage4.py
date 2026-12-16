import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

from app import config, demo, scheduler as task_scheduler, summary
from app.database import session_scope
from app.handlers import demo as demo_handler
from app.models import PersonalPromise, Task, TaskProof, TaskStatus, UserRole
from app.services import upsert_user


class FakeBot:
    def __init__(self):
        self.sent = []
        self.edits = []

    async def send_message(self, chat_id, text, reply_markup=None):
        self.sent.append(
            SimpleNamespace(chat_id=chat_id, text=text, reply_markup=reply_markup)
        )
        return SimpleNamespace(message_id=len(self.sent) + 100)

    async def edit_message_text(self, chat_id, message_id, text, reply_markup=None):
        self.edits.append(SimpleNamespace(chat_id=chat_id, text=text))


def seed_manager(manager_id=4001):
    with session_scope() as db:
        manager = upsert_user(
            db,
            telegram_id=manager_id,
            username="boss",
            full_name="Иван",
            role=UserRole.manager,
        )
        return manager.id, manager.telegram_id


def test_seed_demo_is_idempotent():
    manager_id, _ = seed_manager()
    for _ in range(2):
        with session_scope() as db:
            demo.seed_demo(db, manager_id, now=datetime.now(timezone.utc))
    with session_scope() as db:
        assert db.query(Task).count() == 4
        assert db.query(PersonalPromise).count() == 2
        assert db.query(TaskProof).count() == 1
        statuses = {task.status for task in db.query(Task)}
    assert statuses == {
        TaskStatus.blocked,
        TaskStatus.pending_acceptance,
        TaskStatus.in_progress,
    }


def test_digest_contains_all_blocks():
    manager_id, _ = seed_manager()
    now = datetime.now(timezone.utc)
    with session_scope() as db:
        demo.seed_demo(db, manager_id, now=now)

    digest = summary.collect_digest(manager_id, now=now)
    assert len(digest.blockers) == 1
    assert "закупочные цены" in digest.blockers[0][1]
    assert len(digest.acceptance) == 1
    assert digest.acceptance[0].submitted_result == "wb_card_v2.fig"
    assert len(digest.today) == 2
    assert len(digest.promises) == 2

    text = summary.build_digest_text(digest, now=now)
    assert "УТРЕННЯЯ СВОДКА" in text
    assert "wb_card_v2.fig" in text
    assert "КРИТИЧЕСКИЕ БЛОКЕРЫ" in text
    assert "ЖДУТ ПРИЁМКИ" in text
    assert "ГОРИТ СЕГОДНЯ" in text
    assert "МОИ ОБЕЩАНИЯ" in text


def test_summary_sends_focus_button(monkeypatch):
    manager_id, manager_tg = seed_manager()
    with session_scope() as db:
        demo.seed_demo(db, manager_id, now=datetime.now(timezone.utc))
    bot = FakeBot()
    monkeypatch.setattr(summary, "_bot", bot)
    monkeypatch.setattr(config, "WEBAPP_URL", "https://example.com/app")

    assert asyncio.run(summary.send_morning_summary(manager_id)) is True
    message = next(m for m in bot.sent if m.chat_id == manager_tg)
    buttons = [b.text for row in message.reply_markup.inline_keyboard for b in row]
    assert any("Фокус-панель" in text for text in buttons)
    assert any("чек-ин" in text for text in buttons)


def test_forced_checkin_reaches_demo_manager():
    manager_id, manager_tg = seed_manager()
    with session_scope() as db:
        demo.seed_demo(db, manager_id, now=datetime.now(timezone.utc))
    bot = FakeBot()

    assert asyncio.run(task_scheduler.send_checkins(bot, force=True)) >= 1
    assert any(
        m.chat_id == manager_tg and "Скоро дедлайн" in m.text for m in bot.sent
    )
    with session_scope() as db:
        delivery = (
            db.query(Task).filter(Task.title == "Доставка партии WB").one()
        )
        assert delivery.checkin_sent_at is not None


def test_demo_command_seeds_and_opens_menu():
    sent = []

    async def answer(text, reply_markup=None):
        sent.append((text, reply_markup))

    message = SimpleNamespace(
        chat=SimpleNamespace(id=4101, type="private"),
        from_user=SimpleNamespace(
            id=4101, username="judge", first_name="Жюри", last_name=None, is_bot=False
        ),
        text="/demo",
        answer=answer,
    )
    asyncio.run(demo_handler.cmd_demo(message))

    assert sent and "Демо-режим" in sent[0][0]
    assert len(sent[0][1].inline_keyboard) == 3
    with session_scope() as db:
        assert db.query(Task).count() == 4
