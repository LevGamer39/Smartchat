"""Утренняя сводка руководителя: сборка и отправка в Telegram."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from uuid import UUID
from zoneinfo import ZoneInfo

from aiogram import Bot
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

from app import config
from app.database import session_scope
from app.models import Task, TaskProof, TaskStatus, User, UserRole
from app.pipeline import format_deadline, send_user_dm

logger = logging.getLogger(__name__)

# Сколько задач показываем в каждом блоке, чтобы не упереться в лимит Telegram.
BLOCK_LIMIT = 4

_bot: Bot | None = None


def set_bot(bot: Bot) -> None:
    global _bot
    _bot = bot


def _short(text: str | None, limit: int = 160) -> str:
    clean = " ".join((text or "").split())
    if len(clean) <= limit:
        return clean
    return clean[: limit - 1].rstrip() + "…"


@dataclass
class Digest:
    blockers: list[tuple[Task, str]] = field(default_factory=list)
    acceptance: list[Task] = field(default_factory=list)
    today: list[Task] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not (self.blockers or self.acceptance or self.today)


def _blocker_reason(session, task: Task) -> str:
    proof = (
        session.query(TaskProof)
        .filter(TaskProof.task_id == task.id)
        .order_by(TaskProof.id.desc())
        .first()
    )
    return _short(proof.text_content if proof else None) or "причина не указана"


def collect_digest(manager_id: UUID, *, now: datetime | None = None) -> Digest:
    now = now or datetime.now(timezone.utc)
    local_today = now.astimezone(ZoneInfo(config.BOT_TIMEZONE)).date()
    digest = Digest()
    with session_scope() as session:
        tasks = (
            session.query(Task)
            .filter(Task.manager_id == manager_id)
            .order_by(Task.deadline)
            .all()
        )
        for task in tasks:
            if task.status == TaskStatus.blocked:
                digest.blockers.append((task, _blocker_reason(session, task)))
            elif task.status == TaskStatus.pending_acceptance:
                digest.acceptance.append(task)
            elif task.status == TaskStatus.in_progress:
                deadline = task.deadline
                if deadline is None:
                    continue
                if deadline.tzinfo is None:
                    deadline = deadline.replace(tzinfo=timezone.utc)
                if deadline.astimezone(ZoneInfo(config.BOT_TIMEZONE)).date() == local_today:
                    digest.today.append(task)
    return digest


def build_digest_text(digest: Digest, *, now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    local = now.astimezone(ZoneInfo(config.BOT_TIMEZONE))
    lines = [
        f"⚡ УТРЕННЯЯ СВОДКА • {local.strftime('%d.%m.%Y')}, "
        f"{config.MORNING_SUMMARY_HOUR:02d}:00 | 30 секунд до полной ясности дня",
        "",
    ]

    lines.append("⚠ ПРЕПЯТСТВИЯ")
    if digest.blockers:
        for task, reason in digest.blockers[:BLOCK_LIMIT]:
            lines.append(f"• {task.title} — {reason}")
    else:
        lines.append("• нет")
    lines.append("")

    lines.append("🟣 ЖДУТ ПРИЁМКИ")
    if digest.acceptance:
        for task in digest.acceptance[:BLOCK_LIMIT]:
            lines.append(
                f"• {task.title}\n  Ожидали: {_short(task.expected_result)}\n"
                f"  Прислали: {_short(task.submitted_result) or '—'}"
            )
    else:
        lines.append("• нет")
    lines.append("")

    lines.append("🟡 ГОРИТ СЕГОДНЯ")
    if digest.today:
        for task in digest.today[:BLOCK_LIMIT]:
            lines.append(f"• {task.title} — до {format_deadline(task.deadline)}")
    else:
        lines.append("• нет")

    return "\n".join(lines)


def summary_keyboard(digest: Digest) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for task, _ in digest.blockers[:BLOCK_LIMIT]:
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"✍️ Написать: {_short(task.title, 20)}",
                    callback_data=f"mg:message:{task.id}",
                ),
                InlineKeyboardButton(
                    text="▶️ Продолжить",
                    callback_data=f"mg:resolve:{task.id}",
                ),
            ]
        )
    for task in digest.acceptance[:BLOCK_LIMIT]:
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"✓ Принять: {_short(task.title, 18)}",
                    callback_data=f"task:accept:{task.id}",
                ),
                InlineKeyboardButton(
                    text="🎙 На доработку",
                    callback_data=f"task:rework:{task.id}",
                ),
            ]
        )
    if config.WEBAPP_URL:
        rows.append(
            [
                InlineKeyboardButton(
                    text="🎯 Открыть Фокус-панель",
                    web_app=WebAppInfo(url=config.WEBAPP_URL),
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="🎙 Запустить чек-ин", callback_data="summary:checkin"
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def send_morning_summary(manager_id: UUID) -> bool:
    """Отправить сводку руководителю (вызывается cron'ом и демо-меню)."""
    if _bot is None:
        logger.warning("Сводка не отправлена: бот ещё не инициализирован")
        return False
    digest = collect_digest(manager_id)
    with session_scope() as session:
        manager = session.get(User, manager_id)
        telegram_id = manager.telegram_id if manager else None
    if telegram_id is None:
        return False
    return (
        await send_user_dm(
            _bot,
            telegram_id,
            build_digest_text(digest),
            summary_keyboard(digest),
            slot="notice:summary",
        )
        is not None
    )


async def broadcast_morning() -> int:
    """Ежедневная рассылка: сводка руководителям, план дня сотрудникам."""
    with session_scope() as session:
        managers = session.query(User).filter(User.role == UserRole.manager).all()
        manager_ids = [
            manager.id
            for manager in managers
            if session.query(Task).filter(Task.manager_id == manager.id).first()
        ]
        executor_ids = [
            row[0]
            for row in session.query(Task.executor_id)
            .filter(
                Task.status.in_(
                    [
                        TaskStatus.in_progress,
                        TaskStatus.blocked,
                        TaskStatus.pending_acceptance,
                    ]
                )
            )
            .distinct()
            .all()
        ]
    sent = 0
    for manager_id in manager_ids:
        if await send_morning_summary(manager_id):
            sent += 1
    for executor_id in executor_ids:
        if await send_executor_plan(executor_id):
            sent += 1
    return sent


@dataclass
class ExecutorPlan:
    rework: list[tuple[Task, str]] = field(default_factory=list)
    today: list[Task] = field(default_factory=list)
    work: list[Task] = field(default_factory=list)
    blocked: list[Task] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not (self.rework or self.today or self.work or self.blocked)


def collect_executor_plan(
    executor_id: UUID, *, now: datetime | None = None
) -> ExecutorPlan:
    now = now or datetime.now(timezone.utc)
    tz = ZoneInfo(config.BOT_TIMEZONE)
    local_today = now.astimezone(tz).date()
    tomorrow = local_today + timedelta(days=1)
    plan = ExecutorPlan()
    with session_scope() as session:
        tasks = (
            session.query(Task)
            .filter(
                Task.executor_id == executor_id,
                Task.status.in_(
                    [
                        TaskStatus.in_progress,
                        TaskStatus.blocked,
                        TaskStatus.pending_acceptance,
                    ]
                ),
            )
            .order_by(Task.deadline)
            .all()
        )
        for task in tasks:
            if task.status == TaskStatus.pending_acceptance:
                continue
            if task.status == TaskStatus.blocked:
                plan.blocked.append(task)
                continue
            if task.rework_note:
                plan.rework.append((task, task.rework_note))
                continue
            deadline = task.deadline
            if deadline.tzinfo is None:
                deadline = deadline.replace(tzinfo=timezone.utc)
            if deadline.astimezone(tz).date() in {local_today, tomorrow}:
                plan.today.append(task)
            else:
                plan.work.append(task)
    return plan


def build_executor_plan_text(
    plan: ExecutorPlan, *, now: datetime | None = None
) -> str:
    now = now or datetime.now(timezone.utc)
    local = now.astimezone(ZoneInfo(config.BOT_TIMEZONE))
    lines = [f"☀️ ПЛАН ДНЯ • {local.strftime('%d.%m.%Y')}", ""]

    lines.append("🔴 ВЕРНУЛИ НА ДОРАБОТКУ")
    if plan.rework:
        for task, note in plan.rework[:BLOCK_LIMIT]:
            lines.append(f"• {task.title}\n  Правка: {_short(note)}")
    else:
        lines.append("• нет")
    lines.append("")

    lines.append("🟡 ГОРИТ СЕГОДНЯ / ЗАВТРА")
    if plan.today:
        for task in plan.today[:BLOCK_LIMIT]:
            lines.append(f"• {task.title} — до {format_deadline(task.deadline)}")
    else:
        lines.append("• нет")
    lines.append("")

    lines.append("🔵 В РАБОТЕ")
    if plan.work:
        for task in plan.work[:BLOCK_LIMIT]:
            lines.append(f"• {task.title} — до {format_deadline(task.deadline)}")
    else:
        lines.append("• нет")

    if plan.blocked:
        lines.append("")
        lines.append("⏸ НА ПАУЗЕ")
        for task in plan.blocked[:BLOCK_LIMIT]:
            lines.append(f"• {task.title} — до {format_deadline(task.deadline)}")

    return "\n".join(lines)


async def send_executor_plan(executor_id: UUID) -> bool:
    """Отправить сотруднику план дня (cron 09:00)."""
    if _bot is None:
        logger.warning("План дня не отправлен: бот ещё не инициализирован")
        return False
    plan = collect_executor_plan(executor_id)
    if plan.empty:
        return False
    with session_scope() as session:
        executor = session.get(User, executor_id)
        telegram_id = executor.telegram_id if executor else None
    if telegram_id is None:
        return False
    return (
        await send_user_dm(
            _bot,
            telegram_id,
            build_executor_plan_text(plan),
            slot="notice:plan",
        )
        is not None
    )
