"""Данные для всех страниц одним запросом."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.security import CurrentUser
from app.services import build_bootstrap

router = APIRouter(prefix="/api", tags=["data"])


@router.get("/bootstrap")
def bootstrap(user: CurrentUser, db: Session = Depends(get_db)) -> dict:
    return build_bootstrap(db, user)
