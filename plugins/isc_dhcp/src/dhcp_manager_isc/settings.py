"""Runtime settings for the ISC DHCP adapter."""

from __future__ import annotations

import os
import shlex
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class IscSettings:
    config_path: Path
    dhcpd_binary: str
    service_name: str
    backups_dir: Path
    helper_command: tuple[str, ...] | None = None
    local: bool = False

    @classmethod
    def from_options(cls, options: Mapping[str, object] | None) -> IscSettings:
        options = dict(options or {})
        default_helper = tuple(
            ["sudo", "-n", str(Path(sys.executable).with_name("dhcp-manager-isc-ctl"))]
        )
        raw_helper = options.get("helper_command")
        if raw_helper is None or raw_helper == "":
            helper: tuple[str, ...] | None = default_helper
        elif isinstance(raw_helper, str):
            helper = tuple(shlex.split(raw_helper))
        else:
            helper = tuple(str(part) for part in raw_helper)  # type: ignore[union-attr]
        return cls(
            config_path=Path(
                str(options.get("config_path") or "/etc/dhcp/dhcpd.conf")
            ),
            dhcpd_binary=str(options.get("dhcpd_binary") or "/usr/sbin/dhcpd"),
            service_name=str(options.get("service_name") or "isc-dhcp-server"),
            backups_dir=Path(
                str(options.get("backups_dir") or "/var/lib/dhcp-manager/backups")
            ),
            helper_command=helper,
            local=bool(options.get("local", False)),
        )


def options_from_env() -> dict[str, object]:
    return {
        "config_path": os.environ.get("DHCPM_ISC_CONFIG_PATH", "/etc/dhcp/dhcpd.conf"),
        "dhcpd_binary": os.environ.get("DHCPM_ISC_BINARY", "/usr/sbin/dhcpd"),
        "service_name": os.environ.get("DHCPM_ISC_SERVICE", "isc-dhcp-server"),
        "backups_dir": os.environ.get(
            "DHCPM_ISC_BACKUPS_DIR", "/var/lib/dhcp-manager/backups"
        ),
        "helper_command": os.environ.get("DHCPM_ISC_HELPER", ""),
    }

