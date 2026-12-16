"""Jinja rendering with common context (CSRF, flashes, backend status)."""

from __future__ import annotations

from pathlib import Path

from fastapi import Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from .csrf import get_csrf_token
from .flash import pop_flashes

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def render(
    request: Request,
    template_name: str,
    *,
    user=None,
    status_code: int = 200,
    **extra,
) -> HTMLResponse:
    current_user = user if user is not None else getattr(request.state, "current_user", None)
    csrf_token = get_csrf_token(request)
    context = {
        "request": request,
        "current_user": current_user,
        "csrf_token": csrf_token,
        "flashes": pop_flashes(request),
        "app_name": request.app.state.settings.app_name,
        "app_version": request.app.state.settings.app_version,
        "path": request.url.path,
        "dhcp_status": None,
        "status_error": None,
    }
    if current_user is not None:
        snapshot = request.app.state.status_cache.get()
        context["dhcp_status"] = snapshot.probe
        context["status_error"] = snapshot.error
    context.update(extra)
    return templates.TemplateResponse(
        request=request,
        name=template_name,
        context=context,
        status_code=status_code,
    )

