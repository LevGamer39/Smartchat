"""Доменные операции web-части: задачи, переходы статусов, выдача для UI."""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Project, Task, TaskEvent, TaskStatus, User, UserRole, utcnow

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
