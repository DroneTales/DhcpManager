"""Semantic validation for the ISC DHCP configuration model."""

from __future__ import annotations

import ipaddress
import re

from dhcp_manager.backends.models import (
    DhcpConfig,
    ScopeOptions,
    ValidationIssue,
)
from dhcp_manager.i18n import translate_text

_MAC_RE = re.compile(r"^[0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5}$")
_HOST_NAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}$")


def _t(language: str, text: str, **values: object) -> str:
    return translate_text(language, text, **values)


def _ip(value: str) -> ipaddress.IPv4Address | None:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return None
    return address if isinstance(address, ipaddress.IPv4Address) else None


def _network(network: str, netmask: str) -> ipaddress.IPv4Network | None:
    try:
        return ipaddress.IPv4Network(f"{network}/{netmask}", strict=True)
    except ValueError:
        return None


def _scope_issues(
    options: ScopeOptions,
    where: str,
    issues: list[ValidationIssue],
    language: str = "ru",
) -> None:
    for field, label in (
        ("subnet_mask", _t(language, "Маска подсети")),
        ("broadcast_address", _t(language, "Broadcast-адрес")),
    ):
        value = getattr(options, field)
        if value and _ip(value) is None:
            issues.append(
                ValidationIssue(
                    message=_t(
                        language,
                        "{where}: {label} — некорректный IPv4-адрес.",
                        where=where,
                        label=label,
                    )
                )
            )
    for field, label in (
        ("routers", _t(language, "Шлюзы")),
        ("dns_servers", _t(language, "DNS-серверы")),
        ("ntp_servers", _t(language, "NTP-серверы")),
    ):
        for value in getattr(options, field):
            if _ip(value) is None:
                issues.append(
                    ValidationIssue(
                        message=_t(
                            language,
                            "{where}: {label} — некорректный IPv4-адрес «{value}».",
                            where=where,
                            label=label,
                            value=value,
                        )
                    )
                )
    for value in options.domain_search:
        if not value.strip():
            issues.append(
                ValidationIssue(
                    message=_t(language, "{where}: пустое имя в domain-search.", where=where)
                )
            )
    if "\n" in options.domain_name or "\r" in options.domain_name:
        issues.append(
            ValidationIssue(
                message=_t(
                    language,
                    "{where}: домен не должен содержать перевод строки.",
                    where=where,
                )
            )
        )
    for field, label in (
        ("default_lease_time", _t(language, "Время аренды по умолчанию")),
        ("max_lease_time", _t(language, "Максимальное время аренды")),
    ):
        value = getattr(options, field)
        if value is not None and value <= 0:
            issues.append(
                ValidationIssue(
                    message=_t(
                        language,
                        "{where}: {label} должно быть больше нуля.",
                        where=where,
                        label=label,
                    )
                )
            )
    default = options.default_lease_time
    maximum = options.max_lease_time
    if default is not None and maximum is not None and maximum < default:
        issues.append(
            ValidationIssue(
                message=_t(
                    language,
                    "{where}: максимальное время аренды меньше времени по умолчанию.",
                    where=where,
                )
            )
        )


