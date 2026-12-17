"""Регистрация, вход и текущий пользователь (JWT)."""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.mail import EmailDeliveryError
from app.models import User
from app.schemas import (
    ActionTokenIn,
    EmailChangeIn,
    LoginIn,
    PasswordChangeIn,
    PasswordConfirmIn,
    PasswordForgotIn,
    ProfileUpdateIn,
    RegisterIn,
    TelegramLinkIn,
    TokenOut,
    UserOut,
)
from app.security import (
    CREDENTIALS_ERROR,
    CurrentUser,
    create_access_token,
    hash_password,
    verify_password,
)
from app.services import (
    AccountActionError,
    confirm_email_change,
    confirm_password_change,
    default_role_description,
    link_telegram,
    request_email_change,
    request_password_change,
    request_password_reset,
    serialize_user,
    unlink_telegram,
    update_profile,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _token(user: User) -> TokenOut:
    return TokenOut(
        access_token=create_access_token(user.id), user=serialize_user(user)
    )


def _login_from_email(db: Session, email: str) -> str:
    base = re.sub(r"[^A-Za-z0-9_.-]+", "_", email.split("@")[0]).strip("._-")
    base = (base or "user")[:56]
    candidate = base
    suffix = 2
    while db.scalar(select(User).where(User.login == candidate)) is not None:
        candidate = f"{base}_{suffix}"
        suffix += 1
    return candidate


@router.post("/register", response_model=TokenOut, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterIn, db: Session = Depends(get_db)) -> TokenOut:
    email = payload.email.lower() if payload.email else None
    login = payload.login
    if login is None:
        login = _login_from_email(db, email)
    elif db.scalar(select(User).where(User.login == login)) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Логин уже занят"
        )
    if email and db.scalar(select(User).where(func.lower(User.email) == email)):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Почта уже используется"
        )
    user = User(
        login=login,
        email=email,
        first_name=payload.first_name,
        last_name=payload.last_name,
        password_hash=hash_password(payload.password),
        role=payload.role,
        role_description=default_role_description(payload.role),
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Логин или почта уже заняты",
        ) from None
    db.refresh(user)
    return _token(user)


@router.post("/login", response_model=TokenOut)
def login(payload: LoginIn, db: Session = Depends(get_db)) -> TokenOut:
    identity = (payload.email or payload.login or "").strip()
    user = db.scalar(
        select(User).where(
            or_(
                User.login == identity,
                func.lower(User.email) == identity.lower(),
            )
        )
    )
    if user is None or not verify_password(payload.password, user.password_hash):
        raise CREDENTIALS_ERROR
    return _token(user)


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser) -> dict:
    return serialize_user(user)


@router.patch("/me", response_model=UserOut)
def update_me(
    payload: ProfileUpdateIn, user: CurrentUser, db: Session = Depends(get_db)
) -> dict:
    try:
        return serialize_user(update_profile(db, user, payload))
    except AccountActionError as error:
        db.rollback()
        raise HTTPException(
            status_code=error.status_code, detail=str(error)
        ) from None


def _account_error(error: AccountActionError) -> HTTPException:
    return HTTPException(status_code=error.status_code, detail=str(error))


@router.post("/email/request", status_code=status.HTTP_202_ACCEPTED)
def request_email(
    payload: EmailChangeIn, user: CurrentUser, db: Session = Depends(get_db)
) -> dict:
    try:
        request_email_change(db, user, payload.email)
    except AccountActionError as error:
        raise _account_error(error) from None
    except EmailDeliveryError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)
        ) from None
    return {"status": "ok"}


@router.post("/email/confirm", response_model=UserOut)
def confirm_email(
    payload: ActionTokenIn, user: CurrentUser, db: Session = Depends(get_db)
) -> dict:
    try:
        return serialize_user(confirm_email_change(db, user, payload.token))
    except AccountActionError as error:
        raise _account_error(error) from None


@router.post("/password/request", status_code=status.HTTP_202_ACCEPTED)
def request_password(
    payload: PasswordChangeIn, user: CurrentUser, db: Session = Depends(get_db)
) -> dict:
    try:
        request_password_change(db, user, payload.current_password)
    except AccountActionError as error:
        raise _account_error(error) from None
    except EmailDeliveryError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)
        ) from None
    return {"status": "ok"}


@router.post("/password/forgot", status_code=status.HTTP_202_ACCEPTED)
def forgot_password(payload: PasswordForgotIn, db: Session = Depends(get_db)) -> dict:
    request_password_reset(db, payload.email)
    return {"status": "ok"}


@router.post("/password/confirm")
def confirm_password(payload: PasswordConfirmIn, db: Session = Depends(get_db)) -> dict:
    try:
        confirm_password_change(db, payload.token, payload.new_password)
    except AccountActionError as error:
        raise _account_error(error) from None
    return {"status": "ok"}


@router.post("/telegram/link", response_model=UserOut)
def telegram_link(
    payload: TelegramLinkIn, user: CurrentUser, db: Session = Depends(get_db)
) -> dict:
    try:
        return serialize_user(link_telegram(db, user, payload.code))
    except AccountActionError as error:
        raise _account_error(error) from None


@router.delete("/telegram", response_model=UserOut)
def telegram_unlink(user: CurrentUser, db: Session = Depends(get_db)) -> dict:
    try:
        return serialize_user(unlink_telegram(db, user))
    except AccountActionError as error:
        raise _account_error(error) from None
