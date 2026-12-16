"""Landing redirect, profile and backend status pages."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..deps import get_current_user, require_ready_user, require_view_config
from ..models import User
from ..templating import render

router = APIRouter()


@router.get("/")
def root(
    request: Request,
    user: User | None = Depends(get_current_user),
):
    if user is None:
        return RedirectResponse("/login", status_code=303)
    if user.must_change_password:
        return RedirectResponse("/change-password", status_code=303)
    if user.may_view_config:
        return RedirectResponse("/records", status_code=303)
    return RedirectResponse("/profile", status_code=303)


@router.get("/profile", response_class=HTMLResponse)
def profile(request: Request, user: User = Depends(require_ready_user)):
    return render(request, "profile/view.html", user=user)


@router.get("/status", response_class=HTMLResponse)
def status_page(
    request: Request,
    user: User = Depends(require_view_config),
):
    cache = request.app.state.status_cache
    if request.query_params.get("refresh"):
        cache.get(force=True)
    snapshot = cache.get()
    backend = request.app.state.backend
    return render(
        request,
        "status/index.html",
        user=user,
        probe=snapshot.probe,
        status_error=snapshot.error,
        checked_at=snapshot.checked_at,
        backend_id=backend.id,
        backend_name=backend.display_name,
        capabilities=backend.capabilities,
    )


@router.get("/config", response_class=HTMLResponse)
def raw_config(
    request: Request,
    user: User = Depends(require_view_config),
):
    snapshot = request.app.state.backend.load_config()
    return render(request, "config/view.html", user=user, snapshot=snapshot)
