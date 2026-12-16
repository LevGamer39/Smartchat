from datetime import datetime, timedelta, timezone

from jose import jwt
from sqlalchemy import select

from app import config
from app.models import User
from app.security import verify_password


def test_register_hashes_password_and_returns_token(client, db):
    response = client.post(
        "/api/auth/register",
        json={
            "login": "boss",
            "password": "password123",
            "first_name": " Иван ",
            "last_name": "Петров",
            "role": "manager",
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["access_token"]
    assert body["user"]["login"] == "boss"
    assert body["user"]["first_name"] == "Иван"
    assert body["user"]["role"] == "manager"
    assert body["user"]["role_description"] == "Руководитель"
    assert "password" not in body["user"]

    user = db.scalar(select(User).where(User.login == "boss"))
    assert user is not None
    assert user.password_hash != "password123"
    assert user.password_hash.startswith("$2")
    assert verify_password("password123", user.password_hash)


def test_register_duplicate_login_conflicts(client, register):
    register(login="boss")
    response = client.post(
        "/api/auth/register",
        json={
            "login": "boss",
            "password": "password123",
            "first_name": "Другой",
            "last_name": "Человек",
            "role": "employee",
        },
    )
    assert response.status_code == 409


def test_register_validates_input(client):
    short_password = client.post(
        "/api/auth/register",
        json={
            "login": "boss",
            "password": "123",
            "first_name": "Иван",
            "last_name": "Петров",
        },
    )
    assert short_password.status_code == 422

    bad_login = client.post(
        "/api/auth/register",
        json={
            "login": "имя с пробелом",
            "password": "password123",
            "first_name": "Иван",
            "last_name": "Петров",
        },
    )
    assert bad_login.status_code == 422


def test_login_success_and_failures(client, register):
    register(login="boss", password="password123")

    ok = client.post(
        "/api/auth/login", json={"login": "boss", "password": "password123"}
    )
    assert ok.status_code == 200
    assert ok.json()["user"]["login"] == "boss"

    wrong = client.post(
        "/api/auth/login", json={"login": "boss", "password": "wrong-password"}
    )
    unknown = client.post(
        "/api/auth/login", json={"login": "nobody", "password": "password123"}
    )
    assert wrong.status_code == 401
    assert unknown.status_code == 401
    # Сообщения одинаковые, чтобы логин не превращался в перебор аккаунтов.
    assert wrong.json() == unknown.json()


def test_me_requires_valid_token(client, register):
    token = register()["access_token"]

    ok = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert ok.status_code == 200
    assert ok.json()["login"] == "boss"

    assert client.get("/api/auth/me").status_code == 401
    assert (
        client.get("/api/auth/me", headers={"Authorization": "Bearer junk"}).status_code
        == 401
    )


def test_expired_token_rejected(client, register):
    user_id = register()["user"]["id"]
    expired = jwt.encode(
        {
            "sub": user_id,
            "exp": datetime.now(timezone.utc) - timedelta(minutes=1),
        },
        config.SECRET_KEY,
        algorithm=config.ALGORITHM,
    )
    response = client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired}"})
    assert response.status_code == 401


def test_update_me_profile(client, register):
    token = register(first_name="Иван", last_name="Петров")["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    response = client.patch(
        "/api/auth/me",
        headers=headers,
        json={"first_name": " Пётр ", "last_name": "Сидоров"},
    )
    assert response.status_code == 200
    assert response.json()["first_name"] == "Пётр"
    assert response.json()["last_name"] == "Сидоров"

    # Одно имя без фамилии допустимо: UI делит строку на first/last.
    single = client.patch(
        "/api/auth/me", headers=headers, json={"first_name": "Пётр", "last_name": ""}
    )
    assert single.status_code == 200
    assert single.json()["last_name"] == ""

    assert (
        client.patch(
            "/api/auth/me", headers=headers, json={"first_name": "", "last_name": "X"}
        ).status_code
        == 422
    )
    assert (
        client.patch("/api/auth/me", json={"first_name": "Пётр"}).status_code == 401
    )
