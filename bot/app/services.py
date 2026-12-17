"""Доменные операции бота. Не зависят от Telegram-транспорта."""
from __future__ import annotations

import secrets
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models import (
    DraftStatus,
    PendingAction,
    PendingContent,
    ProofKind,
    Task,
    TaskDraft,
    TaskProof,
    TaskStatus,
    TeamChat,
    TelegramLinkCode,
    User,
    UserRole,
)

ALLOWED_TRANSITIONS: dict[TaskStatus, set[TaskStatus]] = {
    TaskStatus.in_progress: {TaskStatus.blocked, TaskStatus.pending_acceptance},
    TaskStatus.blocked: {TaskStatus.in_progress, TaskStatus.pending_acceptance},
    TaskStatus.pending_acceptance: {TaskStatus.done, TaskStatus.in_progress},
    TaskStatus.done: set(),
}


class TaskTransitionError(ValueError):
    pass


def telegram_full_name(tg_user: Any) -> str:
    """Полное имя из объекта Telegram User (aiogram или упрощённый stub)."""
    parts = [
        getattr(tg_user, "first_name", None),
        getattr(tg_user, "last_name", None),
    ]
    name = " ".join(p.strip() for p in parts if p and p.strip())
    if name:
        return name
    username = getattr(tg_user, "username", None)
    if username:
        return username
    return str(getattr(tg_user, "id", "unknown"))


def upsert_user(
    session: Session,
    *,
    telegram_id: int,
    username: str | None = None,
    full_name: str | None = None,
    role: UserRole | None = None,
    default_role: UserRole = UserRole.executor,
) -> User:
    user = session.scalar(select(User).where(User.telegram_id == telegram_id))
    if user is None:
        user = User(
            telegram_id=telegram_id,
            username=username,
            full_name=full_name or str(telegram_id),
            role=role or default_role,
        )
        session.add(user)
    else:
        if username is not None:
            user.username = username
        if full_name:
            user.full_name = full_name
        if role is not None:
            user.role = role
    session.flush()
    return user


def get_user_by_telegram_id(session: Session, telegram_id: int) -> User | None:
    return session.scalar(select(User).where(User.telegram_id == telegram_id))


def get_user_by_username(session: Session, username: str) -> User | None:
    """Резолв @username → User. Username в Telegram регистронезависим."""
    clean = username.lstrip("@").strip().lower()
    if not clean:
        return None
    return session.scalar(
        select(User).where(func.lower(User.username) == clean)
    )


def register_team_chat(
    session: Session,
    *,
    chat_id: int,
    title: str | None,
    manager_id: UUID,
) -> TeamChat:
    chat = session.scalar(select(TeamChat).where(TeamChat.chat_id == chat_id))
    if chat is None:
        chat = TeamChat(chat_id=chat_id, title=title, manager_id=manager_id)
        session.add(chat)
    else:
        if title:
            chat.title = title
        chat.manager_id = manager_id
    session.flush()
    return chat


def get_team_chat(session: Session, chat_id: int) -> TeamChat | None:
    return session.scalar(select(TeamChat).where(TeamChat.chat_id == chat_id))


def create_task(
    session: Session,
    *,
    title: str,
    manager_id: UUID,
    executor_id: UUID,
    deadline: datetime,
    expected_result: str,
    description: str | None = None,
    team_chat_id: int | None = None,
    source_chat_id: int | None = None,
    source_message_id: int | None = None,
    source_context: str | None = None,
) -> Task:
    task = Task(
        title=title,
        description=description,
        manager_id=manager_id,
        executor_id=executor_id,
        team_chat_id=team_chat_id,
        deadline=deadline,
        expected_result=expected_result,
        source_chat_id=source_chat_id,
        source_message_id=source_message_id,
        source_context=source_context,
        status=TaskStatus.in_progress,
    )
    session.add(task)
    session.flush()
    return task


def transition_task(session: Session, task: Task, new_status: TaskStatus) -> Task:
    if new_status == task.status:
        return task
    if new_status not in ALLOWED_TRANSITIONS[task.status]:
        raise TaskTransitionError(
            f"Недопустимый переход статуса: {task.status.value} -> {new_status.value}"
        )
    task.status = new_status
    session.flush()
    return task


def add_task_proof(
    session: Session,
    *,
    task_id: UUID,
    author_id: UUID,
    kind: ProofKind = ProofKind.text,
    text_content: str | None = None,
    telegram_file_id: str | None = None,
    telegram_message_id: int | None = None,
) -> TaskProof:
    proof = TaskProof(
        task_id=task_id,
        author_id=author_id,
        kind=kind,
        text_content=text_content,
        telegram_file_id=telegram_file_id,
        telegram_message_id=telegram_message_id,
    )
    session.add(proof)
    session.flush()
    return proof


