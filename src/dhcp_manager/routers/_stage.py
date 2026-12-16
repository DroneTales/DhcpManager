"""Shared helpers for configuration POST handlers."""

from __future__ import annotations

from fastapi import Request
from fastapi.responses import RedirectResponse

from ..backends import ConfigSnapshot, DhcpConfig
from ..flash import add_flash
from ..i18n import tr
from ..models import User
from ..services.staging import stage_change, writes_allowed
from ..templating import render


def deny_if_not_writable(request: Request, redirect_to: str) -> RedirectResponse | None:
    allowed, reason = writes_allowed(request)
    if allowed:
        return None
    add_flash(
        request,
        tr(
            request,
            "Изменение конфигурации недоступно: {reason}",
            reason=tr(request, reason),
        ),
        "danger",
    )
    return RedirectResponse(redirect_to, status_code=303)


def revision_conflict(request: Request, redirect_to: str) -> RedirectResponse:
    add_flash(
        request,
        tr(
            request,
            "Конфигурация уже изменилась после открытия формы. "
            "Обновите страницу и внесите изменения снова.",
        ),
        "warning",
    )
    return RedirectResponse(redirect_to, status_code=303)


def stage_response(
    request: Request,
    user: User,
    snapshot: ConfigSnapshot,
    config: DhcpConfig,
    *,
    description: str,
    redirect_to: str,
    template_name: str,
    status_code: int = 422,
    form_errors: list[str] | None = None,
    **context,
):
    if form_errors:
        return render(
            request,
            template_name,
            user=user,
            snapshot=snapshot,
            config=config,
            issues=[],
            native_result=None,
            error=None,
            form_errors=form_errors,
            **context,
            status_code=status_code,
        )
    result = stage_change(
        request,
        user_id=user.id,
        snapshot=snapshot,
        config=config,
        description=description,
        redirect_to=redirect_to,
    )
    if result.token:
        return RedirectResponse(f"/changes/{result.token}", status_code=303)
    if result.unchanged:
        add_flash(request, tr(request, "Изменения не обнаружены."), "info")
        return RedirectResponse(redirect_to, status_code=303)
    return render(
        request,
        template_name,
        user=user,
        snapshot=snapshot,
        config=config,
        issues=result.issues,
        form_errors=[],
        native_result=result.native,
        error=tr(request, result.error) if result.error else None,
        **context,
        status_code=status_code,
    )
