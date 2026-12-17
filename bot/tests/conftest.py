import os
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError

BOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BOT))

# Тесты идут в отдельную БД на том же PostgreSQL из docker-compose.
from app import config  # noqa: E402

TEST_URL = make_url(config.build_database_url()).set(database=f"{config.DB_NAME}_test")
ADMIN_URL = TEST_URL.set(database="postgres")
os.environ["DATABASE_URL"] = TEST_URL.render_as_string(hide_password=False)
config.DATABASE_URL = os.environ["DATABASE_URL"]


@pytest.fixture(scope="session", autouse=True)
def prepare_database():
    admin = create_engine(ADMIN_URL, isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as connection:
            exists = connection.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": TEST_URL.database},
            ).first()
            if not exists:
                connection.execute(text(f'CREATE DATABASE "{TEST_URL.database}"'))
    except OperationalError as error:
        pytest.exit(
            f"PostgreSQL недоступен ({ADMIN_URL.render_as_string(hide_password=True)}). "
            f"Запустите: docker compose up -d db\n{error.orig}",
            returncode=1,
        )
    finally:
        admin.dispose()


@pytest.fixture(autouse=True)
def reset_db(prepare_database):
    from app import pipeline, ui
    from app.database import engine
    from app.models import Base

    from app.handlers import private

    private._progress.clear()
    pipeline.buffer.clear_all()
    pipeline.debouncer.cancel_all()
    ui.reset()
    # Осиротевшая таблица от удалённой фичи обещаний (миграций нет).
    with engine.begin() as connection:
        connection.execute(text("DROP TABLE IF EXISTS bot_personal_promises CASCADE"))
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield


@pytest.fixture
def session(reset_db):
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        yield db
        db.commit()
    finally:
        db.close()
