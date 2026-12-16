"""Session-bound CSRF protection for every unsafe request."""

from __future__ import annotations

import secrets

from fastapi import HTTPException, Request


def get_csrf_token(request: Request) -> str:
    token = request.session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        request.session["csrf_token"] = token
    return token


def rotate_csrf_token(request: Request) -> None:
    request.session["csrf_token"] = secrets.token_urlsafe(32)


async def verify_csrf(request: Request):
    expected = request.session.get("csrf_token")
    try:
        form = await request.form()
    except Exception as exc:  # malformed form
        raise HTTPException(status_code=400, detail="Некорректная форма.") from exc
    supplied = form.get("csrf_token")
    if (
        not isinstance(expected, str)
        or not isinstance(supplied, str)
        or not secrets.compare_digest(expected, supplied)
    ):
        raise HTTPException(
            status_code=400,
            detail="Сессия формы устарела. Обновите страницу и повторите действие.",
        )
    return form

