import re
from datetime import datetime, timedelta, timezone

import pytest
from jose import jwt
from sqlalchemy import select

from app import config
from app.mail import EmailDeliveryError
from app.models import TelegramLinkCode, User


@pytest.fixture
def outbox(monkeypatch):
    sent = []

    def fake_send(to, subject, body):
        sent.append({"to": to, "subject": subject, "body": body})

    monkeypatch.setattr("app.mail.send_email", fake_send)
    return sent


def token_from(body: str, page: str) -> str:
    match = re.search(rf"/{re.escape(page)}\?token=([^\s]+)", body)
    assert match, body
    return match.group(1)


def set_email(client, headers, outbox, email="user@example.com"):
    response = client.post(
        "/api/auth/email/request", headers=headers, json={"email": email}
    )
    assert response.status_code == 202, response.text
    token = token_from(outbox[-1]["body"], "confirm-email")
    confirmed = client.post(
        "/api/auth/email/confirm", headers=headers, json={"token": token}
    )
    assert confirmed.status_code == 200, confirmed.text
    return confirmed.json()


def expired_token(user_id, token_type, **claims):
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "type": token_type,
        "iat": now - timedelta(hours=25),
        "exp": now - timedelta(hours=1),
        **claims,
    }
    return jwt.encode(payload, config.SECRET_KEY, algorithm=config.ALGORITHM)


def test_email_request_and_confirm(client, register, outbox):
    token = register()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    response = client.post(
        "/api/auth/email/request",
        headers=headers,
        json={"email": " User@Example.com "},
    )
    assert response.status_code == 202
    assert outbox[-1]["to"] == "user@example.com"
    assert "24 часа" in outbox[-1]["body"]
    confirm_token = token_from(outbox[-1]["body"], "confirm-email")

    confirmed = client.post(
        "/api/auth/email/confirm",
        headers=headers,
        json={"token": confirm_token},
    )
    assert confirmed.status_code == 200
    assert confirmed.json()["email"] == "user@example.com"
    # При добавлении почты старой почты нет — уведомлять некого.
    assert len(outbox) == 1

    changed = client.post(
        "/api/auth/email/request",
        headers=headers,
        json={"email": "new@example.com"},
    )
    assert changed.status_code == 202
    assert outbox[-1]["to"] == "new@example.com"
    new_token = token_from(outbox[-1]["body"], "confirm-email")
    updated = client.post(
        "/api/auth/email/confirm", headers=headers, json={"token": new_token}
    )
    assert updated.status_code == 200
    assert updated.json()["email"] == "new@example.com"
    assert outbox[-1]["to"] == "user@example.com"
    assert outbox[-1]["subject"] == "Почта SmartChat изменена"
    assert "new@example.com" in outbox[-1]["body"]

    assert client.post(
        "/api/auth/email/request",
        headers=headers,
        json={"email": "new@example.com"},
    ).status_code == 400
    assert client.post(
        "/api/auth/email/request", json={"email": "x@example.com"}
    ).status_code == 401
    assert client.post(
        "/api/auth/email/confirm", json={"token": new_token}
    ).status_code == 401


def test_email_confirm_wrong_account_does_not_edit(client, register, outbox, db):
    first = register(login="boss")["access_token"]
    second = register(login="other")["access_token"]
    first_headers = {"Authorization": f"Bearer {first}"}
    second_headers = {"Authorization": f"Bearer {second}"}

    client.post(
        "/api/auth/email/request",
        headers=first_headers,
        json={"email": "boss@example.com"},
    )
    confirm_token = token_from(outbox[-1]["body"], "confirm-email")

    response = client.post(
        "/api/auth/email/confirm",
        headers=second_headers,
        json={"token": confirm_token},
    )
    assert response.status_code == 403
    db.expire_all()
    boss = db.scalar(select(User).where(User.login == "boss"))
    assert boss.email is None


