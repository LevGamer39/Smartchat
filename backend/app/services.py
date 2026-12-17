"""Доменные операции web-части: задачи, переходы статусов, выдача для UI."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import config, mail
from app.models import (
    PersonalNote,
    Project,
    Task,
    TaskEvent,
    TaskStatus,
    TaskSubmission,
    TelegramLinkCode,
    User,
    UserAlias,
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
    TaskStatus.blocked: "Приостановлено",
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
    TaskStatus.revision: {
        TaskStatus.pending_acceptance,
        TaskStatus.in_progress,
        TaskStatus.blocked,
    },
    TaskStatus.done: set(),
}


class TaskTransitionError(ValueError):
    pass


class TaskPermissionError(ValueError):
    pass


class AccountActionError(ValueError):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def is_manager(user: User) -> bool:
    return user.role == UserRole.manager


def can_view_task(user: User, task: Task) -> bool:
    return is_manager(user) or task.employee_id == user.id


def allowed_next_statuses(task: Task, user: User | None) -> list[TaskStatus]:
    if task.status == TaskStatus.done:
        return []
    if user is None:
        return sorted(ALLOWED_TRANSITIONS[task.status], key=lambda item: item.value)
    if is_manager(user):
        return sorted(ALLOWED_TRANSITIONS[task.status], key=lambda item: item.value)
    if task.employee_id != user.id:
        return []
    # Приёмку и возврат на доработку выполняет только руководитель.
    if task.status == TaskStatus.pending_acceptance:
        return []
    return sorted(ALLOWED_TRANSITIONS[task.status], key=lambda item: item.value)


def ui_status(task: Task) -> str:
    """Код статуса для UI: просрочка выводится из дедлайна, а не хранится.

    Просроченными считаем только задачи в работе: у приостановленной задачи
    и приёмки свой сигнал, и он важнее срока.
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


def authorize_status_change(
    user: User,
    task: Task,
    status: TaskStatus | None,
) -> None:
    if not can_view_task(user, task) or (
        not is_manager(user) and task.employee_id != user.id
    ):
        raise TaskPermissionError("Нет доступа к поручению")
    if status is None:
        return
    if not is_manager(user) and status in {TaskStatus.done, TaskStatus.revision}:
        raise TaskPermissionError("Статус приёмки меняет только руководитель")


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
        elif status == TaskStatus.blocked:
            task.status_description = comment
            record_event(db, task, f"Приостановлено · {comment}", author)
            task.updated_at = utcnow()
            return task
        record_event(db, task, comment, author)
    if status is None and comment is None:
        raise TaskTransitionError("Нужен новый статус или комментарий")
    task.updated_at = utcnow()
    return task


def submit_result(
    db: Session,
    task: Task,
    *,
    author: User,
    comment: str | None = None,
    link: str | None = None,
    file_name: str | None = None,
    stored_name: str | None = None,
) -> TaskSubmission:
    if not can_view_task(author, task) or (
        not is_manager(author) and task.employee_id != author.id
    ):
        raise TaskPermissionError("Нет доступа к поручению")
    if task.status not in {
        TaskStatus.in_progress,
        TaskStatus.blocked,
        TaskStatus.revision,
    }:
        raise TaskTransitionError("Результат уже на приёмке или поручение закрыто")
    comment = (comment or "").strip() or None
    link = (link or "").strip() or None
    file_name = (file_name or "").strip() or None
    if not any((comment, link, file_name)):
        raise TaskTransitionError("Добавьте комментарий, ссылку или файл")
    if task.status != TaskStatus.pending_acceptance:
        transition_task(db, task, status=TaskStatus.pending_acceptance, author=author)
    submission = TaskSubmission(
        task_id=task.id,
        author_id=author.id,
        comment=comment,
        link=link,
        file_name=file_name,
        stored_name=stored_name,
    )
    db.add(submission)
    db.flush()
    task.submitted_result = comment or file_name or link
    if file_name:
        task.submitted_file = file_name
    record_event(
        db,
        task,
        "Результат отправлен на приёмку" + (f" · {file_name}" if file_name else ""),
        author,
    )
    task.updated_at = utcnow()
    return submission


def _format_dt(value: datetime | None) -> str:
    if value is None:
        return "без срока"
    return value.astimezone(timezone.utc).strftime("%d.%m.%Y %H:%M UTC")


