"""Движок БД (только PostgreSQL) и создание схемы."""
from __future__ import annotations

from sqlalchemy import create_engine, text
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


def migrate_schema() -> None:
    """Идемпотентно добавляет новые колонки в существующую схему."""
    with engine.begin() as connection:
        connection.execute(
            text("ALTER TABLE users ADD COLUMN IF NOT EXISTS telegram_id BIGINT")
        )
        connection.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS ix_users_telegram_id "
                "ON users (telegram_id)"
            )
        )
        connection.execute(
            text(
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS work_start "
                "VARCHAR(5) NOT NULL DEFAULT '09:00'"
            )
        )
        connection.execute(
            text(
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS work_end "
                "VARCHAR(5) NOT NULL DEFAULT '18:00'"
            )
        )
        connection.execute(
            text(
                "ALTER TABLE tasks ADD COLUMN IF NOT EXISTS requested_deadline "
                "TIMESTAMP WITH TIME ZONE"
            )
        )
        connection.execute(
            text(
                "ALTER TABLE tasks ADD COLUMN IF NOT EXISTS request_reason TEXT"
            )
        )


def create_tables() -> None:
    """Создаёт отсутствующие таблицы и засеивает демо-данные."""
    Base.metadata.create_all(bind=engine)
    migrate_schema()
    if not config.SEED_DEMO:
        return
    from app.seed import seed_demo

    with SessionLocal() as db:
        seed_demo(db)
        db.commit()
