"""Движок БД, фабрика сессий и первичное наполнение."""
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app import config
from app.models import Base


def _engine_kwargs() -> dict:
    """Параметры движка: PostgreSQL получает пул и таймауты.

    Остальные диалекты (тесты) остаются без них.
    """
    url = config.build_database_url()
    if url.startswith("sqlite"):
        return {}
    return {"pool_pre_ping": True, "connect_args": {"connect_timeout": 10}}


engine = create_engine(config.build_database_url(), **_engine_kwargs())
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db():
    """Зависимость FastAPI: сессия в рамках одного запроса.

    Откатывает транзакцию при ошибке явно: иначе роутер, упавший уже
    после ``db.add()``, оставит незафиксированные изменения, которые
    следующий flush в той же сессии может молча закоммитить.
    """
    db = SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _add_enum_values() -> None:
    """Досыпает новые значения в PG-enum вне транзакции.

    ``ALTER TYPE ... ADD VALUE`` нельзя выполнять внутри транзакционного
    блока (до PostgreSQL 12 — совсем, позже — нельзя использовать новое
    значение в той же транзакции). Поэтому отдельное autocommit-соединение.
    """
    values = (("taskstatus", "accepted"), ("notificationchannel", "max"))
    with engine.connect() as raw:
        connection = raw.execution_options(isolation_level="AUTOCOMMIT")
        for type_name, value in values:
            present = connection.execute(
                text("SELECT 1 FROM pg_type WHERE typname = :name"),
                {"name": type_name},
            ).first()
            if not present:
                continue
            connection.execute(
                text(
                    f"ALTER TYPE {type_name} "
                    f"ADD VALUE IF NOT EXISTS '{value}'"
                )
            )

def create_tables() -> None:
    """Создаёт отсутствующие таблицы и гарантирует наличие админа.

    ``create_all`` не меняет существующие таблицы и колонки: правки схемы
    догоняются в :func:`_apply_schema_updates` или ручным DDL.
    """
    Base.metadata.create_all(bind=engine)