def request_deadline_change(
    db: Session,
    task: Task,
    *,
    author: User,
    deadline: datetime,
    reason: str,
) -> Task:
    if task.employee_id != author.id:
        raise TaskPermissionError("Запросить перенос может только исполнитель")
    if task.status == TaskStatus.done:
        raise TaskTransitionError("Поручение уже закрыто")
    if task.requested_deadline is not None:
        raise TaskTransitionError("Запрос на перенос уже отправлен")
    now = datetime.now(timezone.utc)
    if deadline <= now:
        raise TaskTransitionError("Новый срок должен быть позже текущего времени")
    if task.deadline is not None and deadline <= task.deadline:
        raise TaskTransitionError("Новый срок должен быть позже действующего срока")
    task.requested_deadline = deadline
    task.request_reason = reason
    record_event(
        db,
        task,
        f"Запрос переноса на {_format_dt(deadline)} · {reason}",
        author,
    )
    task.updated_at = utcnow()
    return task


def decide_deadline_change(
    db: Session,
    task: Task,
    *,
    manager: User,
    approve: bool,
    comment: str | None = None,
) -> Task:
    if not is_manager(manager):
        raise TaskPermissionError("Решение по переносу принимает только руководитель")
    if task.requested_deadline is None:
        raise TaskTransitionError("Нет активного запроса на перенос")
    old = task.deadline
    requested = task.requested_deadline
    reason = (comment or "").strip()
    if approve:
        task.deadline = requested
        text = f"Перенос согласован: срок изменён с {_format_dt(old)} на {_format_dt(requested)}"
    else:
        text = f"Перенос отклонён: действует срок {_format_dt(old)}"
    if reason:
        text += f" · {reason}"
    task.requested_deadline = None
    task.request_reason = None
    record_event(db, task, text, manager)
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
        "work_start": user.work_start or "09:00",
        "work_end": user.work_end or "18:00",
        "aliases": [item.alias for item in user.aliases],
    }


def serialize_submission(submission: TaskSubmission) -> dict:
    return {
        "id": str(submission.id),
        "comment": submission.comment,
        "link": submission.link,
        "file_name": submission.file_name,
        "created_at": submission.created_at.isoformat(),
        "author": submission.author.full_name if submission.author else None,
        "download_url": (
            f"/api/tasks/{submission.task_id}/submissions/{submission.id}/file"
            if submission.stored_name
            else None
        ),
    }


