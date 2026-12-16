"""Login, logout and password change."""

from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from ..bootstrap import remove_initial_password_file
from ..csrf import rotate_csrf_token, verify_csrf
from ..deps import get_current_user, get_db
from ..flash import add_flash
from ..i18n import tr
from ..models import User
from ..security import MIN_PASSWORD_LENGTH, hash_password, verify_password
from ..templating import render

router = APIRouter()


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@router.get("/login", response_class=HTMLResponse)
def login_form(
    request: Request,
    user: User | None = Depends(get_current_user),
):
    if user is not None:
        return RedirectResponse("/", status_code=303)
    return render(request, "auth/login.html")


@router.post("/login")
async def login_submit(request: Request, db: Session = Depends(get_db)):
    form = await verify_csrf(request)
    username = str(form.get("username") or "").strip()
    password = str(form.get("password") or "")
    throttle = request.app.state.login_throttle
    ip = _client_ip(request)
    if throttle.is_limited(ip):
        return render(
            request,
            "auth/login.html",
            error=tr(
                request,
                "Слишком много попыток входа. Подождите минуту и попробуйте снова.",
            ),
            username=username,
            status_code=429,
        )
    user = db.query(User).filter(User.username == username).first()
    if user is None or not user.is_active or not verify_password(password, user.password_hash):
        throttle.fail(ip)
        return render(
            request,
            "auth/login.html",
            error=tr(request, "Неверное имя пользователя или пароль."),
            username=username,
            status_code=401,
        )
    throttle.reset(ip)
    request.session.clear()
    request.session["user_id"] = user.id
    request.session["session_version"] = user.session_version
    request.session["last_seen"] = int(time.time())
    rotate_csrf_token(request)
    return RedirectResponse("/", status_code=303)


@router.post("/logout")
async def logout(request: Request):
    await verify_csrf(request)
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


@router.get("/change-password", response_class=HTMLResponse)
def change_password_form(
    request: Request,
    user: User | None = Depends(get_current_user),
):
    if user is None:
        return RedirectResponse("/login", status_code=303)
    if not user.must_change_password and not user.may_change_password:
        raise HTTPException(
            status_code=403, detail=tr(request, "Смена пароля запрещена администратором.")
        )
    return render(request, "auth/change_password.html", user=user)


@router.post("/change-password")
async def change_password_submit(
    request: Request,
    db: Session = Depends(get_db),
    user: User | None = Depends(get_current_user),
):
    if user is None:
        return RedirectResponse("/login", status_code=303)
    if not user.must_change_password and not user.may_change_password:
        raise HTTPException(
            status_code=403, detail=tr(request, "Смена пароля запрещена администратором.")
        )
    form = await verify_csrf(request)
    old_password = str(form.get("old_password") or "")
    new_password = str(form.get("new_password") or "")
    confirm_password = str(form.get("confirm_password") or "")

    error: str | None = None
    if not verify_password(old_password, user.password_hash):
        error = tr(request, "Текущий пароль указан неверно.")
    elif new_password != confirm_password:
        error = tr(request, "Новый пароль и подтверждение не совпадают.")
    elif len(new_password) < MIN_PASSWORD_LENGTH:
        error = tr(
            request,
            "Новый пароль должен содержать не менее {n} символов.",
            n=MIN_PASSWORD_LENGTH,
        )
    elif new_password == old_password:
        error = tr(request, "Новый пароль должен отличаться от текущего.")
    if error:
        return render(
            request,
            "auth/change_password.html",
            user=user,
            error=error,
            status_code=422,
        )

    user.password_hash = hash_password(new_password)
    was_forced = user.must_change_password
    user.must_change_password = False
    user.session_version += 1
    db.commit()
    request.session["session_version"] = user.session_version
    request.session["last_seen"] = int(time.time())
    if was_forced:
        remove_initial_password_file(request.app.state.settings)
    add_flash(request, tr(request, "Пароль изменён."))
    return RedirectResponse("/", status_code=303)
