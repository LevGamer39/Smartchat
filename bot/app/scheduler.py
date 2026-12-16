"""Планировщик Этапа 3: чек-ины исполнителям перед дедлайном."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from aiogram import Bot
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app import config
from app.database import session_scope
from app.keyboards import checkin_keyboard
from app.models import User
from app.pipeline import format_deadline, send_user_dm
from app.services import get_tasks_for_checkin

logger = logging.getLogger(__name__)

scheduler = AsyncIOScheduler(timezone=config.BOT_TIMEZONE)


async def send_checkins(bot: Bot) -> int:
    """Пишет исполнителям по задачам, где дедлайн ближе CHECKIN_HOURS."""
    now = datetime.now(timezone.utc)
    with session_scope() as session:
        tasks = get_tasks_for_checkin(session, now=now, hours=config.CHECKIN_HOURS)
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
        if await send_user_dm(bot, telegram_id, text, checkin_keyboard(task_id)):
            sent += 1
    if sent:
        logger.info("Отправил чек-инов: %s", sent)
    return sent


def start(bot: Bot) -> None:
    scheduler.add_job(
        send_checkins,
        "interval",
        seconds=config.SCHEDULER_INTERVAL_SECONDS,
        args=[bot],
        next_run_time=datetime.now(timezone.utc),
        id="checkins",
        replace_existing=True,
    )
    scheduler.start()


def shutdown() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