def serialize_task(task: Task, user: User | None = None) -> dict:
    return {
        "id": str(task.id),
        "title": task.name,
        "description": task.description,
        "project_id": str(task.project_id),
        "project": task.project.name if task.project else "",
        "owner_id": str(task.employee_id) if task.employee_id else None,
        "owner": task.employee.full_name if task.employee else "",
        "author_id": str(task.author_id) if task.author_id else None,
        "author": task.author.full_name if task.author else None,
        "created_at": task.created_at.isoformat(),
        "deadline": task.deadline.isoformat() if task.deadline else None,
        "status": ui_status(task),
        "status_raw": task.status.value,
        "next_statuses": [status.value for status in allowed_next_statuses(task, user)],
        "expected_result": task.expected_result,
        "reason": task.status_description,
        "comment": task.revision_comment,
        "submitted_result": task.submitted_result,
        "submitted_file": task.submitted_file,
        "requested_deadline": (
            task.requested_deadline.isoformat() if task.requested_deadline else None
        ),
        "request_reason": task.request_reason,
        "submissions": [serialize_submission(item) for item in task.submissions],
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


def serialize_note(note: PersonalNote) -> dict:
    return {
        "id": str(note.id),
        "title": note.title,
        "remind_at": note.remind_at.isoformat() if note.remind_at else None,
        "done": note.done,
        "created_at": note.created_at.isoformat(),
        "updated_at": note.updated_at.isoformat(),
    }


def list_personal_notes(db: Session, user: User) -> list[PersonalNote]:
    return list(
        db.scalars(
            select(PersonalNote)
            .where(PersonalNote.user_id == user.id)
            .order_by(PersonalNote.created_at, PersonalNote.id)
        ).all()
    )


def create_personal_note(
    db: Session,
    user: User,
    *,
    title: str,
    remind_at: datetime | None = None,
    done: bool = False,
) -> PersonalNote:
    note = PersonalNote(
        user_id=user.id, title=title.strip(), remind_at=remind_at, done=done
    )
    db.add(note)
    db.flush()
    return note


def update_personal_note(
    db: Session,
    user: User,
    note_id: UUID,
    *,
    title: str | None = None,
    remind_at: datetime | None = None,
    remind_at_set: bool = False,
    done: bool | None = None,
) -> PersonalNote | None:
    note = db.scalar(
        select(PersonalNote).where(
            PersonalNote.id == note_id, PersonalNote.user_id == user.id
        )
    )
    if note is None:
        return None
    if title is not None:
        note.title = title.strip()
    if remind_at_set:
        note.remind_at = remind_at
    if done is not None:
        note.done = done
    note.updated_at = utcnow()
    return note


def delete_personal_note(db: Session, user: User, note_id: UUID) -> bool:
    note = db.scalar(
        select(PersonalNote).where(
            PersonalNote.id == note_id, PersonalNote.user_id == user.id
        )
    )
    if note is None:
        return False
    db.delete(note)
    return True


def build_bootstrap(db: Session, user: User) -> dict:
    """Всё, что нужно любой странице за один запрос.

    Руководитель видит всю команду; сотрудник — только свои поручения,
    связанные с ними проекты и свой профиль.
    """
    if is_manager(user):
        tasks = list(db.scalars(select(Task).order_by(Task.created_at, Task.id)).all())
        projects = list(db.scalars(select(Project).order_by(Project.name)).all())
        team = list(db.scalars(select(User).order_by(User.created_at, User.id)).all())
    else:
        tasks = list(
            db.scalars(
                select(Task)
                .where(Task.employee_id == user.id)
                .order_by(Task.created_at, Task.id)
            ).all()
        )
        project_ids = {task.project_id for task in tasks}
        projects = (
            list(
                db.scalars(
                    select(Project)
                    .where(Project.id.in_(project_ids))
                    .order_by(Project.name)
                ).all()
            )
            if project_ids
            else []
        )
        team = [user]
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
        "tasks": [serialize_task(task, user) for task in tasks],
        "notes": [serialize_note(note) for note in list_personal_notes(db, user)],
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


def request_password_reset(db: Session, email: str) -> None:
    """Публичный запрос сброса: письмо уходит только существующей почте."""
    target = _normalize_email(email)
    user = db.scalar(select(User).where(func.lower(User.email) == target))
    if user is None or not user.email:
        return
    token = create_action_token(
        user.id, PASSWORD_RESET_TOKEN, password_hash=user.password_hash
    )
    link = f"{config.PUBLIC_URL}/reset-password?token={token}"
    body = (
        f"Здравствуйте, {user.first_name}!\n\n"
        f"Для сброса пароля перейдите по ссылке:\n{link}\n\n"
        "Ссылка действует 24 часа. Если вы не запрашивали сброс, "
        "просто проигнорируйте это письмо."
    )
    try:
        mail.send_email(user.email, "Сброс пароля SmartChat", body)
    except mail.EmailDeliveryError:
        # Ответ всегда 202: по ошибке доставки нельзя понять, есть ли аккаунт.
        logger.warning("Не удалось отправить сброс пароля на %s", user.email, exc_info=True)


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


def unlink_telegram(db: Session, user: User) -> User:
    if user.telegram_id is None:
        raise AccountActionError("Telegram не подключён")
    user.telegram_id = None
    db.commit()
    db.refresh(user)
    _notify(
        user.email,
        "Telegram отвязан от SmartChat",
        f"Здравствуйте, {user.first_name}!\n\n"
        "Telegram отвязан от вашего аккаунта SmartChat.\n"
        "Если это были не вы, свяжитесь с администратором.",
    )
    return user


def update_profile(db: Session, user: User, payload) -> User:
    data = payload.model_dump(exclude_unset=True)
    start = data.get("work_start") or user.work_start
    end = data.get("work_end") or user.work_end
    if start == end:
        raise AccountActionError("Начало и конец рабочего дня должны различаться", 422)
    if "first_name" in data and data["first_name"] is not None:
        user.first_name = data["first_name"]
    if "last_name" in data and data["last_name"] is not None:
        user.last_name = data["last_name"]
    if "role_description" in data:
        user.role_description = data["role_description"]
    if "work_start" in data and data["work_start"]:
        user.work_start = data["work_start"]
    if "work_end" in data and data["work_end"]:
        user.work_end = data["work_end"]
    if "aliases" in data and data["aliases"] is not None:
        for alias in list(user.aliases):
            db.delete(alias)
        db.flush()
        for value in data["aliases"]:
            db.add(UserAlias(user_id=user.id, alias=value))
    db.commit()
    db.refresh(user)
    return user