def create_draft(
    session: Session,
    *,
    manager_id: UUID,
    title: str | None,
    description: str | None,
    deadline: datetime | None,
    expected_result: str | None,
    executor_id: UUID | None = None,
    executor_username: str | None = None,
    team_chat_id: int | None = None,
    source_chat_id: int | None = None,
    source_message_id: int | None = None,
    source_context: str | None = None,
    missing_fields: list[str] | None = None,
    clarification_question: str | None = None,
    status: DraftStatus = DraftStatus.needs_clarification,
) -> TaskDraft:
    draft = TaskDraft(
        manager_id=manager_id,
        executor_id=executor_id,
        executor_username=executor_username,
        team_chat_id=team_chat_id,
        title=title,
        description=description,
        deadline=deadline,
        expected_result=expected_result,
        source_chat_id=source_chat_id,
        source_message_id=source_message_id,
        source_context=source_context,
        missing_fields=missing_fields or [],
        clarification_question=clarification_question,
        status=status,
    )
    session.add(draft)
    session.flush()
    return draft


def get_draft(session: Session, draft_id: UUID) -> TaskDraft | None:
    return session.get(TaskDraft, draft_id)


def get_open_draft_for_manager(session: Session, manager_id: UUID) -> TaskDraft | None:
    """Активный черновик, ожидающий уточнения от руководителя."""
    return session.scalar(
        select(TaskDraft)
        .where(
            TaskDraft.manager_id == manager_id,
            TaskDraft.status == DraftStatus.needs_clarification,
        )
        .order_by(TaskDraft.id.desc())
    )


def get_draft_by_clarification_message(
    session: Session, *, manager_id: UUID, message_id: int
) -> TaskDraft | None:
    return session.scalar(
        select(TaskDraft)
        .where(
            TaskDraft.manager_id == manager_id,
            TaskDraft.clarification_message_id == message_id,
            TaskDraft.status == DraftStatus.needs_clarification,
        )
        .order_by(TaskDraft.id.desc())
    )


def get_active_draft_for_manager(session: Session, manager_id: UUID) -> TaskDraft | None:
    return session.scalar(
        select(TaskDraft)
        .where(
            TaskDraft.manager_id == manager_id,
            TaskDraft.status.in_(
                [DraftStatus.needs_clarification, DraftStatus.pending_confirmation]
            ),
        )
        .order_by(TaskDraft.id.desc())
    )


def create_task_from_draft(session: Session, draft: TaskDraft) -> Task:
    if not draft.executor_id or not draft.deadline or not draft.expected_result:
        raise ValueError("Черновик неполный: нужны исполнитель, дедлайн и ожидаемый результат")
    task = create_task(
        session,
        title=draft.title or "Поручение",
        description=draft.description,
        manager_id=draft.manager_id,
        executor_id=draft.executor_id,
        team_chat_id=draft.team_chat_id,
        deadline=draft.deadline,
        expected_result=draft.expected_result,
        source_chat_id=draft.source_chat_id,
        source_message_id=draft.source_message_id,
        source_context=draft.source_context,
    )
    draft.status = DraftStatus.confirmed
    session.flush()
    return task


def get_user_aliases(session: Session) -> list[tuple[str, int | None]]:
    """Алиасы из web-схемы (read-only): (alias, telegram_id)."""
    tables = set(
        session.scalars(
            text(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = current_schema() "
                "AND table_name IN ('user_aliases', 'users')"
            )
        )
    )
    if tables != {"user_aliases", "users"}:
        return []
    has_telegram_id = session.scalar(
        text(
            "SELECT 1 FROM information_schema.columns "
            "WHERE table_schema = current_schema() "
            "AND table_name = 'users' AND column_name = 'telegram_id'"
        )
    )
    if has_telegram_id is None:
        return []
    rows = session.execute(
        text(
            "SELECT a.alias, u.telegram_id FROM user_aliases a "
            "JOIN users u ON u.id = a.user_id"
        )
    ).all()
    return [(alias, tg_id) for alias, tg_id in rows if alias]


def find_users_by_alias(session: Session, text_value: str) -> list[User]:
    """Пользователи бота, чей web-алиас встречается в тексте."""
    found: list[User] = []
    seen: set[UUID] = set()
    for alias, tg_id in get_user_aliases(session):
        if tg_id is None:
            continue
        if re.search(rf"(?iu)(?<!\w){re.escape(alias)}(?!\w)", text_value):
            user = get_user_by_telegram_id(session, tg_id)
            if user is not None and user.id not in seen:
                seen.add(user.id)
                found.append(user)
    return found


def get_tasks_for_checkin(
    session: Session, *, now: datetime, hours: int
) -> list[Task]:
    """Задачи в работе, где дедлайн ближе N часов и чек-ин ещё не отправлен."""
    return list(
        session.scalars(
            select(Task)
            .where(
                Task.status == TaskStatus.in_progress,
                Task.checkin_sent_at.is_(None),
                Task.deadline <= now + timedelta(hours=hours),
            )
            .order_by(Task.deadline)
        )
    )


def get_active_tasks(session: Session, manager_id: UUID | None = None) -> list[Task]:
    """Задачи в работе — для принудительного чек-ина (можно в рамках руководителя)."""
    query = select(Task).where(Task.status == TaskStatus.in_progress)
    if manager_id is not None:
        query = query.where(Task.manager_id == manager_id)
    return list(session.scalars(query.order_by(Task.deadline)))


