"""Preview, apply and cancel a pending configuration change."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..backends import BackendError
from ..csrf import verify_csrf
from ..deps import require_edit_config
from ..flash import add_flash
from ..i18n import tr
from ..models import User
from ..templating import render

router = APIRouter()


def _pending(request: Request, token: str, user: User):
    pending = request.app.state.pending_store.get(token)
    if pending is None or pending.user_id != user.id:
        raise HTTPException(status_code=404, detail="Изменение не найдено или устарело.")
    return pending


@router.get("/changes/{token}", response_class=HTMLResponse)
def preview_change(
    token: str,
    request: Request,
    user: User = Depends(require_edit_config),
):
    pending = _pending(request, token, user)
    return render(
        request,
        "changes/preview.html",
        user=user,
        pending=pending,
        error=None,
        apply_output=None,
        rolled_back=False,
    )


@router.post("/changes/{token}/apply")
async def apply_change(
    token: str,
    request: Request,
    user: User = Depends(require_edit_config),
):
    pending = _pending(request, token, user)
    await verify_csrf(request)
    backend = request.app.state.backend
    try:
        current = backend.load_config()
    except BackendError as exc:
        return render(
            request,
            "changes/preview.html",
            user=user,
            pending=pending,
            error=tr(request, str(exc)),
            apply_output=None,
            rolled_back=False,
            status_code=503,
        )
    if current.revision != pending.base_revision:
        request.app.state.pending_store.delete(token)
        add_flash(
            request,
            tr(
                request,
                "Конфигурация уже изменилась после создания предпросмотра. "
                "Изменения не применены; откройте форму заново.",
            ),
            "warning",
        )
        return RedirectResponse(pending.redirect_to, status_code=303)
    try:
        result = backend.apply_config(pending.candidate_text, pending.base_revision)
    except BackendError as exc:
        return render(
            request,
            "changes/preview.html",
            user=user,
            pending=pending,
            error=tr(request, str(exc)),
            apply_output=None,
            rolled_back=False,
            status_code=503,
        )
    request.app.state.status_cache.invalidate()
    if result.ok:
        request.app.state.pending_store.delete(token)
        add_flash(request, tr(request, result.message))
        return RedirectResponse(pending.redirect_to, status_code=303)
    add_flash(request, tr(request, result.message), "danger")
    return render(
        request,
        "changes/preview.html",
        user=user,
        pending=pending,
        error=tr(request, result.message),
        apply_output=result.output,
        rolled_back=result.rolled_back,
        status_code=409,
    )


@router.post("/changes/{token}/cancel")
async def cancel_change(
    token: str,
    request: Request,
    user: User = Depends(require_edit_config),
):
    pending = _pending(request, token, user)
    await verify_csrf(request)
    request.app.state.pending_store.delete(token)
    add_flash(request, tr(request, "Изменения отменены."), "info")
    return RedirectResponse(pending.redirect_to, status_code=303)