def test_email_duplicate_rejected_on_request_and_confirm(client, register, outbox):
    first = register(login="boss")["access_token"]
    second = register(login="other")["access_token"]
    first_headers = {"Authorization": f"Bearer {first}"}
    second_headers = {"Authorization": f"Bearer {second}"}
    set_email(client, first_headers, outbox, "shared@example.com")

    duplicate = client.post(
        "/api/auth/email/request",
        headers=second_headers,
        json={"email": "shared@example.com"},
    )
    assert duplicate.status_code == 409

    client.post(
        "/api/auth/email/request",
        headers=second_headers,
        json={"email": "race@example.com"},
    )
    race_token = token_from(outbox[-1]["body"], "confirm-email")

    client.post(
        "/api/auth/email/request",
        headers=first_headers,
        json={"email": "race@example.com"},
    )
    first_token = token_from(outbox[-1]["body"], "confirm-email")
    assert client.post(
        "/api/auth/email/confirm",
        headers=first_headers,
        json={"token": first_token},
    ).status_code == 200
    assert client.post(
        "/api/auth/email/confirm",
        headers=second_headers,
        json={"token": race_token},
    ).status_code == 409


def test_email_expired_and_wrong_tokens(client, register, outbox):
    body = register()
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    user_id = body["user"]["id"]

    expired = expired_token(user_id, "email_change", email="a@example.com")
    assert client.post(
        "/api/auth/email/confirm", headers=headers, json={"token": expired}
    ).status_code == 400

    # Обычный access-токен не подходит вместо action-токена.
    assert client.post(
        "/api/auth/email/confirm",
        headers=headers,
        json={"token": body["access_token"]},
    ).status_code == 400


def test_email_delivery_failure_returns_502(client, register, monkeypatch):
    token = register()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    def fail(*args, **kwargs):
        raise EmailDeliveryError("Не удалось отправить письмо")

    monkeypatch.setattr("app.mail.send_email", fail)
    response = client.post(
        "/api/auth/email/request",
        headers=headers,
        json={"email": "a@example.com"},
    )
    assert response.status_code == 502


def test_password_change_flow(client, register, outbox):
    body = register()
    headers = {"Authorization": f"Bearer {body['access_token']}"}

    wrong = client.post(
        "/api/auth/password/request",
        headers=headers,
        json={"current_password": "wrong-password"},
    )
    assert wrong.status_code == 400
    assert client.post(
        "/api/auth/password/request",
        headers=headers,
        json={"current_password": "password123"},
    ).status_code == 400

    set_email(client, headers, outbox, "boss@example.com")
    response = client.post(
        "/api/auth/password/request",
        headers=headers,
        json={"current_password": "password123"},
    )
    assert response.status_code == 202
    assert outbox[-1]["to"] == "boss@example.com"
    reset_token = token_from(outbox[-1]["body"], "reset-password")

    assert client.post(
        "/api/auth/password/confirm",
        json={"token": reset_token, "new_password": "short"},
    ).status_code == 422
    confirm = client.post(
        "/api/auth/password/confirm",
        json={"token": reset_token, "new_password": "new-password-123"},
    )
    assert confirm.status_code == 200
    assert outbox[-1]["to"] == "boss@example.com"
    assert outbox[-1]["subject"] == "Пароль SmartChat изменён"

    assert client.post(
        "/api/auth/login", json={"login": "boss", "password": "password123"}
    ).status_code == 401
    assert client.post(
        "/api/auth/login",
        json={"login": "boss", "password": "new-password-123"},
    ).status_code == 200

    # Ссылка привязана к старому хешу пароля и после смены больше не работает.
    assert client.post(
        "/api/auth/password/confirm",
        json={"token": reset_token, "new_password": "another-password"},
    ).status_code == 400


def test_password_expired_token_rejected(client, register, db, outbox):
    body = register()
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    set_email(client, headers, outbox, "boss@example.com")
    expired = expired_token(body["user"]["id"], "password_reset")
    response = client.post(
        "/api/auth/password/confirm",
        json={"token": expired, "new_password": "new-password-123"},
    )
    assert response.status_code == 400


