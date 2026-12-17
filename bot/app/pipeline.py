"""Конвейер Этапа 2: триггеры, склейка, LLM, черновик и подтверждение."""
from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from time import monotonic
from typing import Any, Awaitable, Callable
from uuid import UUID
from zoneinfo import ZoneInfo

from aiogram import Bot

from app import config, ui
from app.database import session_scope
from app.keyboards import draft_keyboard
from app.llm import Extraction, llm
from app.models import DraftStatus, TaskDraft, User
from app.services import (
    create_draft,
    find_users_by_alias,
    get_draft,
    get_user_by_username,
)

logger = logging.getLogger(__name__)

MENTION_RE = re.compile(r"@[A-Za-z0-9_]{3,}")
TASK_MARKER_RE = re.compile(
    r"(?iu)(?:"
    r"\bзадач\w*|"
    r"\bдедлайн\w*|"
    r"\bсделай(?:те)?\b|"
    r"\bподготовь(?:те)?\b|"
    r"\bнадо\b|"
    r"\bнужно\b|"
    r"\bскинь(?:те)?\b|"
    r"\bпроверь(?:те)?\b|"
    r"\bк\s+завтрашнему\b|"
    r"\bдо\s+(?:завтра|послезавтра|понедельник|вторник|сред[уы]|"
    r"четверг|пятниц[уы]|суббот[уы]|воскресень[ея]|\d{1,2}[:.]\d{2})"
    r")"
)


def has_trigger(
    text: str,
    *,
    reply_to_bot: bool = False,
    aliases: tuple[str, ...] = (),
) -> bool:
    if reply_to_bot:
        return True
    if not text:
        return False
    if MENTION_RE.search(text) or TASK_MARKER_RE.search(text):
        return True
    return any(
        re.search(rf"(?iu)(?<!\w){re.escape(alias)}(?!\w)", text)
        for alias in aliases
        if alias
    )


@dataclass
class BufferedMessage:
    text: str
    message_id: int


class ContextBuffer:
    """Короткоживущий буфер сообщений: (chat_id, user_id) -> сообщения."""

    def __init__(self, ttl_seconds: int):
        self.ttl = ttl_seconds
        self._items: dict[tuple[int, int], list[tuple[float, BufferedMessage]]] = {}

    def _prune(self) -> None:
        now = monotonic()
        for key in list(self._items):
            fresh = [
                (ts, msg)
                for ts, msg in self._items[key]
                if now - ts <= self.ttl
            ]
            if fresh:
                self._items[key] = fresh
            else:
                self._items.pop(key, None)

    def add(self, key: tuple[int, int], text: str, message_id: int) -> None:
        self._prune()
        self._items.setdefault(key, []).append(
            (monotonic(), BufferedMessage(text=text, message_id=message_id))
        )

    def is_active(self, key: tuple[int, int]) -> bool:
        self._prune()
        return bool(self._items.get(key))

    def pop(self, key: tuple[int, int]) -> list[BufferedMessage]:
        self._prune()
        items = [msg for _, msg in self._items.pop(key, [])]
        return items

    def clear(self, key: tuple[int, int]) -> None:
        self._items.pop(key, None)

    def clear_all(self) -> None:
        self._items.clear()


class Debouncer:
    """Склеивает сообщения: разбор запускается после паузы."""

    def __init__(self) -> None:
        self._tasks: dict[tuple[int, int], asyncio.Task] = {}

    def schedule(
        self,
        key: tuple[int, int],
        delay: float,
        factory: Callable[[], Awaitable[Any]],
    ) -> None:
        old = self._tasks.pop(key, None)
        if old is not None:
            old.cancel()

        async def runner() -> None:
            try:
                await asyncio.sleep(delay)
                self._tasks.pop(key, None)
                await factory()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Ошибка фоновой обработки сообщения")

        self._tasks[key] = asyncio.create_task(runner())

    def cancel(self, key: tuple[int, int]) -> None:
        task = self._tasks.pop(key, None)
        if task is not None:
            task.cancel()

    def cancel_all(self) -> None:
        for task in self._tasks.values():
            task.cancel()
        self._tasks.clear()


buffer = ContextBuffer(config.CONTEXT_TTL_SECONDS)
debouncer = Debouncer()


