"""User management for administrators."""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..csrf import verify_csrf
from ..deps import get_db, require_admin
from ..flash import add_flash
from ..i18n import tr
from ..models import User
from ..security import MIN_PASSWORD_LENGTH, hash_password
from ..templating import render

router = APIRouter(prefix="/users")
_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]+$")


def _get_target(db: Session, user_id: int) -> User:
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Пользователь не найден.")
    return target


def _active_admin_count(db: Session, excluding_id: int | None = None) -> int:
    query = db.query(func.count(User.id)).filter(User.is_admin.is_(True), User.is_active.is_(True))
    if excluding_id is not None:
        query = query.filter(User.id != excluding_id)
    return int(query.scalar() or 0)


def _validate_username(db: Session, username: str, target_id: int | None = None) -> str | None:
    if len(username) < 3:
        return "Имя пользователя должно содержать не менее 3 символов."
    if len(username) > 100:
        return "Имя пользователя должно содержать не более 100 символов."
    if not _USERNAME_RE.fullmatch(username):
        return "Имя пользователя может содержать только латинские буквы, цифры, ., - и _."
    query = db.query(User).filter(User.username == username)
    if target_id is not None:
        query = query.filter(User.id != target_id)
    if query.first() is not None:
        return "Пользователь с таким именем уже существует."
    return None


def _parse_form(form) -> dict:
    return {
        "username": str(form.get("username") or "").strip(),
        "password": str(form.get("password") or ""),
        "is_admin": form.get("is_admin") == "on",
        "is_active": form.get("is_active") == "on",
        "can_view_config": form.get("can_view_config") == "on",
        "can_edit_config": form.get("can_edit_config") == "on",
        "can_change_own_password": form.get("can_change_own_password") == "on",
        "must_change_password": form.get("must_change_password") == "on",
    }


def _normalise_flags(data: dict) -> None:
    if data["can_edit_config"]:
        data["can_view_config"] = True
    if data["is_admin"]:
        data["can_view_config"] = True
        data["can_edit_config"] = True
        data["can_change_own_password"] = True


def _form_values(user: User | None) -> dict:
    if user is None:
        return {
            "is_active": True,
            "can_change_own_password": True,
        }
    return {
        "username": user.username,
        "is_admin": user.is_admin,
        "is_active": user.is_active,
        "can_view_config": user.can_view_config,
        "can_edit_config": user.can_edit_config,
        "can_change_own_password": user.can_change_own_password,
        "must_change_password": user.must_change_password,
    }


