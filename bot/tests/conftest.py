import os
import sys
from pathlib import Path

import pytest

os.environ["DATABASE_URL"] = "sqlite://"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture(autouse=True)
def reset_db():
    from app import pipeline
    from app.database import engine
    from app.models import Base

    from app.handlers import private

    private._progress.clear()
    pipeline.buffer.clear_all()
    pipeline.debouncer.cancel_all()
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
