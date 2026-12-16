"""Semantic validation for the ISC DHCP configuration model."""

from __future__ import annotations

import ipaddress
import re

from dhcp_manager.backends.models import (
    DhcpConfig,
    ScopeOptions,
    ValidationIssue,
)

_MAC_RE = re.compile(r"^[0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5}$")
_HOST_NAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}$")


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
) -> None:
    for field, label in (
        ("subnet_mask", "Маска подсети"),
        ("broadcast_address", "Broadcast-адрес"),
    ):
        value = getattr(options, field)
        if value and _ip(value) is None:
            issues.append(ValidationIssue(message=f"{where}: {label} — некорректный IPv4-адрес."))
    for field, label in (
        ("routers", "Шлюзы"),
        ("dns_servers", "DNS-серверы"),
        ("ntp_servers", "NTP-серверы"),
    ):
        for value in getattr(options, field):
            if _ip(value) is None:
                issues.append(
                    ValidationIssue(message=f"{where}: {label} — некорректный IPv4-адрес «{value}».")
                )
    for value in options.domain_search:
        if not value.strip():
            issues.append(ValidationIssue(message=f"{where}: пустое имя в domain-search."))
    if "\n" in options.domain_name or "\r" in options.domain_name:
        issues.append(ValidationIssue(message=f"{where}: домен не должен содержать перевод строки."))
    for field, label in (
        ("default_lease_time", "Время аренды по умолчанию"),
        ("max_lease_time", "Максимальное время аренды"),
    ):
        value = getattr(options, field)
        if value is not None and value <= 0:
            issues.append(ValidationIssue(message=f"{where}: {label} должно быть больше нуля."))
    default = options.default_lease_time
    maximum = options.max_lease_time
    if default is not None and maximum is not None and maximum < default:
        issues.append(
            ValidationIssue(
                message=f"{where}: максимальное время аренды меньше времени по умолчанию."
            )
        )


