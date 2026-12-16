"""Движок БД (только PostgreSQL) и создание схемы."""
from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import config
from app.models import Base

engine = create_engine(
    config.build_database_url(),
    pool_pre_ping=True,
    connect_args={"connect_timeout": 10},
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db():
    """Зависимость FastAPI: сессия в рамках одного запроса.

    Откатывает транзакцию при ошибке явно: иначе роутер, упавший уже
    после ``db.add()``, оставит незафиксированные изменения, которые
    следующий запрос в той же сессии может молча закоммитить.
    """
    db = SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def create_tables() -> None:
    """Создаёт отсутствующие таблицы и засеивает демо-данные.

    ``create_all`` не меняет существующие таблицы — схема версионируется
    вручную, база пока создаётся с нуля.
    """
    Base.metadata.create_all(bind=engine)
    if not config.SEED_DEMO:
        return
    from app.seed import seed_demo

    with SessionLocal() as db:
        seed_demo(db)
        db.commit()
