"""Subnets, dynamic ranges and pools."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse

from dhcp_manager.backends.models import Pool, ScopeOptions, Subnet

from ..csrf import verify_csrf
from ..deps import require_edit_config, require_view_config
from ..i18n import language_for_request, tr
from ..models import User
from ..services.forms import fill_scope_options, ranges_from_text, ranges_to_text
from ..templating import render
from ._stage import deny_if_not_writable, revision_conflict, stage_response

router = APIRouter(prefix="/networks")


def _get_subnet(config, index: int) -> Subnet:
    if index < 0 or index >= len(config.subnets):
        raise HTTPException(status_code=404, detail="Сеть не найдена.")
    return config.subnets[index]


def _get_pool(subnet: Subnet, index: int) -> Pool:
    if index < 0 or index >= len(subnet.pools):
        raise HTTPException(status_code=404, detail="Пул не найден.")
    return subnet.pools[index]


def _subnet_values(network: str, netmask: str, options: ScopeOptions, ranges_text: str = "") -> dict:
    return {
        "network": network,
        "netmask": netmask,
        "options": options,
        "ranges_text": ranges_text,
    }


def _pool_values(options: ScopeOptions, ranges_text: str) -> dict:
    return {"options": options, "ranges_text": ranges_text}


@router.get("", response_class=HTMLResponse)
def network_list(request: Request, user: User = Depends(require_view_config)):
    snapshot = request.app.state.backend.load_config()
    return render(
        request,
        "networks/list.html",
        user=user,
        snapshot=snapshot,
        config=snapshot.config,
        issues=[],
        form_errors=[],
        native_result=None,
        error=None,
    )


@router.get("/new", response_class=HTMLResponse)
def network_new_form(request: Request, user: User = Depends(require_view_config)):
    snapshot = request.app.state.backend.load_config()
    values = _subnet_values("", "255.255.255.0", ScopeOptions())
    return render(
        request,
        "networks/form.html",
        user=user,
        snapshot=snapshot,
        config=snapshot.config,
        subnet=None,
        form_action="/networks/new",
        is_edit=False,
        values=values,
        issues=[],
        form_errors=[],
        native_result=None,
        error=None,
    )


@router.post("/new")
async def network_new_submit(
    request: Request,
    user: User = Depends(require_edit_config),
):
    redirect_to = "/networks"
    denied = deny_if_not_writable(request, redirect_to)
    if denied is not None:
        return denied
    form = await verify_csrf(request)
    snapshot = request.app.state.backend.load_config()
    if form.get("revision") != snapshot.revision:
        return revision_conflict(request, redirect_to)
    config = snapshot.config
    network = str(form.get("network") or "").strip()
    netmask = str(form.get("netmask") or "").strip()
    subnet = Subnet(network=network, netmask=netmask, options=ScopeOptions())
    form_errors = fill_scope_options(form, subnet.options, language_for_request(request))
    ranges_text = str(form.get("ranges") or "")
    language = language_for_request(request)
    ranges, range_errors = ranges_from_text(ranges_text, language)
    form_errors.extend(range_errors)
    if ranges:
        subnet.pools.append(Pool(ranges=ranges, implicit=True))
    if not form_errors:
        config.subnets.append(subnet)
    return stage_response(
        request,
        user,
        snapshot,
        config,
        description=tr(request, "Добавление сети {network}/{netmask}", network=network, netmask=netmask),
        redirect_to=redirect_to,
        template_name="networks/form.html",
        subnet=None,
        form_action="/networks/new",
        is_edit=False,
        values=_subnet_values(network, netmask, subnet.options, ranges_text),
        form_errors=form_errors,
    )


@router.get("/{network_index}/edit", response_class=HTMLResponse)
def network_edit_form(
    network_index: int,
    request: Request,
    user: User = Depends(require_view_config),
):
    snapshot = request.app.state.backend.load_config()
    subnet = _get_subnet(snapshot.config, network_index)
    values = _subnet_values(subnet.network, subnet.netmask, subnet.options)
    return render(
        request,
        "networks/form.html",
        user=user,
        snapshot=snapshot,
        config=snapshot.config,
        subnet=subnet,
        subnet_index=network_index,
        form_action=f"/networks/{network_index}/edit",
        is_edit=True,
        values=values,
        issues=[],
        form_errors=[],
        native_result=None,
        error=None,
    )


@router.post("/{network_index}/edit")
async def network_edit_submit(
    network_index: int,
    request: Request,
    user: User = Depends(require_edit_config),
):
    redirect_to = f"/networks/{network_index}/edit"
    denied = deny_if_not_writable(request, redirect_to)
    if denied is not None:
        return denied
    form = await verify_csrf(request)
    snapshot = request.app.state.backend.load_config()
    subnet = _get_subnet(snapshot.config, network_index)
    if form.get("revision") != snapshot.revision:
        return revision_conflict(request, "/networks")
    old_label = f"{subnet.network}/{subnet.netmask}"
    subnet.network = str(form.get("network") or "").strip()
    subnet.netmask = str(form.get("netmask") or "").strip()
    form_errors = fill_scope_options(form, subnet.options, language_for_request(request))
    return stage_response(
        request,
        user,
        snapshot,
        snapshot.config,
        description=tr(request, "Изменение сети {network}", network=old_label),
        redirect_to=redirect_to,
        template_name="networks/form.html",
        subnet=subnet,
        subnet_index=network_index,
        form_action=f"/networks/{network_index}/edit",
        is_edit=True,
        values=_subnet_values(subnet.network, subnet.netmask, subnet.options),
        form_errors=form_errors,
    )


@router.post("/{network_index}/delete")
async def network_delete(
    network_index: int,
    request: Request,
    user: User = Depends(require_edit_config),
):
    denied = deny_if_not_writable(request, "/networks")
    if denied is not None:
        return denied
    form = await verify_csrf(request)
    snapshot = request.app.state.backend.load_config()
    if form.get("revision") != snapshot.revision:
        return revision_conflict(request, "/networks")
    subnet = _get_subnet(snapshot.config, network_index)
    label = f"{subnet.network}/{subnet.netmask}"
    snapshot.config.subnets.pop(network_index)
    return stage_response(
        request,
        user,
        snapshot,
        snapshot.config,
        description=tr(request, "Удаление сети {network}", network=label),
        redirect_to="/networks",
        template_name="networks/list.html",
    )


def _render_range_form(
    request: Request,
    user: User,
    snapshot,
    subnet: Subnet,
    subnet_index: int,
    values: dict,
    *,
    issues=None,
    form_errors=None,
    native_result=None,
    error=None,
):
    return render(
        request,
        "pools/range_form.html",
        user=user,
        snapshot=snapshot,
        config=snapshot.config,
        subnet=subnet,
        subnet_index=subnet_index,
        values=values,
        issues=issues or [],
        form_errors=form_errors or [],
        native_result=native_result,
        error=error,
    )


@router.get("/{network_index}/ranges/new", response_class=HTMLResponse)
def range_new_form(
    network_index: int,
    request: Request,
    user: User = Depends(require_view_config),
):
    snapshot = request.app.state.backend.load_config()
    subnet = _get_subnet(snapshot.config, network_index)
    return _render_range_form(
        request, user, snapshot, subnet, network_index, {"ranges_text": ""}
    )


@router.post("/{network_index}/ranges/new")
async def range_new_submit(
    network_index: int,
    request: Request,
    user: User = Depends(require_edit_config),
):
    redirect_to = f"/networks/{network_index}/edit"
    denied = deny_if_not_writable(request, redirect_to)
    if denied is not None:
        return denied
    form = await verify_csrf(request)
    snapshot = request.app.state.backend.load_config()
    subnet = _get_subnet(snapshot.config, network_index)
    if form.get("revision") != snapshot.revision:
        return revision_conflict(request, redirect_to)
    ranges_text = str(form.get("ranges") or "")
    ranges, form_errors = ranges_from_text(ranges_text, language_for_request(request))
    if not ranges and not form_errors:
        form_errors.append(tr(request, "Укажите хотя бы один диапазон."))
    implicit_index = next((i for i, pool in enumerate(subnet.pools) if pool.implicit), None)
    if not form_errors:
        if implicit_index is None:
            subnet.pools.append(Pool(ranges=ranges, implicit=True))
        else:
            subnet.pools[implicit_index].ranges.extend(ranges)
    if form_errors:
        return _render_range_form(
            request,
            user,
            snapshot,
            subnet,
            network_index,
            {"ranges_text": ranges_text},
            form_errors=form_errors,
            issues=[],
        )
    return stage_response(
        request,
        user,
        snapshot,
        snapshot.config,
        description=tr(
            request,
            "Добавление диапазона в сеть {network}/{netmask}",
            network=subnet.network,
            netmask=subnet.netmask,
        ),
        redirect_to=redirect_to,
        template_name="pools/range_form.html",
        subnet=subnet,
        subnet_index=network_index,
        values={"ranges_text": ranges_text},
    )


def _render_pool_form(
    request: Request,
    user: User,
    snapshot,
    subnet: Subnet,
    network_index: int,
    pool: Pool | None,
    pool_index: int | None,
    form_action: str,
    is_edit: bool,
    values: dict,
    *,
    issues=None,
    form_errors=None,
    native_result=None,
    error=None,
):
    return render(
        request,
        "pools/form.html",
        user=user,
        snapshot=snapshot,
        config=snapshot.config,
        subnet=subnet,
        subnet_index=network_index,
        pool=pool,
        pool_index=pool_index,
        form_action=form_action,
        is_edit=is_edit,
        values=values,
        issues=issues or [],
        form_errors=form_errors or [],
        native_result=native_result,
        error=error,
    )


@router.get("/{network_index}/pools/new", response_class=HTMLResponse)
def pool_new_form(
    network_index: int,
    request: Request,
    user: User = Depends(require_view_config),
):
    snapshot = request.app.state.backend.load_config()
    subnet = _get_subnet(snapshot.config, network_index)
    return _render_pool_form(
        request,
        user,
        snapshot,
        subnet,
        network_index,
        None,
        None,
        f"/networks/{network_index}/pools/new",
        False,
        _pool_values(ScopeOptions(), ""),
    )


@router.post("/{network_index}/pools/new")
async def pool_new_submit(
    network_index: int,
    request: Request,
    user: User = Depends(require_edit_config),
):
    redirect_to = f"/networks/{network_index}/edit"
    denied = deny_if_not_writable(request, redirect_to)
    if denied is not None:
        return denied
    form = await verify_csrf(request)
    snapshot = request.app.state.backend.load_config()
    subnet = _get_subnet(snapshot.config, network_index)
    if form.get("revision") != snapshot.revision:
        return revision_conflict(request, redirect_to)
    ranges_text = str(form.get("ranges") or "")
    language = language_for_request(request)
    ranges, form_errors = ranges_from_text(ranges_text, language)
    if not ranges and not form_errors:
        form_errors.append(tr(request, "Укажите хотя бы один диапазон."))
    options = ScopeOptions()
    form_errors.extend(fill_scope_options(form, options, language))
    if form_errors:
        return _render_pool_form(
            request,
            user,
            snapshot,
            subnet,
            network_index,
            None,
            None,
            f"/networks/{network_index}/pools/new",
            False,
            _pool_values(options, ranges_text),
            form_errors=form_errors,
        )
    subnet.pools.append(Pool(ranges=ranges, options=options))
    return stage_response(
        request,
        user,
        snapshot,
        snapshot.config,
        description=tr(
            request,
            "Добавление пула в сеть {network}/{netmask}",
            network=subnet.network,
            netmask=subnet.netmask,
        ),
        redirect_to=redirect_to,
        template_name="pools/form.html",
        subnet=subnet,
        subnet_index=network_index,
        pool=None,
        pool_index=None,
        form_action=f"/networks/{network_index}/pools/new",
        is_edit=False,
        values=_pool_values(options, ranges_text),
    )


@router.get("/{network_index}/pools/{pool_index}/edit", response_class=HTMLResponse)
def pool_edit_form(
    network_index: int,
    pool_index: int,
    request: Request,
    user: User = Depends(require_view_config),
):
    snapshot = request.app.state.backend.load_config()
    subnet = _get_subnet(snapshot.config, network_index)
    pool = _get_pool(subnet, pool_index)
    return _render_pool_form(
        request,
        user,
        snapshot,
        subnet,
        network_index,
        pool,
        pool_index,
        f"/networks/{network_index}/pools/{pool_index}/edit",
        True,
        _pool_values(pool.options, ranges_to_text(pool.ranges)),
    )


@router.post("/{network_index}/pools/{pool_index}/edit")
async def pool_edit_submit(
    network_index: int,
    pool_index: int,
    request: Request,
    user: User = Depends(require_edit_config),
):
    redirect_to = f"/networks/{network_index}/edit"
    denied = deny_if_not_writable(request, redirect_to)
    if denied is not None:
        return denied
    form = await verify_csrf(request)
    snapshot = request.app.state.backend.load_config()
    subnet = _get_subnet(snapshot.config, network_index)
    pool = _get_pool(subnet, pool_index)
    if form.get("revision") != snapshot.revision:
        return revision_conflict(request, redirect_to)
    ranges_text = str(form.get("ranges") or "")
    language = language_for_request(request)
    ranges, form_errors = ranges_from_text(ranges_text, language)
    options = pool.options if not pool.implicit else ScopeOptions()
    if not pool.implicit:
        form_errors.extend(fill_scope_options(form, options, language))
    if form_errors:
        return _render_pool_form(
            request,
            user,
            snapshot,
            subnet,
            network_index,
            pool,
            pool_index,
            redirect_to + f"/pools/{pool_index}/edit",
            True,
            _pool_values(options, ranges_text),
            form_errors=form_errors,
        )
    pool.ranges = ranges
    # An empty synthetic pool would vanish after rendering; remove it now.
    if pool.implicit and not ranges:
        subnet.pools.pop(pool_index)
    if pool.implicit:
        description = tr(
            request,
            "Изменение диапазонов сети {network}/{netmask}",
            network=subnet.network,
            netmask=subnet.netmask,
        )
    else:
        description = tr(
            request,
            "Изменение пула в сети {network}/{netmask}",
            network=subnet.network,
            netmask=subnet.netmask,
        )
    return stage_response(
        request,
        user,
        snapshot,
        snapshot.config,
        description=description,
        redirect_to=redirect_to,
        template_name="pools/form.html",
        subnet=subnet,
        subnet_index=network_index,
        pool=None if pool.implicit and not ranges else pool,
        pool_index=pool_index,
        form_action=f"/networks/{network_index}/pools/{pool_index}/edit",
        is_edit=True,
        values=_pool_values(options, ranges_text),
    )


@router.post("/{network_index}/pools/{pool_index}/delete")
async def pool_delete(
    network_index: int,
    pool_index: int,
    request: Request,
    user: User = Depends(require_edit_config),
):
    redirect_to = f"/networks/{network_index}/edit"
    denied = deny_if_not_writable(request, redirect_to)
    if denied is not None:
        return denied
    form = await verify_csrf(request)
    snapshot = request.app.state.backend.load_config()
    subnet = _get_subnet(snapshot.config, network_index)
    _get_pool(subnet, pool_index)
    if form.get("revision") != snapshot.revision:
        return revision_conflict(request, redirect_to)
    subnet.pools.pop(pool_index)
    return stage_response(
        request,
        user,
        snapshot,
        snapshot.config,
        description=tr(
            request,
            "Удаление пула из сети {network}/{netmask}",
            network=subnet.network,
            netmask=subnet.netmask,
        ),
        redirect_to=redirect_to,
        template_name="networks/form.html",
        subnet=subnet,
        subnet_index=network_index,
        form_action=f"/networks/{network_index}/edit",
        is_edit=True,
        values=_subnet_values(subnet.network, subnet.netmask, subnet.options),
    )
