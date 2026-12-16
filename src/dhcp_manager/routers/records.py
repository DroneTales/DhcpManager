"""DHCP host reservations (fixed-address records)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse

from dhcp_manager.backends.models import Reservation, ScopeOptions

from ..csrf import verify_csrf
from ..deps import require_edit_config, require_view_config
from ..i18n import language_for_request, tr
from ..models import User
from ..services.config_view import effective_for_reservation, subnet_for_ip
from ..services.forms import fill_scope_options, normalise_mac
from ..templating import render
from ._stage import deny_if_not_writable, revision_conflict, stage_response

router = APIRouter(prefix="/records")


def _get_reservation(config, index: int) -> Reservation:
    if index < 0 or index >= len(config.reservations):
        raise HTTPException(status_code=404, detail="Закрепление не найдено.")
    return config.reservations[index]


def _record_values(
    name: str, mac: str, ip: str, options: ScopeOptions
) -> dict:
    return {
        "name": name,
        "mac": mac,
        "ip": ip,
        "options": options,
    }


def _values_from_reservation(reservation: Reservation) -> dict:
    return _record_values(
        reservation.name, reservation.mac, reservation.ip, reservation.options
    )


def _build_rows(config, query: str = "") -> list[dict]:
    query_folded = (query or "").strip().casefold()
    rows: list[dict] = []
    for index, reservation in enumerate(config.reservations):
        if query_folded and query_folded not in " ".join(
            (reservation.name, reservation.mac, reservation.ip)
        ).casefold():
            continue
        rows.append(
            {
                "index": index,
                "reservation": reservation,
                "effective": effective_for_reservation(config, reservation),
                "subnet_index": subnet_for_ip(config, reservation.ip),
            }
        )
    return rows


def _list_context(config, query: str) -> dict:
    return {"rows": _build_rows(config, query), "query": query}


@router.get("", response_class=HTMLResponse)
def record_list(request: Request, user: User = Depends(require_view_config)):
    snapshot = request.app.state.backend.load_config()
    query = request.query_params.get("q", "")
    return render(
        request,
        "records/list.html",
        user=user,
        snapshot=snapshot,
        config=snapshot.config,
        issues=[],
        form_errors=[],
        native_result=None,
        error=None,
        **_list_context(snapshot.config, query),
    )


def _render_form(
    request: Request,
    user: User,
    snapshot,
    reservation: Reservation | None,
    *,
    form_action: str,
    is_edit: bool,
    values: dict,
    index: int | None = None,
    issues=None,
    form_errors=None,
    native_result=None,
    error=None,
):
    return render(
        request,
        "records/form.html",
        user=user,
        snapshot=snapshot,
        config=snapshot.config,
        reservation=reservation,
        record_index=index,
        form_action=form_action,
        is_edit=is_edit,
        values=values,
        issues=issues or [],
        form_errors=form_errors or [],
        native_result=native_result,
        error=error,
    )


@router.get("/new", response_class=HTMLResponse)
def record_new_form(request: Request, user: User = Depends(require_view_config)):
    snapshot = request.app.state.backend.load_config()
    return _render_form(
        request,
        user,
        snapshot,
        None,
        form_action="/records/new",
        is_edit=False,
        values=_record_values("", "", "", ScopeOptions()),
    )


@router.post("/new")
async def record_new_submit(
    request: Request,
    user: User = Depends(require_edit_config),
):
    redirect_to = "/records"
    denied = deny_if_not_writable(request, redirect_to)
    if denied is not None:
        return denied
    form = await verify_csrf(request)
    snapshot = request.app.state.backend.load_config()
    if form.get("revision") != snapshot.revision:
        return revision_conflict(request, redirect_to)
    config = snapshot.config
    name = str(form.get("name") or "").strip()
    mac = normalise_mac(str(form.get("mac") or ""))
    ip = str(form.get("ip") or "").strip()
    options = ScopeOptions()
    form_errors = fill_scope_options(form, options, language_for_request(request))
    reservation = Reservation(name=name, mac=mac, ip=ip, options=options)
    if not form_errors:
        config.reservations.append(reservation)
    return stage_response(
        request,
        user,
        snapshot,
        config,
        description=tr(
            request,
            "Добавление закрепления «{name}» ({ip})",
            name=name or tr(request, "без имени"),
            ip=ip or "—",
        ),
        redirect_to=redirect_to,
        template_name="records/form.html",
        reservation=None,
        record_index=None,
        form_action="/records/new",
        is_edit=False,
        values=_record_values(name, mac, ip, options),
        form_errors=form_errors,
    )


@router.get("/{record_index}/edit", response_class=HTMLResponse)
def record_edit_form(
    record_index: int,
    request: Request,
    user: User = Depends(require_view_config),
):
    snapshot = request.app.state.backend.load_config()
    reservation = _get_reservation(snapshot.config, record_index)
    return _render_form(
        request,
        user,
        snapshot,
        reservation,
        index=record_index,
        form_action=f"/records/{record_index}/edit",
        is_edit=True,
        values=_values_from_reservation(reservation),
    )


@router.post("/{record_index}/edit")
async def record_edit_submit(
    record_index: int,
    request: Request,
    user: User = Depends(require_edit_config),
):
    redirect_to = f"/records/{record_index}/edit"
    denied = deny_if_not_writable(request, redirect_to)
    if denied is not None:
        return denied
    form = await verify_csrf(request)
    snapshot = request.app.state.backend.load_config()
    if form.get("revision") != snapshot.revision:
        return revision_conflict(request, "/records")
    reservation = _get_reservation(snapshot.config, record_index)
    old_label = reservation.name
    reservation.name = str(form.get("name") or "").strip()
    reservation.mac = normalise_mac(str(form.get("mac") or ""))
    reservation.ip = str(form.get("ip") or "").strip()
    form_errors = fill_scope_options(form, reservation.options, language_for_request(request))
    return stage_response(
        request,
        user,
        snapshot,
        snapshot.config,
        description=tr(request, "Изменение закрепления «{name}»", name=old_label),
        redirect_to=redirect_to,
        template_name="records/form.html",
        reservation=reservation,
        record_index=record_index,
        form_action=f"/records/{record_index}/edit",
        is_edit=True,
        values=_values_from_reservation(reservation),
        form_errors=form_errors,
    )


@router.post("/{record_index}/delete")
async def record_delete(
    record_index: int,
    request: Request,
    user: User = Depends(require_edit_config),
):
    denied = deny_if_not_writable(request, "/records")
    if denied is not None:
        return denied
    form = await verify_csrf(request)
    snapshot = request.app.state.backend.load_config()
    if form.get("revision") != snapshot.revision:
        return revision_conflict(request, "/records")
    reservation = _get_reservation(snapshot.config, record_index)
    label = reservation.name
    snapshot.config.reservations.pop(record_index)
    return stage_response(
        request,
        user,
        snapshot,
        snapshot.config,
        description=tr(request, "Удаление закрепления «{name}»", name=label),
        redirect_to="/records",
        template_name="records/list.html",
        **_list_context(snapshot.config, ""),
    )
