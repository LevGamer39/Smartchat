"""Доменные операции web-части: задачи, переходы статусов, выдача для UI."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import config, mail
from app.models import (
    Project,
    Task,
    TaskEvent,
    TaskStatus,
    TelegramLinkCode,
    User,
    UserRole,
    utcnow,
)
from app.security import (
    ActionTokenError,
    create_action_token,
    decode_action_token,
    hash_password,
    password_fingerprint,
    verify_password,
)

# Подписи для истории и UI.
STATUS_LABELS: dict[TaskStatus, str] = {
    TaskStatus.in_progress: "В работе",
    TaskStatus.blocked: "Есть препятствие",
    TaskStatus.pending_acceptance: "На приёмке",
    TaskStatus.revision: "На доработке",
    TaskStatus.done: "Принято",
}

# Коды статусов, которые ждёт frontend (badge/work, badge/block, ...).
UI_STATUS: dict[TaskStatus, str] = {
    TaskStatus.in_progress: "work",
    TaskStatus.blocked: "block",
    TaskStatus.pending_acceptance: "review",
    TaskStatus.revision: "revision",
    TaskStatus.done: "done",
}

ALLOWED_TRANSITIONS: dict[TaskStatus, set[TaskStatus]] = {
    TaskStatus.in_progress: {TaskStatus.blocked, TaskStatus.pending_acceptance},
    TaskStatus.blocked: {TaskStatus.in_progress, TaskStatus.pending_acceptance},
    TaskStatus.pending_acceptance: {TaskStatus.done, TaskStatus.revision},
    TaskStatus.revision: {TaskStatus.pending_acceptance, TaskStatus.in_progress},
    TaskStatus.done: set(),
}


class TaskTransitionError(ValueError):
    pass


class AccountActionError(ValueError):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def ui_status(task: Task) -> str:
    """Код статуса для UI: просрочка выводится из дедлайна, а не хранится.

    Просроченными считаем только задачи в работе: у блокера и приёмки свой
    сигнал, и он важнее срока.
    """
    if (
        task.status == TaskStatus.in_progress
        and task.deadline is not None
        and task.deadline < datetime.now(timezone.utc)
    ):
        return "late"
    return UI_STATUS[task.status]


def record_event(
    db: Session, task: Task, text: str, author: User | None = None
) -> TaskEvent:
    event = TaskEvent(task_id=task.id, author_id=author.id if author else None, text=text)
    db.add(event)
    return event


def create_task(
    db: Session,
    *,
    name: str,
    project_id: UUID,
    author: User | None,
    employee_id: UUID | None = None,
    description: str | None = None,
    deadline: datetime | None = None,
    expected_result: str | None = None,
) -> Task:
    task = Task(
        name=name,
        description=description,
        author_id=author.id if author else None,
        employee_id=employee_id,
        project_id=project_id,
        deadline=deadline,
        expected_result=expected_result,
        status=TaskStatus.in_progress,
    )
    db.add(task)
    db.flush()  # id и created_at нужны до записи события
    record_event(db, task, "Поручение создано", author)
    return task


def transition_task(
    db: Session,
    task: Task,
    *,
    status: TaskStatus | None = None,
    comment: str | None = None,
    author: User | None = None,
) -> Task:
    """Меняет статус по матрице переходов и пишет историю.

    ``comment`` без ``status`` — уточнение: статус не меняется, но строка
    истории появляется.
    """
    comment = (comment or "").strip() or None
    if status is not None and status != task.status:
        if status not in ALLOWED_TRANSITIONS[task.status]:
            raise TaskTransitionError(
                f"Нельзя перейти из «{STATUS_LABELS[task.status]}» "
                f"в «{STATUS_LABELS[status]}»"
            )
        previous = STATUS_LABELS[task.status]
        task.status = status
        record_event(
            db,
            task,
            f"Статус: {previous} → {STATUS_LABELS[status]}",
            author,
        )
    if comment:
        if status == TaskStatus.revision:
            task.revision_comment = comment
        record_event(db, task, comment, author)
    if status is None and comment is None:
        raise TaskTransitionError("Нужен новый статус или комментарий")
    task.updated_at = utcnow()
    return task


def serialize_user(user: User) -> dict:
    return {
        "id": str(user.id),
        "login": user.login,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "full_name": user.full_name,
        "email": user.email,
        "telegram_id": user.telegram_id,
        "tg_username": user.tg_username,
        "role": user.role.value,
        "role_description": user.role_description,
    }


def serialize_task(task: Task) -> dict:
    return {
        "id": str(task.id),
        "title": task.name,
        "description": task.description,
        "project_id": str(task.project_id),
        "project": task.project.name if task.project else "",
        "owner_id": str(task.employee_id) if task.employee_id else None,
        "owner": task.employee.full_name if task.employee else "",
        "deadline": task.deadline.isoformat() if task.deadline else None,
        "status": ui_status(task),
        "expected_result": task.expected_result,
        "reason": task.status_description,
        "comment": task.revision_comment,
        "submitted_result": task.submitted_result,
        "submitted_file": task.submitted_file,
        "events": [
            {
                "text": event.text,
                "created_at": event.created_at.isoformat(),
                "author": event.author.full_name if event.author else None,
            }
            for event in task.events
        ],
        "updated_at": task.updated_at.isoformat(),
    }


def build_bootstrap(db: Session, user: User) -> dict:
    """Всё, что нужно любой странице за один запрос.

    Задач и сотрудников немного (командный трекер), поэтому отдаём полный
    список: страницы фильтруют его на клиенте, как в макете.
    """
    tasks = db.scalars(select(Task).order_by(Task.created_at, Task.id)).all()
    projects = db.scalars(select(Project).order_by(Project.name)).all()
    team = db.scalars(select(User).order_by(User.created_at, User.id)).all()
    updated_at = max((task.updated_at for task in tasks), default=utcnow())
    return {
        "user": serialize_user(user),
        "projects": [{"id": str(project.id), "name": project.name} for project in projects],
        "team": [
            {
                "id": str(member.id),
                "full_name": member.full_name,
                "role_description": member.role_description,
                "role": member.role.value,
            }
            for member in team
        ],
        "tasks": [serialize_task(task) for task in tasks],
        "updated_at": updated_at.isoformat(),
    }


def default_role_description(role: UserRole) -> str:
    return "Руководитель" if role == UserRole.manager else "Сотрудник"


EMAIL_CHANGE_TOKEN = "email_change"
PASSWORD_RESET_TOKEN = "password_reset"

logger = logging.getLogger(__name__)


def _normalize_email(email: str) -> str:
    return email.strip().lower()


def _notify(email: str | None, subject: str, body: str) -> None:
    """Уведомление после уже совершённого действия: ошибка письма не откатывает его."""
    if not email:
        return
    try:
        mail.send_email(email, subject, body)
    except mail.EmailDeliveryError:
        logger.warning("Не удалось отправить уведомление на %s", email, exc_info=True)


def request_email_change(db: Session, user: User, email: str) -> None:
    target = _normalize_email(email)
    if user.email == target:
        raise AccountActionError("Эта почта уже указана")
    existing = db.scalar(select(User).where(User.email == target))
    if existing is not None and existing.id != user.id:
        raise AccountActionError("Почта уже используется", 409)
    token = create_action_token(user.id, EMAIL_CHANGE_TOKEN, email=target)
    link = f"{config.PUBLIC_URL}/confirm-email?token={token}"
    body = (
        f"Здравствуйте, {user.first_name}!\n\n"
        f"Подтвердите почту {target}, перейдя по ссылке:\n{link}\n\n"
        "Ссылка действует 24 часа."
    )
    mail.send_email(target, "Подтверждение почты SmartChat", body)


def confirm_email_change(db: Session, user: User, token: str) -> User:
    try:
        payload = decode_action_token(token, EMAIL_CHANGE_TOKEN)
    except ActionTokenError as exc:
        raise AccountActionError(str(exc)) from None
    if payload["sub"] != str(user.id):
        raise AccountActionError(
            "Ссылка относится к другому аккаунту. Войдите в нужный аккаунт и запросите письмо заново.",
            403,
        )
    target = _normalize_email(payload.get("email") or "")
    if not target:
        raise AccountActionError("Ссылка недействительна или истекла")
    existing = db.scalar(
        select(User).where(User.email == target, User.id != user.id)
    )
    if existing is not None:
        raise AccountActionError("Почта уже используется", 409)
    old_email = user.email
    user.email = target
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AccountActionError("Почта уже используется", 409) from None
    db.refresh(user)
    _notify(
        old_email,
        "Почта SmartChat изменена",
        f"Здравствуйте, {user.first_name}!\n\n"
        f"Почта вашего аккаунта SmartChat изменена на {target}.\n"
        "Если это были не вы, свяжитесь с администратором.",
    )
    return user


def request_password_change(db: Session, user: User, current_password: str) -> None:
    if not verify_password(current_password, user.password_hash):
        raise AccountActionError("Неверный текущий пароль")
    if not user.email:
        raise AccountActionError("Сначала добавьте и подтвердите почту")
    token = create_action_token(
        user.id, PASSWORD_RESET_TOKEN, password_hash=user.password_hash
    )
    link = f"{config.PUBLIC_URL}/reset-password?token={token}"
    body = (
        f"Здравствуйте, {user.first_name}!\n\n"
        f"Для смены пароля перейдите по ссылке:\n{link}\n\n"
        "Ссылка действует 24 часа. Если вы не запрашивали смену пароля, "
        "просто проигнорируйте это письмо."
    )
    mail.send_email(user.email, "Смена пароля SmartChat", body)


def confirm_password_change(db: Session, token: str, new_password: str) -> User:
    try:
        payload = decode_action_token(token, PASSWORD_RESET_TOKEN)
    except ActionTokenError as exc:
        raise AccountActionError(str(exc)) from None
    user = db.get(User, UUID(payload["sub"]))
    if user is None:
        raise AccountActionError("Ссылка недействительна или истекла")
    if payload.get("pw") != password_fingerprint(user.password_hash):
        raise AccountActionError("Ссылка уже использована или недействительна")
    user.password_hash = hash_password(new_password)
    db.commit()
    db.refresh(user)
    _notify(
        user.email,
        "Пароль SmartChat изменён",
        f"Здравствуйте, {user.first_name}!\n\n"
        "Пароль вашего аккаунта SmartChat изменён.\n"
        "Если это были не вы, немедленно свяжитесь с администратором.",
    )
    return user


def link_telegram(db: Session, user: User, code: str) -> User:
    link = db.scalar(
        select(TelegramLinkCode)
        .where(TelegramLinkCode.code == code)
        .with_for_update()
    )
    if link is None or link.used_at is not None or link.expires_at <= utcnow():
        raise AccountActionError("Код недействителен или истёк")
    existing = db.scalar(
        select(User).where(
            User.telegram_id == link.telegram_id, User.id != user.id
        )
    )
    if existing is not None:
        raise AccountActionError(
            "Этот Telegram уже привязан к другому аккаунту", 409
        )
    link.used_at = utcnow()
    user.telegram_id = link.telegram_id
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AccountActionError(
            "Этот Telegram уже привязан к другому аккаунту", 409
        ) from None
    db.refresh(user)
    _notify(
        user.email,
        "Telegram привязан к SmartChat",
        f"Здравствуйте, {user.first_name}!\n\n"
        f"К вашему аккаунту SmartChat привязан Telegram (ID: {user.telegram_id}).\n"
        "Если это были не вы, свяжитесь с администратором.",
    )
    return user
