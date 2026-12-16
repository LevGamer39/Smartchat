"""Демо-сценарий для жюри: идемпотентный сид под команду /demo."""
from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import delete

from app import config
from app.models import PersonalPromise, Task, TaskStatus, User
from app.services import (
    add_task_proof,
    create_task,
    record_personal_promise,
    transition_task,
    upsert_user,
)

DEMO_MARKER = "demo"
DEMO_EXECUTORS = [
    (910000001, "sasha_k", "Саша К."),
    (910000002, "olya_m", "Оля М."),
    (910000003, "ivan_p", "Иван П."),
    (910000004, "artem_s", "Артём С."),
]
DEMO_PROMISES = ["Согласовать бюджет с партнёром", "Перезвонить Олегу по аренде"]


def _at(day, hour: int, minute: int = 0) -> datetime:
    local = datetime.combine(
        day, time(hour, minute), tzinfo=ZoneInfo(config.BOT_TIMEZONE)
    )
    return local.astimezone(timezone.utc)


def seed_demo(
    session, manager_id: UUID, *, now: datetime | None = None
) -> dict[str, UUID]:
    """Перезаливает демо-задачи и обещания руководителя, возвращает id задач."""
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(ZoneInfo(config.BOT_TIMEZONE)).date()
    tomorrow = today + timedelta(days=1)

    session.execute(delete(Task).where(Task.source_context == DEMO_MARKER))
    session.execute(
        delete(PersonalPromise).where(
            PersonalPromise.manager_id == manager_id,
            PersonalPromise.text.in_(DEMO_PROMISES),
        )
    )
    session.flush()

    people = {}
    for telegram_id, username, full_name in DEMO_EXECUTORS:
        people[username] = upsert_user(
            session,
            telegram_id=telegram_id,
            username=username,
            full_name=full_name,
        )
    manager = session.get(User, manager_id)

    def add_task(title, executor, deadline, expected, status=TaskStatus.in_progress):
        item = create_task(
            session,
            title=title,
            manager_id=manager_id,
            executor_id=executor.id,
            deadline=deadline,
            expected_result=expected,
            source_context=DEMO_MARKER,
        )
        if status is not TaskStatus.in_progress:
            transition_task(session, item, status)
        return item

    blocked = add_task(
        "Обновить прайс по новым позициям",
        people["sasha_k"],
        _at(tomorrow, 16),
        "Прайс с новыми позициями в PDF",
        TaskStatus.blocked,
    )
    add_task_proof(
        session,
        task_id=blocked.id,
        author_id=people["sasha_k"].id,
        text_content="Ждёт закупочные цены от бухгалтерии",
    )

    acceptance = add_task(
        "Макет карточки товара для WB",
        people["olya_m"],
        _at(tomorrow, 12),
        "PNG + Figma исходник",
        TaskStatus.pending_acceptance,
    )
    acceptance.submitted_result = "wb_card_v2.fig"

    delivery = add_task(
        "Доставка партии WB",
        manager,
        _at(today, 18),
        "Партия отгружена на склад",
    )
    rent = add_task(
        "Договор аренды ПВЗ",
        people["artem_s"],
        _at(today, 19),
        "Подписанный договор",
    )

    for text, deadline in (
        (DEMO_PROMISES[0], _at(today, 14)),
        (DEMO_PROMISES[1], _at(today, 12, 30)),
    ):
        record_personal_promise(
            session,
            manager_id=manager_id,
            text=text,
            deadline=deadline,
            source_context=DEMO_MARKER,
        )

    return {
        "blocked": blocked.id,
        "acceptance": acceptance.id,
        "delivery": delivery.id,
        "rent": rent.id,
    }
