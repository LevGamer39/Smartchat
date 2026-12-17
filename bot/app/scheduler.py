"""Планировщик Этапа 3: чек-ины исполнителям перед дедлайном."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from aiogram import Bot
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app import config, summary
from app.database import session_scope
from app.keyboards import checkin_keyboard
from app.models import User
from app.pipeline import format_deadline, send_user_dm
from app.services import get_active_tasks, get_tasks_for_checkin

logger = logging.getLogger(__name__)

scheduler = AsyncIOScheduler(timezone=config.BOT_TIMEZONE)


async def send_checkins(
    bot: Bot, *, force: bool = False, manager_id: UUID | None = None
) -> int:
    """Чек-ины исполнителям. force — по активным задачам прямо сейчас."""
    now = datetime.now(timezone.utc)
    with session_scope() as session:
        if force:
            tasks = get_active_tasks(session, manager_id)
        else:
            tasks = get_tasks_for_checkin(
                session, now=now, hours=config.CHECKIN_HOURS
            )
        payload = []
        for task in tasks:
            executor = session.get(User, task.executor_id)
            if executor is None:
                continue
            payload.append(
                (
                    task.id,
                    executor.telegram_id,
                    task.title,
                    task.deadline,
                    task.expected_result,
                )
            )
            task.checkin_sent_at = now

    sent = 0
    for task_id, telegram_id, title, deadline, expected in payload:
        text = (
            "⏰ Скоро дедлайн\n\n"
            f"Задача: {title}\n"
            f"Срок: {format_deadline(deadline)}\n"
            f"Ожидали: {expected}\n\n"
            "Как дела?"
        )
        if await send_user_dm(
            bot,
            telegram_id,
            text,
            checkin_keyboard(task_id),
            slot=f"notice:checkin:{task_id}",
        ):
            sent += 1
    if sent:
        logger.info("Отправил чек-инов: %s", sent)
    return sent


def start(bot: Bot) -> None:
    summary.set_bot(bot)
    scheduler.add_job(
        send_checkins,
        "interval",
        seconds=config.SCHEDULER_INTERVAL_SECONDS,
        args=[bot],
        next_run_time=datetime.now(timezone.utc),
        id="checkins",
        replace_existing=True,
    )
    scheduler.add_job(
        summary.broadcast_morning,
        "cron",
        hour=config.MORNING_SUMMARY_HOUR,
        minute=0,
        id="morning",
        replace_existing=True,
    )
    scheduler.start()


def shutdown() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
