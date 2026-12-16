"""Движок БД (только PostgreSQL), фабрика сессий и короткие транзакции."""
from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app import config
from app.models import Base

DATABASE_URL = config.build_database_url()
engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    # create_all пересоздаёт таблицы: кэш prepared statements psycopg3 ломается.
    connect_args={"connect_timeout": 10, "prepare_threshold": None},
)
SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
    bind=engine,
)


@contextmanager
def session_scope() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def create_tables() -> None:
    Base.metadata.create_all(bind=engine)
