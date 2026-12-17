"""Личные напоминания: доступны только владельцу."""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import PersonalNote
from app.schemas import PersonalNoteIn, PersonalNoteUpdateIn
from app.security import CurrentUser
from app.services import (
    create_personal_note,
    delete_personal_note,
    list_personal_notes,
    serialize_note,
    update_personal_note,
)

router = APIRouter(prefix="/api/personal", tags=["personal"])


@router.get("")
def list_notes(user: CurrentUser, db: Session = Depends(get_db)) -> list[dict]:
    return [serialize_note(note) for note in list_personal_notes(db, user)]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_note(
    payload: PersonalNoteIn, user: CurrentUser, db: Session = Depends(get_db)
) -> dict:
    note = create_personal_note(
        db,
        user,
        title=payload.title,
        remind_at=payload.remind_at,
        done=payload.done,
    )
    db.commit()
    db.refresh(note)
    return serialize_note(note)


@router.patch("/{note_id}")
def update_note(
    note_id: UUID,
    payload: PersonalNoteUpdateIn,
    user: CurrentUser,
    db: Session = Depends(get_db),
) -> dict:
    note: PersonalNote | None = update_personal_note(
        db,
        user,
        note_id,
        title=payload.title,
        remind_at=payload.remind_at,
        remind_at_set="remind_at" in payload.model_fields_set,
        done=payload.done,
    )
    if note is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Дело не найдено")
    db.commit()
    db.refresh(note)
    return serialize_note(note)


@router.delete("/{note_id}")
def delete_note(
    note_id: UUID, user: CurrentUser, db: Session = Depends(get_db)
) -> dict:
    if not delete_personal_note(db, user, note_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Дело не найдено")
    db.commit()
    return {"status": "ok"}
