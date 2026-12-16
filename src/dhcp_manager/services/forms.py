"""Form parsing helpers shared by the configuration pages."""

from __future__ import annotations

import re

from dhcp_manager.backends.models import IpRange, ScopeOptions

from ..i18n import translate_text

_SEPARATOR_RE = re.compile(r"[,\n]+")
_MAC_CLEAN_RE = re.compile(r"[^0-9A-Fa-f]")


def split_list(value: object) -> list[str]:
    text = str(value or "")
    return [part.strip() for part in _SEPARATOR_RE.split(text) if part.strip()]


def ranges_from_text(value: object, language: str = "ru") -> tuple[list[IpRange], list[str]]:
    ranges: list[IpRange] = []
    errors: list[str] = []
    for number, raw in enumerate(str(value or "").splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        parts = re.split(r"\s+|(?<=\d)-(?=\d)", line)
        parts = [part for part in parts if part]
        if len(parts) != 2:
            errors.append(
                translate_text(
                    language,
                    "Строка {n}: укажите начало и конец диапазона через пробел, "
                    "например 192.168.1.200 192.168.1.250.",
                    n=number,
                )
            )
            continue
        ranges.append(IpRange(start=parts[0], end=parts[1]))
    return ranges, errors


def ranges_to_text(ranges: list[IpRange]) -> str:
    return "\n".join(f"{item.start} {item.end}" for item in ranges)


def normalise_mac(value: str) -> str:
    cleaned = _MAC_CLEAN_RE.sub("", value or "").upper()
    if len(cleaned) == 12:
        return ":".join(cleaned[i : i + 2] for i in range(0, 12, 2))
    # Leave invalid values visible so validation can report them.
    return (value or "").strip().upper().replace("-", ":")


def _optional_int(
    form, name: str, label: str, errors: list[str], language: str = "ru"
) -> int | None:
    raw = str(form.get(name) or "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        errors.append(
            translate_text(language, "{label}: введите целое число секунд.", label=label)
        )
        return None


def fill_scope_options(form, target: ScopeOptions, language: str = "ru") -> list[str]:
    """Update a ScopeOptions object from standard form field names."""
    errors: list[str] = []
    target.domain_name = str(form.get("domain_name") or "").strip()
    target.domain_search = split_list(form.get("domain_search"))
    target.dns_servers = split_list(form.get("dns_servers"))
    target.routers = split_list(form.get("routers"))
    target.subnet_mask = str(form.get("subnet_mask") or "").strip()
    target.broadcast_address = str(form.get("broadcast_address") or "").strip()
    target.ntp_servers = split_list(form.get("ntp_servers"))
    target.default_lease_time = _optional_int(
        form,
        "default_lease_time",
        translate_text(language, "Время аренды по умолчанию"),
        errors,
        language,
    )
    target.max_lease_time = _optional_int(
        form,
        "max_lease_time",
        translate_text(language, "Максимальное время аренды"),
        errors,
        language,
    )
    return errors
