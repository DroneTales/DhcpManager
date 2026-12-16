"""Global DHCP server options."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from ..csrf import verify_csrf
from ..deps import require_edit_config, require_view_config
from ..i18n import language_for_request, tr
from ..models import User
from ..services.forms import fill_scope_options
from ..templating import render
from ._stage import deny_if_not_writable, revision_conflict, stage_response

router = APIRouter()


@router.get("/settings", response_class=HTMLResponse)
def settings_form(request: Request, user: User = Depends(require_view_config)):
    snapshot = request.app.state.backend.load_config()
    return render(
        request,
        "settings/form.html",
        user=user,
        snapshot=snapshot,
        config=snapshot.config,
        issues=[],
        form_errors=[],
        native_result=None,
        error=None,
        revision=snapshot.revision,
    )


@router.post("/settings")
async def settings_submit(
    request: Request,
    user: User = Depends(require_edit_config),
):
    redirect_to = "/settings"
    denied = deny_if_not_writable(request, redirect_to)
    if denied is not None:
        return denied
    form = await verify_csrf(request)
    snapshot = request.app.state.backend.load_config()
    if form.get("revision") != snapshot.revision:
        return revision_conflict(request, redirect_to)
    config = snapshot.config
    form_errors = fill_scope_options(form, config.server_options, language_for_request(request))
    config.authoritative = form.get("authoritative") == "on"
    config.next_server = str(form.get("next_server") or "").strip()
    config.boot_file = str(form.get("boot_file") or "").strip()
    if "\n" in config.boot_file or "\r" in config.boot_file:
        form_errors.append(tr(request, "Имя загрузочного файла не должно содержать перевод строки."))
    return stage_response(
        request,
        user,
        snapshot,
        config,
        description=tr(request, "Изменение глобальных параметров DHCP"),
        redirect_to=redirect_to,
        template_name="settings/form.html",
        revision=snapshot.revision,
        form_errors=form_errors,
    )