def test_telegram_link_consumes_code_once(client, register, db):
    body = register()
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    now = datetime.now(timezone.utc)
    code = TelegramLinkCode(
        code="123456", telegram_id=12345, expires_at=now + timedelta(hours=1)
    )
    expired = TelegramLinkCode(
        code="654321", telegram_id=54321, expires_at=now - timedelta(minutes=1)
    )
    conflict = TelegramLinkCode(
        code="111111", telegram_id=12345, expires_at=now + timedelta(hours=1)
    )
    db.add_all([code, expired, conflict])
    db.commit()

    linked = client.post(
        "/api/auth/telegram/link", headers=headers, json={"code": "123456"}
    )
    assert linked.status_code == 200
    assert linked.json()["telegram_id"] == 12345
    db.expire_all()
    assert db.scalar(
        select(TelegramLinkCode).where(TelegramLinkCode.code == "123456")
    ).used_at is not None

    assert client.post(
        "/api/auth/telegram/link", headers=headers, json={"code": "123456"}
    ).status_code == 400
    assert client.post(
        "/api/auth/telegram/link", headers=headers, json={"code": "654321"}
    ).status_code == 400
    assert client.post(
        "/api/auth/telegram/link", headers=headers, json={"code": "999999"}
    ).status_code == 400
    assert client.post(
        "/api/auth/telegram/link", headers=headers, json={"code": "12345"}
    ).status_code == 422
    assert client.post(
        "/api/auth/telegram/link", json={"code": "123456"}
    ).status_code == 401

    other = register(login="other")["access_token"]
    conflict_response = client.post(
        "/api/auth/telegram/link",
        headers={"Authorization": f"Bearer {other}"},
        json={"code": "111111"},
    )
    assert conflict_response.status_code == 409
    db.expire_all()
    assert db.scalar(
        select(TelegramLinkCode).where(TelegramLinkCode.code == "111111")
    ).used_at is None

    update_code = TelegramLinkCode(
        code="222222", telegram_id=99999, expires_at=now + timedelta(hours=1)
    )
    db.add(update_code)
    db.commit()
    updated = client.post(
        "/api/auth/telegram/link", headers=headers, json={"code": "222222"}
    )
    assert updated.status_code == 200
    assert updated.json()["telegram_id"] == 99999


def test_telegram_link_sends_email_notification(client, register, outbox, db):
    token = register()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    set_email(client, headers, outbox, "boss@example.com")
    now = datetime.now(timezone.utc)
    db.add(
        TelegramLinkCode(
            code="333333", telegram_id=33333, expires_at=now + timedelta(hours=1)
        )
    )
    db.commit()

    linked = client.post(
        "/api/auth/telegram/link", headers=headers, json={"code": "333333"}
    )
    assert linked.status_code == 200
    assert outbox[-1]["to"] == "boss@example.com"
    assert outbox[-1]["subject"] == "Telegram привязан к SmartChat"


def test_notification_failure_does_not_undo_action(
    client, register, outbox, monkeypatch
):
    token = register()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    set_email(client, headers, outbox, "boss@example.com")
    requested = client.post(
        "/api/auth/password/request",
        headers=headers,
        json={"current_password": "password123"},
    )
    assert requested.status_code == 202
    reset_token = token_from(outbox[-1]["body"], "reset-password")

    def fail_notify(*args, **kwargs):
        raise EmailDeliveryError("Не удалось отправить письмо")

    monkeypatch.setattr("app.mail.send_email", fail_notify)
    confirmed = client.post(
        "/api/auth/password/confirm",
        json={"token": reset_token, "new_password": "new-password-123"},
    )
    assert confirmed.status_code == 200
    assert client.post(
        "/api/auth/login",
        json={"login": "boss", "password": "new-password-123"},
    ).status_code == 200