def validate_config(config: DhcpConfig) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    _scope_issues(config.server_options, "Глобальные параметры", issues)

    if config.next_server and _ip(config.next_server) is None:
        issues.append(ValidationIssue(message="next-server: некорректный IPv4-адрес."))

    networks: list[tuple[int, ipaddress.IPv4Network]] = []
    for index, subnet in enumerate(config.subnets):
        label = f"Сеть {subnet.network}/{subnet.netmask}"
        network = _network(subnet.network, subnet.netmask)
        if network is None:
            issues.append(
                ValidationIssue(
                    message=f"{label}: некорректная сеть или маска. Укажите адрес сети, например 192.168.1.0."
                )
            )
        else:
            networks.append((index, network))
            for _prev_index, prev_network in networks[:-1]:
                if network.overlaps(prev_network):
                    issues.append(
                        ValidationIssue(
                            message=(
                                f"{label}: пересекается с сетью "
                                f"{prev_network.with_prefixlen}."
                            )
                        )
                    )
                    break

        _scope_issues(subnet.options, label, issues)
        if network is not None:
            if subnet.options.subnet_mask and _ip(subnet.options.subnet_mask) != ipaddress.IPv4Address(
                subnet.netmask
            ):
                issues.append(
                    ValidationIssue(message=f"{label}: option subnet-mask не совпадает с маской сети.")
                )
            if subnet.options.broadcast_address and _ip(
                subnet.options.broadcast_address
            ) != network.broadcast_address:
                issues.append(
                    ValidationIssue(message=f"{label}: broadcast-address не совпадает с сетью.")
                )
            for router in subnet.options.routers:
                address = _ip(router)
                if address is not None and address not in network:
                    issues.append(
                        ValidationIssue(message=f"{label}: шлюз {router} не принадлежит этой сети.")
                    )

        ranges: list[tuple[str, ipaddress.IPv4Address, ipaddress.IPv4Address]] = []
        for pool_index, pool in enumerate(subnet.pools, start=1):
            pool_label = (
                f"{label}, основной диапазон"
                if pool.implicit
                else f"{label}, пул {pool_index}"
            )
            if not pool.implicit:
                _scope_issues(pool.options, pool_label, issues)
                if network is not None:
                    for router in pool.options.routers:
                        address = _ip(router)
                        if address is not None and address not in network:
                            issues.append(
                                ValidationIssue(
                                    message=f"{pool_label}: шлюз {router} не принадлежит этой сети."
                                )
                            )
            for ip_range in pool.ranges:
                start, end = _ip(ip_range.start), _ip(ip_range.end)
                if start is None or end is None:
                    issues.append(
                        ValidationIssue(
                            message=f"{pool_label}: диапазон должен содержать корректные IPv4-адреса."
                        )
                    )
                    continue
                if start > end:
                    issues.append(
                        ValidationIssue(
                            message=f"{pool_label}: начало диапазона {start} больше конца {end}."
                        )
                    )
                    continue
                if network is not None:
                    first = int(network.network_address) + 1
                    last = int(network.broadcast_address) - 1
                    if int(start) < first or int(end) > last:
                        issues.append(
                            ValidationIssue(
                                message=(
                                    f"{pool_label}: диапазон {start}–{end} выходит за пределы "
                                    f"адресов узлов сети {network.with_prefixlen}."
                                )
                            )
                        )
                    for other_label, other_start, other_end in ranges:
                        if start <= other_end and end >= other_start:
                            issues.append(
                                ValidationIssue(
                                    message=(
                                        f"{pool_label}: диапазон {start}–{end} пересекается "
                                        f"с {other_label} ({other_start}–{other_end})."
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
        label = f"Закрепление «{reservation.name or 'без имени'}»"
        name_key = reservation.name.casefold()
        if not _HOST_NAME_RE.fullmatch(reservation.name or ""):
            issues.append(
                ValidationIssue(
                    message=(
                        f"{label}: имя должно начинаться с буквы, цифры или _ и содержать только "
                        "буквы, цифры, ., - и _."
                    )
                )
            )
        if name_key in seen_names:
            issues.append(ValidationIssue(message=f"{label}: имя закрепления уже используется."))
        seen_names.add(name_key)
        if not _MAC_RE.fullmatch(reservation.mac or ""):
            issues.append(
                ValidationIssue(
                    message=f"{label}: MAC-адрес должен иметь вид XX:XX:XX:XX:XX:XX."
                )
            )
        else:
            mac_key = reservation.mac.upper()
            if mac_key in seen_macs:
                issues.append(
                    ValidationIssue(
                        message=(
                            f"{label}: MAC-адрес уже закреплён за "
                            f"«{config.reservations[seen_macs[mac_key]].name}»."
                        )
                    )
                )
            else:
                seen_macs[mac_key] = index
        address = _ip(reservation.ip)
        if address is None:
            issues.append(ValidationIssue(message=f"{label}: некорректный IPv4-адрес."))
        else:
            ip_key = str(address)
            if ip_key in seen_ips:
                issues.append(
                    ValidationIssue(
                        message=(
                            f"{label}: IP-адрес {ip_key} уже закреплён за "
                            f"«{config.reservations[seen_ips[ip_key]].name}»."
                        )
                    )
                )
            else:
                seen_ips[ip_key] = index

        _scope_issues(reservation.options, label, issues)
        containing = [network for _, network in networks if address is not None and address in network]
        if address is not None and not containing:
            issues.append(
                ValidationIssue(message=f"{label}: адрес {address} не принадлежит ни одной настроенной сети.")
            )
        if containing and address is not None:
            network = containing[0]
            if address in (network.network_address, network.broadcast_address):
                issues.append(
                    ValidationIssue(message=f"{label}: адрес {address} является адресом сети или broadcast.")
                )
            if reservation.options.subnet_mask:
                mask = _ip(reservation.options.subnet_mask)
                if mask is None or mask != ipaddress.IPv4Address(str(network.netmask)):
                    issues.append(
                        ValidationIssue(
                            message=f"{label}: option subnet-mask не совпадает с маской сети."
                        )
                    )
            for ip_range, pool_label in _ranges_for_network(config, network):
                start, end = _ip(ip_range.start), _ip(ip_range.end)
                if start is not None and end is not None and start <= address <= end:
                    issues.append(
                        ValidationIssue(
                            message=(
                                f"{label}: адрес {address} попадает в динамический диапазон "
                                f"{start}–{end} ({pool_label}). Выберите адрес вне пула."
                            )
                        )
                    )
                    break
            if reservation.options.routers:
                for router in reservation.options.routers:
                    router_ip = _ip(router)
                    if router_ip is not None and router_ip not in network:
                        issues.append(
                            ValidationIssue(message=f"{label}: шлюз {router} не принадлежит этой сети.")
                        )
            effective_routers = set(config.server_options.routers)
            for subnet in config.subnets:
                subnet_network = _network(subnet.network, subnet.netmask)
                if subnet_network is not None and address in subnet_network:
                    effective_routers.update(subnet.options.routers)
            if str(address) in effective_routers:
                issues.append(
                    ValidationIssue(message=f"{label}: адрес {address} используется как шлюз.")
                )

    return issues

def _ranges_for_network(config: DhcpConfig, network: ipaddress.IPv4Network):
    for subnet in config.subnets:
        candidate = _network(subnet.network, subnet.netmask)
        if candidate != network:
            continue
        for pool in subnet.pools:
            for ip_range in pool.ranges:
                yield ip_range, "основной диапазон" if pool.implicit else "пул"