def validate_config(config: DhcpConfig, language: str = "ru") -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    _scope_issues(config.server_options, _t(language, "Глобальные параметры"), issues, language)

    if config.next_server and _ip(config.next_server) is None:
        issues.append(
            ValidationIssue(
                message=_t(language, "next-server: некорректный IPv4-адрес.")
            )
        )

    networks: list[tuple[int, ipaddress.IPv4Network]] = []
    for index, subnet in enumerate(config.subnets):
        label = _t(
            language,
            "Сеть {network}/{netmask}",
            network=subnet.network,
            netmask=subnet.netmask,
        )
        network = _network(subnet.network, subnet.netmask)
        if network is None:
            issues.append(
                ValidationIssue(
                    message=_t(
                        language,
                        "{label}: некорректная сеть или маска. Укажите адрес сети, например 192.168.1.0.",
                        label=label,
                    )
                )
            )
        else:
            networks.append((index, network))
            for _prev_index, prev_network in networks[:-1]:
                if network.overlaps(prev_network):
                    issues.append(
                        ValidationIssue(
                            message=_t(
                                language,
                                "{label}: пересекается с сетью {other}.",
                                label=label,
                                other=prev_network.with_prefixlen,
                            )
                        )
                    )
                    break

        _scope_issues(subnet.options, label, issues, language)
        if network is not None:
            if subnet.options.subnet_mask and _ip(subnet.options.subnet_mask) != ipaddress.IPv4Address(
                subnet.netmask
            ):
                issues.append(
                    ValidationIssue(
                        message=_t(
                            language,
                            "{label}: option subnet-mask не совпадает с маской сети.",
                            label=label,
                        )
                    )
                )
            if subnet.options.broadcast_address and _ip(
                subnet.options.broadcast_address
            ) != network.broadcast_address:
                issues.append(
                    ValidationIssue(
                        message=_t(
                            language,
                            "{label}: broadcast-address не совпадает с сетью.",
                            label=label,
                        )
                    )
                )
            for router in subnet.options.routers:
                address = _ip(router)
                if address is not None and address not in network:
                    issues.append(
                        ValidationIssue(
                            message=_t(
                                language,
                                "{label}: шлюз {router} не принадлежит этой сети.",
                                label=label,
                                router=router,
                            )
                        )
                    )

        ranges: list[tuple[str, ipaddress.IPv4Address, ipaddress.IPv4Address]] = []
        for pool_index, pool in enumerate(subnet.pools, start=1):
            if pool.implicit:
                pool_label = _t(language, "{label}, основной диапазон", label=label)
            else:
                pool_label = _t(
                    language,
                    "{label}, пул {number}",
                    label=label,
                    number=pool_index,
                )
            if not pool.implicit:
                _scope_issues(pool.options, pool_label, issues, language)
                if network is not None:
                    for router in pool.options.routers:
                        address = _ip(router)
                        if address is not None and address not in network:
                            issues.append(
                                ValidationIssue(
                                    message=_t(
                                        language,
                                        "{label}: шлюз {router} не принадлежит этой сети.",
                                        label=pool_label,
                                        router=router,
                                    )
                                )
                            )
            for ip_range in pool.ranges:
                start, end = _ip(ip_range.start), _ip(ip_range.end)
                if start is None or end is None:
                    issues.append(
                        ValidationIssue(
                            message=_t(
                                language,
                                "{label}: диапазон должен содержать корректные IPv4-адреса.",
                                label=pool_label,
                            )
                        )
                    )
                    continue
                if start > end:
                    issues.append(
                        ValidationIssue(
                            message=_t(
                                language,
                                "{label}: начало диапазона {start} больше конца {end}.",
                                label=pool_label,
                                start=start,
                                end=end,
                            )
                        )
                    )
                    continue
                if network is not None:
                    first = int(network.network_address) + 1
                    last = int(network.broadcast_address) - 1
                    if int(start) < first or int(end) > last:
                        issues.append(
                            ValidationIssue(
                                message=_t(
                                    language,
                                    "{label}: диапазон {start}–{end} выходит за пределы "
                                    "адресов узлов сети {network}.",
                                    label=pool_label,
                                    start=start,
                                    end=end,
                                    network=network.with_prefixlen,
                                )
                            )
                        )
                    for other_label, other_start, other_end in ranges:
                        if start <= other_end and end >= other_start:
                            issues.append(
                                ValidationIssue(
                                    message=_t(
                                        language,
                                        "{label}: диапазон {start}–{end} пересекается "
                                        "с {other_label} ({other_start}–{other_end}).",
                                        label=pool_label,
                                        start=start,
                                        end=end,
                                        other_label=other_label,
                                        other_start=other_start,
                                        other_end=other_end,
                                    )
                                )
                            )
                            break
                ranges.append((pool_label, start, end))

    # Reservation checks.
    seen_names: set[str] = set()
    seen_macs: dict[str, int] = {}
    seen_ips: dict[str, int] = {}
    for index, reservation in enumerate(config.reservations):
        label = _t(
            language,
            "Закрепление «{name}»",
            name=reservation.name or _t(language, "без имени"),
        )
        name_key = reservation.name.casefold()
        if not _HOST_NAME_RE.fullmatch(reservation.name or ""):
            issues.append(
                ValidationIssue(
                    message=_t(
                        language,
                        "{label}: имя должно начинаться с буквы, цифры или _ и содержать только "
                        "буквы, цифры, ., - и _.",
                        label=label,
                    )
                )
            )
        if name_key in seen_names:
            issues.append(
                ValidationIssue(
                    message=_t(language, "{label}: имя закрепления уже используется.", label=label)
                )
            )
        seen_names.add(name_key)
        if not _MAC_RE.fullmatch(reservation.mac or ""):
            issues.append(
                ValidationIssue(
                    message=_t(
                        language,
                        "{label}: MAC-адрес должен иметь вид XX:XX:XX:XX:XX:XX.",
                        label=label,
                    )
                )
            )
        else:
            mac_key = reservation.mac.upper()
            if mac_key in seen_macs:
                other_name = config.reservations[seen_macs[mac_key]].name
                issues.append(
                    ValidationIssue(
                        message=_t(
                            language,
                            "{label}: MAC-адрес уже закреплён за «{other}».",
                            label=label,
                            other=other_name,
                        )
                    )
                )
            else:
                seen_macs[mac_key] = index
        address = _ip(reservation.ip)
        if address is None:
            issues.append(
                ValidationIssue(
                    message=_t(language, "{label}: некорректный IPv4-адрес.", label=label)
                )
            )
        else:
            ip_key = str(address)
            if ip_key in seen_ips:
                other_name = config.reservations[seen_ips[ip_key]].name
                issues.append(
                    ValidationIssue(
                        message=_t(
                            language,
                            "{label}: IP-адрес {ip} уже закреплён за «{other}».",
                            label=label,
                            ip=ip_key,
                            other=other_name,
                        )
                    )
                )
            else:
                seen_ips[ip_key] = index

        _scope_issues(reservation.options, label, issues, language)
        containing = [network for _, network in networks if address is not None and address in network]
        if address is not None and not containing:
            issues.append(
                ValidationIssue(
                    message=_t(
                        language,
                        "{label}: адрес {address} не принадлежит ни одной настроенной сети.",
                        label=label,
                        address=address,
                    )
                )
            )
        if containing and address is not None:
            network = containing[0]
            if address in (network.network_address, network.broadcast_address):
                issues.append(
                    ValidationIssue(
                        message=_t(
                            language,
                            "{label}: адрес {address} является адресом сети или broadcast.",
                            label=label,
                            address=address,
                        )
                    )
                )
            if reservation.options.subnet_mask:
                mask = _ip(reservation.options.subnet_mask)
                if mask is None or mask != ipaddress.IPv4Address(str(network.netmask)):
                    issues.append(
                        ValidationIssue(
                            message=_t(
                                language,
                                "{label}: option subnet-mask не совпадает с маской сети.",
                                label=label,
                            )
                        )
                    )
            for ip_range, pool_label in _ranges_for_network(config, network, language):
                start, end = _ip(ip_range.start), _ip(ip_range.end)
                if start is not None and end is not None and start <= address <= end:
                    issues.append(
                        ValidationIssue(
                            message=_t(
                                language,
                                "{label}: адрес {address} попадает в динамический диапазон "
                                "{start}–{end} ({pool}). Выберите адрес вне пула.",
                                label=label,
                                address=address,
                                start=start,
                                end=end,
                                pool=pool_label,
                            )
                        )
                    )
                    break
            if reservation.options.routers:
                for router in reservation.options.routers:
                    router_ip = _ip(router)
                    if router_ip is not None and router_ip not in network:
                        issues.append(
                            ValidationIssue(
                                message=_t(
                                    language,
                                    "{label}: шлюз {router} не принадлежит этой сети.",
                                    label=label,
                                    router=router,
                                )
                            )
                        )
            effective_routers = set(config.server_options.routers)
            for subnet in config.subnets:
                subnet_network = _network(subnet.network, subnet.netmask)
                if subnet_network is not None and address in subnet_network:
                    effective_routers.update(subnet.options.routers)
            if str(address) in effective_routers:
                issues.append(
                    ValidationIssue(
                        message=_t(
                            language,
                            "{label}: адрес {address} используется как шлюз.",
                            label=label,
                            address=address,
                        )
                    )
                )

    return issues


def _ranges_for_network(
    config: DhcpConfig, network: ipaddress.IPv4Network, language: str = "ru"
):
    for subnet in config.subnets:
        candidate = _network(subnet.network, subnet.netmask)
        if candidate != network:
            continue
        for pool in subnet.pools:
            for ip_range in pool.ranges:
                label = (
                    _t(language, "основной диапазон")
                    if pool.implicit
                    else _t(language, "пул")
                )
                yield ip_range, label