@router.get("", response_class=HTMLResponse)
def list_users(request: Request, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    users = db.query(User).order_by(User.username).all()
    return render(request, "users/list.html", user=user, users=users)


@router.get("/new", response_class=HTMLResponse)
def new_user_form(request: Request, user: User = Depends(require_admin)):
    return render(
        request,
        "users/form.html",
        user=user,
        target=None,
        form_values=_form_values(None),
        error=None,
    )


@router.post("/new")
async def new_user_submit(
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
):
    form = await verify_csrf(request)
    data = _parse_form(form)
    _normalise_flags(data)
    error = _validate_username(db, data["username"])
    if error is None and len(data["password"]) < MIN_PASSWORD_LENGTH:
        error = tr(
            request,
            "Пароль должен содержать не менее {n} символов.",
            n=MIN_PASSWORD_LENGTH,
        )
    if (
        error is None
        and not data["is_active"]
        and data["is_admin"]
        and _active_admin_count(db) == 0
    ):
        error = "Должен остаться хотя бы один активный администратор."
    if error:
        return render(
            request,
            "users/form.html",
            user=user,
            target=None,
            form_values=data,
            error=tr(request, error) if error else None,
            status_code=422,
        )
    target = User(
        username=data["username"],
        password_hash=hash_password(data["password"]),
        is_admin=data["is_admin"],
        is_active=data["is_active"],
        can_view_config=data["can_view_config"],
        can_edit_config=data["can_edit_config"],
        can_change_own_password=data["can_change_own_password"],
        must_change_password=data["must_change_password"],
    )
    db.add(target)
    db.commit()
    add_flash(request, tr(request, "Пользователь «{p0}» создан.", p0=target.username))
    return RedirectResponse("/users", status_code=303)


@router.get("/{user_id}/edit", response_class=HTMLResponse)
def edit_user_form(
    user_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
):
    target = _get_target(db, user_id)
    return render(
        request,
        "users/form.html",
        user=user,
        target=target,
        form_values=_form_values(target),
        error=None,
    )


@router.post("/{user_id}/edit")
async def edit_user_submit(
    user_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
):
    target = _get_target(db, user_id)
    form = await verify_csrf(request)
    data = _parse_form(form)
    _normalise_flags(data)
    error = _validate_username(db, data["username"], target_id=target.id)
    if error is None and target.id == user.id and not data["is_active"]:
        error = "Нельзя отключить собственную учётную запись."
    if error is None and target.id == user.id and not data["is_admin"]:
        error = "Нельзя снять права администратора с собственной учётной записи."
    if (
        error is None
        and target.is_admin
        and target.is_active
        and not (data["is_admin"] and data["is_active"])
        and _active_admin_count(db, excluding_id=target.id) == 0
    ):
        error = "Должен остаться хотя бы один активный администратор."
    if error:
        return render(
            request,
            "users/form.html",
            user=user,
            target=target,
            form_values=data,
            error=tr(request, error) if error else None,
            status_code=422,
        )
    target.username = data["username"]
    target.is_admin = data["is_admin"]
    target.is_active = data["is_active"]
    target.can_view_config = data["can_view_config"]
    target.can_edit_config = data["can_edit_config"]
    target.can_change_own_password = data["can_change_own_password"]
    target.must_change_password = data["must_change_password"]
    if not target.is_active:
        target.session_version += 1
    db.commit()
    add_flash(request, tr(request, "Пользователь «{p0}» сохранён.", p0=target.username))
    return RedirectResponse("/users", status_code=303)


@router.get("/{user_id}/reset-password", response_class=HTMLResponse)
def reset_password_form(
    user_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
):
    target = _get_target(db, user_id)
    if target.id == user.id:
        add_flash(
            request,
            tr(request, "Для смены собственного пароля используйте раздел «Сменить пароль»."),
            "warning",
        )
        return RedirectResponse("/users", status_code=303)
    return render(
        request,
        "users/reset_password.html",
        user=user,
        target=target,
        must_change_password=True,
        error=None,
    )


@router.post("/{user_id}/reset-password")
async def reset_password_submit(
    user_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
):
    target = _get_target(db, user_id)
    if target.id == user.id:
        raise HTTPException(status_code=400, detail="Свой пароль меняется через раздел смены пароля.")
    form = await verify_csrf(request)
    new_password = str(form.get("new_password") or "")
    must_change = form.get("must_change_password") == "on"
    error = None
    if len(new_password) < MIN_PASSWORD_LENGTH:
        error = tr(
            request,
            "Пароль должен содержать не менее {n} символов.",
            n=MIN_PASSWORD_LENGTH,
        )
    if error:
        return render(
            request,
            "users/reset_password.html",
            user=user,
            target=target,
            must_change_password=must_change,
            error=tr(request, error) if error else None,
            status_code=422,
        )
    target.password_hash = hash_password(new_password)
    target.must_change_password = must_change
    target.session_version += 1
    db.commit()
    add_flash(
        request,
        tr(
            request,
            "Пароль пользователя «{p0}» изменён; его активные сессии завершены.",
            p0=target.username,
        ),
    )
    return RedirectResponse("/users", status_code=303)


@router.post("/{user_id}/delete")
async def delete_user(
    user_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
):
    target = _get_target(db, user_id)
    await verify_csrf(request)
    if target.id == user.id:
        add_flash(request, tr(request, "Нельзя удалить собственную учётную запись."), "danger")
        return RedirectResponse("/users", status_code=303)
    if target.is_admin and target.is_active and _active_admin_count(db, excluding_id=target.id) == 0:
        add_flash(
            request,
            tr(request, "Нельзя удалить последнего активного администратора."),
            "danger",
        )
        return RedirectResponse("/users", status_code=303)
    username = target.username
    db.delete(target)
    db.commit()
    add_flash(request, tr(request, "Пользователь «{p0}» удалён.", p0=username))
    return RedirectResponse("/users", status_code=303)