def schedule_flush(
    key: tuple[int, int],
    factory: Callable[[], Awaitable[Any]],
) -> None:
    debouncer.schedule(key, config.CONTEXT_DEBOUNCE_SECONDS, factory)


def now_iso() -> str:
    return datetime.now(ZoneInfo(config.BOT_TIMEZONE)).isoformat(timespec="seconds")


_RELATIVE_DAYS = (
    ("послезавтра", 2),
    ("завтра", 1),
    ("сегодня", 0),
)
_WEEKDAYS = (
    ("понедельник", 0),
    ("вторник", 1),
    ("среду", 2),
    ("среде", 2),
    ("среды", 2),
    ("четверг", 3),
    ("пятниц", 4),
    ("суббот", 5),
    ("воскресень", 6),
)


def _with_date(parsed: datetime, target: date) -> datetime:
    tz = ZoneInfo(config.BOT_TIMEZONE)
    local = parsed.astimezone(tz)
    return datetime.combine(target, local.time(), tzinfo=tz)


def parse_deadline(value: str | None, text: str | None = None) -> datetime | None:
    """Разобрать ISO-срок; относительные даты из текста («завтра», «до пятницы»)
    qwen3:1.7b считает неверно, поэтому день поправляем по тексту."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    tz = ZoneInfo(config.BOT_TIMEZONE)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=tz)
    if not text:
        return parsed
    today = datetime.now(tz).date()
    local_date = parsed.astimezone(tz).date()
    low = text.lower()
    for word, offset in _RELATIVE_DAYS:
        if word in low:
            target = today + timedelta(days=offset)
            return _with_date(parsed, target) if local_date != target else parsed
    for stem, weekday in _WEEKDAYS:
        if re.search(rf"(?iu)\b{stem}", low):
            delta = (weekday - today.weekday()) % 7
            target = today + timedelta(days=delta)
            if local_date < today or local_date.weekday() != weekday:
                return _with_date(parsed, target)
            return parsed
    return parsed


def format_deadline(value: datetime | None) -> str:
    if value is None:
        return "—"
    if value.tzinfo is None:
        value = value.replace(tzinfo=ZoneInfo("UTC"))
    return value.astimezone(ZoneInfo(config.BOT_TIMEZONE)).strftime("%d.%m.%Y %H:%M")


_WEEKDAY_SHORT = ("пн", "вт", "ср", "чт", "пт", "сб", "вс")


def format_deadline_short(value: datetime | None) -> str:
    if value is None:
        return "—"
    if value.tzinfo is None:
        value = value.replace(tzinfo=ZoneInfo("UTC"))
    local = value.astimezone(ZoneInfo(config.BOT_TIMEZONE))
    return f"{_WEEKDAY_SHORT[local.weekday()]} {local.strftime('%H:%M')}"


def format_deadline_diff(old: datetime, new: datetime) -> str:
    return f"{format_deadline_short(old)} → {format_deadline_short(new)}"


def _short(text: str | None, limit: int = 300) -> str:
    clean = " ".join((text or "").split())
    if len(clean) <= limit:
        return clean
    return clean[: limit - 1].rstrip() + "…"


def _title_from(text: str) -> str:
    return _short(text.splitlines()[0] if text else "Поручение", 80) or "Поручение"


def _resolve_executor(session, extraction: Extraction, text: str) -> User | None:
    if extraction.executor_username:
        found = get_user_by_username(session, extraction.executor_username)
        if found is not None:
            return found
    found: list[User] = []
    seen: set[UUID] = set()
    for mention in MENTION_RE.findall(text or ""):
        user = get_user_by_username(session, mention)
        if user is not None and user.id not in seen:
            seen.add(user.id)
            found.append(user)
    for user in find_users_by_alias(session, text or ""):
        if user.id not in seen:
            seen.add(user.id)
            found.append(user)
    if len(found) == 1:
        return found[0]
    return None


def _missing_fields(
    executor: User | None,
    deadline: datetime | None,
    expected_result: str | None,
    *,
    self_task: bool = False,
) -> list[str]:
    missing: list[str] = []
    if executor is None and not self_task:
        missing.append("executor")
    if deadline is None:
        missing.append("deadline")
    if not expected_result or len(expected_result.strip()) < 3:
        missing.append("expected_result")
    return missing


def _clarification_text(missing: list[str], extraction: Extraction) -> str:
    lines: list[str] = []
    if "executor" in missing:
        if extraction.executor_username:
            lines.append(
                f"Не нашёл @{extraction.executor_username.lstrip('@')} среди участников. "
                "Укажите @username или пусть человек напишет боту /start."
            )
        else:
            lines.append("Кому ставим задачу? Укажите @username сотрудника.")
    if "deadline" in missing:
        lines.append("Какой дедлайн? Нужны дата и время.")
    if "expected_result" in missing:
        lines.append("Что должно быть готово в результате? Опишите критерий приёмки.")
    if not lines and extraction.clarification_question:
        lines.append(extraction.clarification_question)
    return "❓ Нужно уточнить:\n" + "\n".join(f"• {line}" for line in lines)


def _executor_label(session, draft: TaskDraft) -> str:
    if draft.executor_id:
        user = session.get(User, draft.executor_id)
        if user is not None:
            if user.username:
                return f"{user.full_name} (@{user.username})"
            return user.full_name
    if draft.executor_username:
        return f"@{draft.executor_username.lstrip('@')}"
    return "не указан"


def _preview_text(session, draft: TaskDraft) -> str:
    lines = [
        "📋 Проверьте поручение",
        "",
        f"Задача: {draft.title or '—'}",
        f"Сотрудник: {_executor_label(session, draft)}",
        f"Дедлайн: {format_deadline(draft.deadline)}",
        f"Ожидали: {_short(draft.expected_result, 500) or '—'}",
    ]
    if draft.description:
        lines.append(f"Описание: {_short(draft.description, 500)}")
    if draft.source_context:
        lines.append(f"Контекст: «{_short(draft.source_context, 400)}»")
    return "\n".join(lines)


async def send_user_dm(
    bot: Bot,
    telegram_id: int,
    text: str,
    reply_markup=None,
    *,
    slot: str = "notice",
) -> int | None:
    return await ui.send_private(
        bot, telegram_id, text, slot=slot, reply_markup=reply_markup
    )


async def _notify_capture(
    bot: Bot,
    group_chat_id: int | None,
    executor_label: str,
    dm_ok: bool,
    author_tg: int | None = None,
) -> None:
    if group_chat_id is None:
        return
    if dm_ok:
        text = (
            f"⚡️ Поймал задачу для {executor_label}. "
            "Детали и подтверждение отправил руководителю в личку."
        )
    else:
        text = (
            f"⚡️ Поймал задачу для {executor_label}, но не могу написать "
            "руководителю в личку. Руководитель, нажмите /start в личке с ботом."
        )
    await ui.send_group(bot, group_chat_id, text, user_id=author_tg)


async def _draft_from_extraction(
    bot: Bot,
    *,
    manager_id: UUID,
    manager_tg: int,
    text: str,
    extraction: Extraction,
    team_chat_id: int | None,
    source_chat_id: int,
    source_message_id: int,
    source_context: str,
    group_chat_id: int | None,
    self_task: bool = False,
    group_user_id: int | None = None,
) -> str:
    with session_scope() as session:
        if self_task:
            executor = session.get(User, manager_id)
        else:
            executor = _resolve_executor(session, extraction, text)
        deadline = parse_deadline(extraction.deadline_iso, text)
        expected = extraction.expected_result
        missing = _missing_fields(executor, deadline, expected, self_task=self_task)
        question = _clarification_text(missing, extraction) if missing else None
        draft = create_draft(
            session,
            manager_id=manager_id,
            executor_id=executor.id if executor else None,
            executor_username=extraction.executor_username,
            team_chat_id=team_chat_id,
            title=extraction.title or _title_from(text),
            description=extraction.description or _short(text, 1000),
            deadline=deadline,
            expected_result=expected,
            source_chat_id=source_chat_id,
            source_message_id=source_message_id,
            source_context=source_context,
            missing_fields=missing,
            clarification_question=question,
            status=(
                DraftStatus.needs_clarification
                if missing
                else DraftStatus.pending_confirmation
            ),
        )
        draft_id = draft.id
        executor_label = _executor_label(session, draft)
        preview = None if missing else _preview_text(session, draft)

    if missing:
        message_id = await send_user_dm(bot, manager_tg, question or "")
        if message_id is not None:
            with session_scope() as session:
                draft = get_draft(session, draft_id)
                if draft is not None:
                    draft.clarification_message_id = message_id
        await _notify_capture(
            bot, group_chat_id, executor_label, message_id, group_user_id or manager_tg
        )
        return "clarify"

    dm_ok = await send_user_dm(
        bot,
        manager_tg,
        preview or "",
        reply_markup=draft_keyboard(draft_id),
        slot=f"draft:{draft_id}",
    )
    await _notify_capture(
        bot, group_chat_id, executor_label, dm_ok, group_user_id or manager_tg
    )
    return "preview"


async def process_text(
    bot: Bot,
    *,
    manager_id: UUID,
    text: str,
    source_chat_id: int,
    source_message_id: int,
    source_context: str | None = None,
    team_chat_id: int | None = None,
    group_chat_id: int | None = None,
    group_user_id: int | None = None,
    private: bool = False,
    force_task: bool = False,
) -> str:
    """Обработать склеенный текст. Возвращает статус для UX-сообщения."""
    clean = text.strip()
    if not clean:
        return "ignored"
    context = source_context or clean

    with session_scope() as session:
        manager = session.get(User, manager_id)
        if manager is None:
            return "not_found"
        manager_tg = manager.telegram_id

    extraction = None
    if force_task:
        is_task, is_self_task = True, False
    else:
        if hasattr(llm, "classify_and_extract"):
            classification, extraction = await llm.classify_and_extract(
                clean, context, now_iso()
            )
        else:
            classification = await llm.classify(clean, context)
        is_task = (
            classification.is_task
            and classification.confidence >= config.CLASSIFIER_MIN_CONFIDENCE
        )
        is_self_task = classification.is_self_task
    if not is_task:
        return "ignored"

    if extraction is None:
        extraction = await llm.extract(clean, context, now_iso())
    return await _draft_from_extraction(
        bot,
        manager_id=manager_id,
        manager_tg=manager_tg,
        text=clean,
        extraction=extraction,
        team_chat_id=team_chat_id,
        source_chat_id=source_chat_id,
        source_message_id=source_message_id,
        source_context=context,
        group_chat_id=group_chat_id,
        self_task=is_self_task,
        group_user_id=group_user_id,
    )


async def apply_clarification(bot: Bot, draft_id: UUID, text: str) -> str:
    with session_scope() as session:
        draft = get_draft(session, draft_id)
        if draft is None or draft.status != DraftStatus.needs_clarification:
            return "not_found"
        manager = session.get(User, draft.manager_id)
        if manager is None:
            return "not_found"
        manager_tg = manager.telegram_id
        context = f"{draft.source_context or ''}\nУточнение: {text}".strip()

    extraction = await llm.extract(text, context, now_iso())

    with session_scope() as session:
        draft = get_draft(session, draft_id)
        if draft is None:
            return "not_found"
        executor = _resolve_executor(session, extraction, context)
        if executor is None and draft.executor_id:
            executor = session.get(User, draft.executor_id)
        deadline = parse_deadline(extraction.deadline_iso, context) or draft.deadline
        expected = extraction.expected_result or draft.expected_result
        title = extraction.title or draft.title or _title_from(text)
        description = extraction.description or draft.description

        missing = _missing_fields(executor, deadline, expected)
        draft.executor_id = executor.id if executor else draft.executor_id
        draft.executor_username = extraction.executor_username or draft.executor_username
        draft.deadline = deadline
        draft.expected_result = expected
        draft.title = title
        draft.description = description
        draft.source_context = context
        draft.missing_fields = missing
        draft.clarification_question = (
            _clarification_text(missing, extraction) if missing else None
        )
        draft.status = (
            DraftStatus.needs_clarification
            if missing
            else DraftStatus.pending_confirmation
        )
        question = draft.clarification_question
        preview = None if missing else _preview_text(session, draft)

    if missing:
        message_id = await send_user_dm(bot, manager_tg, question or "")
        if message_id is not None:
            with session_scope() as session:
                draft = get_draft(session, draft_id)
                if draft is not None:
                    draft.clarification_message_id = message_id
        return "clarify"
    await send_user_dm(
        bot,
        manager_tg,
        preview or "",
        reply_markup=draft_keyboard(draft_id),
        slot=f"draft:{draft_id}",
    )
    return "preview"
