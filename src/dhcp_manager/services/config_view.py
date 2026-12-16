"""Read-only helpers to present effective scoped options in forms and lists."""

from __future__ import annotations

import ipaddress

from dhcp_manager.backends.models import DhcpConfig, Reservation, ScopeOptions


def _merge(base: ScopeOptions, override: ScopeOptions) -> ScopeOptions:
    result = base.model_copy(deep=True)
    for field in ("domain_name", "subnet_mask", "broadcast_address"):
        value = getattr(override, field)
        if value:
            setattr(result, field, value)
    for field in ("domain_search", "dns_servers", "routers", "ntp_servers"):
        value = getattr(override, field)
        if value:
            setattr(result, field, list(value))
    for field in ("default_lease_time", "max_lease_time"):
        value = getattr(override, field)
        if value is not None:
            setattr(result, field, value)
    result.extras = []
    return result


def _address(value: str) -> ipaddress.IPv4Address | None:
    try:
        parsed = ipaddress.ip_address(value)
    except ValueError:
        return None
    return parsed if isinstance(parsed, ipaddress.IPv4Address) else None


def subnet_for_ip(config: DhcpConfig, ip: str) -> int | None:
    address = _address(ip)
    if address is None:
        return None
    for index, subnet in enumerate(config.subnets):
        try:
            network = ipaddress.IPv4Network(f"{subnet.network}/{subnet.netmask}", strict=False)
        except ValueError:
            continue
        if address in network:
            return index
    return None


def effective_for_subnet(config: DhcpConfig, subnet_index: int) -> ScopeOptions:
    return _merge(config.server_options, config.subnets[subnet_index].options)


def effective_for_pool(config: DhcpConfig, subnet_index: int, pool_index: int) -> ScopeOptions:
    base = effective_for_subnet(config, subnet_index)
    return _merge(base, config.subnets[subnet_index].pools[pool_index].options)


def effective_for_reservation(config: DhcpConfig, reservation: Reservation) -> ScopeOptions:
    base = config.server_options
    index = subnet_for_ip(config, reservation.ip)
    if index is not None:
        base = _merge(base, config.subnets[index].options)
    return _merge(base, reservation.options)

