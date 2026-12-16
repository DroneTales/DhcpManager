"""FastAPI dependencies: database session, authentication, permissions."""

from __future__ import annotations

import time
from collections.abc import Generator

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from .i18n import resolve_language
from .models import User


def get_db(request: Request) -> Generator[Session, None, None]:
    db = request.app.state.session_factory()
    try:
        yield db
    finally:
        db.close()


def _redirect(location: str) -> HTTPException:
    return HTTPException(status_code=303, headers={"Location": location})


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    user_id = request.session.get("user_id")
    if user_id is None:
        return None
    settings = request.app.state.settings
    now = int(time.time())
    last_seen = request.session.get("last_seen")
    if last_seen is not None and now - int(last_seen) > settings.session_timeout_seconds:
        request.session.clear()
        return None
    request.session["last_seen"] = now
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        request.session.clear()
        return None
    if request.session.get("session_version") != user.session_version:
        request.session.clear()
        return None
    request.state.current_user = user
    request.state.language = resolve_language(user.language, request.headers.get("accept-language"))
    return user


def require_user(request: Request, user: User | None = Depends(get_current_user)) -> User:
    if user is None:
        raise _redirect("/login")
    return user


def require_ready_user(request: Request, user: User = Depends(require_user)) -> User:
    if user.must_change_password:
        raise _redirect("/change-password")
    return user


def require_view_config(user: User = Depends(require_ready_user)) -> User:
    if not user.may_view_config:
        raise HTTPException(status_code=403, detail="Нет права на чтение конфигурации.")
    return user


def require_edit_config(user: User = Depends(require_ready_user)) -> User:
    if not user.may_edit_config:
        raise HTTPException(status_code=403, detail="Нет права на изменение конфигурации.")
    return user


def require_admin(user: User = Depends(require_ready_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Требуются права администратора.")
    return user
