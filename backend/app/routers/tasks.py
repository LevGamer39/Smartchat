"""Поручения: создание и смена статуса."""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Project, Task, User
from app.schemas import TaskCreateIn, TaskStatusIn
from app.security import CurrentUser
from app.services import (
    TaskTransitionError,
    create_task,
    serialize_task,
    transition_task,
)

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


@router.post("", status_code=status.HTTP_201_CREATED)
def create(
    payload: TaskCreateIn, user: CurrentUser, db: Session = Depends(get_db)
) -> dict:
    if db.get(Project, payload.project_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Проект не найден")
    if payload.employee_id is not None and db.get(User, payload.employee_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Исполнитель не найден"
        )
    task = create_task(
        db,
        name=payload.name,
        description=payload.description,
        employee_id=payload.employee_id,
        project_id=payload.project_id,
        deadline=payload.deadline,
        expected_result=payload.expected_result,
        author=user,
    )
    db.commit()
    db.refresh(task)
    return serialize_task(task)


@router.post("/{task_id}/status")
def set_status(
    task_id: UUID,
    payload: TaskStatusIn,
    user: CurrentUser,
    db: Session = Depends(get_db),
) -> dict:
    task = db.get(Task, task_id)
    if task is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Поручение не найдено"
        )
    try:
        transition_task(
            db, task, status=payload.status, comment=payload.comment, author=user
        )
    except TaskTransitionError as error:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from None
    db.commit()
    db.refresh(task)
    return serialize_task(task)
