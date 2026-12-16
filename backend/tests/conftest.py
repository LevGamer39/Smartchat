import os
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

# Тесты идут в отдельную БД на том же PostgreSQL из docker-compose.
os.environ.setdefault("SECRET_KEY", "test-secret-key-0123456789abcdef")
os.environ["SEED_DEMO"] = "false"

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
    from app.database import engine
    from app.models import Base

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield


@pytest.fixture
def db():
    from app.database import SessionLocal

    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def register(client):
    def _register(
        login: str = "boss",
        password: str = "password123",
        role: str = "manager",
        first_name: str = "Иван",
        last_name: str = "Петров",
    ) -> dict:
        response = client.post(
            "/api/auth/register",
            json={
                "login": login,
                "password": password,
                "first_name": first_name,
                "last_name": last_name,
                "role": role,
            },
        )
        assert response.status_code == 201, response.text
        return response.json()

    return _register


@pytest.fixture
def auth_headers(register):
    def _headers(**kwargs) -> dict:
        return {"Authorization": f"Bearer {register(**kwargs)['access_token']}"}

    return _headers


@pytest.fixture
def seed_org(db):
    """Проект и исполнитель для тестов поручений."""
    from app.models import Project, User, UserRole

    project = Project(name="Север")
    employee = User(
        login="maria",
        first_name="Мария",
        last_name="Орлова",
        password_hash="unusable",
        role=UserRole.employee,
        role_description="Сметы и закупки",
    )
    db.add_all([project, employee])
    db.commit()
    return {"project_id": str(project.id), "employee_id": str(employee.id)}
