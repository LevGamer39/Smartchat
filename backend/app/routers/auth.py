"""Регистрация, вход и текущий пользователь (JWT)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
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
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/register", response_model=TokenOut, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterIn, db: Session = Depends(get_db)) -> TokenOut:
    user = User(
        login=payload.login,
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
            status_code=status.HTTP_409_CONFLICT, detail="Логин уже занят"
        ) from None
    db.refresh(user)
    return TokenOut(access_token=create_access_token(user.id), user=user)


@router.post("/login", response_model=TokenOut)
def login(payload: LoginIn, db: Session = Depends(get_db)) -> TokenOut:
    user = db.scalar(select(User).where(User.login == payload.login))
    if user is None or not verify_password(payload.password, user.password_hash):
        raise CREDENTIALS_ERROR
    return TokenOut(access_token=create_access_token(user.id), user=user)


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser) -> User:
    return user


@router.patch("/me", response_model=UserOut)
def update_me(
    payload: ProfileUpdateIn, user: CurrentUser, db: Session = Depends(get_db)
) -> User:
    user.first_name = payload.first_name
    user.last_name = payload.last_name
    db.commit()
    db.refresh(user)
    return user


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
) -> User:
    try:
        return confirm_email_change(db, user, payload.token)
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
) -> User:
    try:
        return link_telegram(db, user, payload.code)
    except AccountActionError as error:
        raise _account_error(error) from None