def get_active_task_for_executor(session: Session, executor_id: UUID) -> Task | None:
    """Самая близкая незакрытая задача исполнителя."""
    return session.scalar(
        select(Task)
        .where(
            Task.executor_id == executor_id,
            Task.status.in_([TaskStatus.in_progress, TaskStatus.blocked]),
        )
        .order_by(Task.deadline)
    )


def get_active_tasks_for_executor(session: Session, executor_id: UUID) -> list[Task]:
    """Все незакрытые задачи исполнителя, ближайшие по сроку сверху."""
    return list(
        session.scalars(
            select(Task)
            .where(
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
        )
    )


def request_deadline_change(
    session: Session, task: Task, *, new_deadline: datetime, reason: str
) -> None:
    task.requested_deadline = new_deadline
    task.request_reason = reason or None
    session.flush()


def approve_deadline_change(
    session: Session, task: Task
) -> tuple[datetime, datetime] | None:
    if task.requested_deadline is None:
        return None
    old = task.deadline
    task.deadline = task.requested_deadline
    task.checkin_sent_at = None
    task.requested_deadline = None
    task.request_reason = None
    session.flush()
    return old, task.deadline


def reject_deadline_change(session: Session, task: Task) -> None:
    task.requested_deadline = None
    task.request_reason = None
    session.flush()


def shift_deadline(session: Session, task: Task, *, days: int) -> datetime:
    task.deadline = task.deadline + timedelta(days=days)
    # Новый срок — новый чек-ин.
    task.checkin_sent_at = None
    session.flush()
    return task.deadline


PENDING_ACTION_TTL = timedelta(hours=1)


def clear_pending_action(session: Session, user_id: UUID) -> None:
    for row in session.scalars(
        select(PendingAction).where(PendingAction.user_id == user_id)
    ):
        session.delete(row)
    session.flush()


def set_pending_action(
    session: Session, *, user_id: UUID, action: str, task_id: UUID
) -> None:
    """Запомнить, что ждём ответ на кнопку; одно ожидание на пользователя."""
    clear_pending_action(session, user_id)
    session.add(
        PendingAction(user_id=user_id, action=action, task_id=task_id)
    )
    session.flush()


def get_pending_action(session: Session, user_id: UUID) -> str | None:
    """Название ожидаемого действия без сброса; устаревшее ожидание игнорируется."""
    row = session.scalar(
        select(PendingAction)
        .where(PendingAction.user_id == user_id)
        .order_by(PendingAction.id.desc())
    )
    if row is None:
        return None
    if datetime.now(timezone.utc) - row.created_at > PENDING_ACTION_TTL:
        return None
    return row.action


def pop_pending_action(session: Session, user_id: UUID) -> tuple[str, UUID] | None:
    row = session.scalar(
        select(PendingAction)
        .where(PendingAction.user_id == user_id)
        .order_by(PendingAction.id.desc())
    )
    if row is None:
        return None
    action, task_id, created_at = row.action, row.task_id, row.created_at
    session.delete(row)
    session.flush()
    if datetime.now(timezone.utc) - created_at > PENDING_ACTION_TTL:
        return None
    return action, task_id


def set_pending_content(
    session: Session,
    *,
    user_id: UUID,
    action: str,
    text: str,
    kind: ProofKind,
    file_id: str | None = None,
) -> None:
    """Запомнить контент до выбора задачи; одно ожидание на пользователя."""
    for row in session.scalars(
        select(PendingContent).where(PendingContent.user_id == user_id)
    ):
        session.delete(row)
    session.add(
        PendingContent(
            user_id=user_id,
            action=action,
            text=text,
            kind=kind.value,
            file_id=file_id,
        )
    )
    session.flush()


def pop_pending_content(
    session: Session, user_id: UUID
) -> tuple[str, str, ProofKind, str | None] | None:
    row = session.scalar(
        select(PendingContent)
        .where(PendingContent.user_id == user_id)
        .order_by(PendingContent.id.desc())
    )
    if row is None:
        return None
    action, text, kind, file_id, created_at = (
        row.action,
        row.text or "",
        ProofKind(row.kind),
        row.file_id,
        row.created_at,
    )
    session.delete(row)
    session.flush()
    if datetime.now(timezone.utc) - created_at > PENDING_ACTION_TTL:
        return None
    return action, text, kind, file_id


TELEGRAM_LINK_CODE_TTL = timedelta(hours=1)


def create_telegram_link_code(
    session: Session, *, telegram_id: int, now: datetime | None = None
) -> TelegramLinkCode:
    """Создать одноразовый 6-значный код привязки Telegram на 1 час."""
    now = now or datetime.now(timezone.utc)
    for _ in range(20):
        code = f"{secrets.randbelow(10**6):06d}"
        exists = session.scalar(
            select(TelegramLinkCode.id).where(TelegramLinkCode.code == code)
        )
        if exists is None:
            link = TelegramLinkCode(
                code=code,
                telegram_id=telegram_id,
                expires_at=now + TELEGRAM_LINK_CODE_TTL,
                created_at=now,
            )
            session.add(link)
            session.flush()
            return link
    raise RuntimeError("Не удалось сгенерировать уникальный код привязки")
