"""Поручения: создание, статусы, результат, перенос срока и файлы."""
from __future__ import annotations

import os
import uuid
from pathlib import Path
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app import config
from app.database import get_db
from app.models import Project, Task, TaskSubmission, User
from app.schemas import DeadlineDecisionIn, DeadlineRequestIn, TaskCreateIn, TaskStatusIn
from app.security import CurrentUser
from app.services import (
    TaskPermissionError,
    TaskTransitionError,
    authorize_status_change,
    can_view_task,
    create_task,
    decide_deadline_change,
    is_manager,
    request_deadline_change,
    serialize_task,
    submit_result,
    transition_task,
)

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


def _task_or_404(db: Session, task_id: UUID) -> Task:
    task = db.get(Task, task_id)
    if task is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Поручение не найдено"
        )
    return task


def _visible_task(db: Session, task_id: UUID, user: User) -> Task:
    task = _task_or_404(db, task_id)
    if not can_view_task(user, task):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Нет доступа к поручению"
        )
    return task


@router.post("", status_code=status.HTTP_201_CREATED)
def create(
    payload: TaskCreateIn, user: CurrentUser, db: Session = Depends(get_db)
) -> dict:
    if not is_manager(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Создавать поручения может только руководитель",
        )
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
    return serialize_task(task, user)


@router.post("/{task_id}/status")
def set_status(
    task_id: UUID,
    payload: TaskStatusIn,
    user: CurrentUser,
    db: Session = Depends(get_db),
) -> dict:
    task = _visible_task(db, task_id, user)
    try:
        authorize_status_change(user, task, payload.status)
        transition_task(
            db, task, status=payload.status, comment=payload.comment, author=user
        )
    except TaskPermissionError as error:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(error)
        ) from None
    except TaskTransitionError as error:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from None
    db.commit()
    db.refresh(task)
    return serialize_task(task, user)


def _stored_upload(upload: UploadFile) -> tuple[str, str]:
    """Читает файл с ограничением размера и кладёт его под случайным именем."""
    original = os.path.basename(upload.filename or "").strip()
    if not original:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Выберите файл",
        )
    data = upload.file.read(config.MAX_UPLOAD_BYTES + 1)
    if len(data) > config.MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Файл больше 20 МБ",
        )
    if not data:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Файл пустой",
        )
    suffix = Path(original).suffix[:20]
    stored = f"{uuid.uuid4().hex}{suffix}"
    directory = Path(config.UPLOAD_DIR)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / stored).write_bytes(data)
    return original[:255], stored


@router.post("/{task_id}/result")
def submit(
    task_id: UUID,
    user: CurrentUser,
    db: Session = Depends(get_db),
    comment: str | None = Form(default=None),
    link: str | None = Form(default=None),
    file: UploadFile | None = File(default=None),
) -> dict:
    task = _visible_task(db, task_id, user)
    file_name = stored_name = None
    if file is not None and file.filename:
        file_name, stored_name = _stored_upload(file)
    try:
        submit_result(
            db,
            task,
            author=user,
            comment=comment,
            link=link,
            file_name=file_name,
            stored_name=stored_name,
        )
    except TaskPermissionError as error:
        db.rollback()
        if stored_name:
            (Path(config.UPLOAD_DIR) / stored_name).unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(error)
        ) from None
    except TaskTransitionError as error:
        db.rollback()
        if stored_name:
            (Path(config.UPLOAD_DIR) / stored_name).unlink(missing_ok=True)
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from None
    db.commit()
    db.refresh(task)
    return serialize_task(task, user)


@router.get("/{task_id}/submissions/{submission_id}/file")
def submission_file(
    task_id: UUID,
    submission_id: UUID,
    user: CurrentUser,
    db: Session = Depends(get_db),
) -> FileResponse:
    task = _visible_task(db, task_id, user)
    submission = db.get(TaskSubmission, submission_id)
    if submission is None or submission.task_id != task.id or not submission.stored_name:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Файл не найден"
        )
    path = Path(config.UPLOAD_DIR) / submission.stored_name
    if not path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Файл не найден"
        )
    return FileResponse(
        path,
        filename=submission.file_name or "result",
        media_type="application/octet-stream",
    )


@router.post("/{task_id}/deadline-request")
def request_deadline(
    task_id: UUID,
    payload: DeadlineRequestIn,
    user: CurrentUser,
    db: Session = Depends(get_db),
) -> dict:
    task = _visible_task(db, task_id, user)
    try:
        request_deadline_change(
            db,
            task,
            author=user,
            deadline=payload.deadline,
            reason=payload.reason,
        )
    except TaskPermissionError as error:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(error)
        ) from None
    except TaskTransitionError as error:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from None
    db.commit()
    db.refresh(task)
    return serialize_task(task, user)


@router.post("/{task_id}/deadline-decision")
def decide_deadline(
    task_id: UUID,
    payload: DeadlineDecisionIn,
    user: CurrentUser,
    db: Session = Depends(get_db),
) -> dict:
    task = _visible_task(db, task_id, user)
    try:
        decide_deadline_change(
            db,
            task,
            manager=user,
            approve=payload.approve,
            comment=payload.comment,
        )
    except TaskPermissionError as error:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(error)
        ) from None
    except TaskTransitionError as error:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from None
    db.commit()
    db.refresh(task)
    return serialize_task(task, user)
