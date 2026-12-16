"""Backend-neutral DHCP configuration model.

The web/core layer only works with these models. A backend plugin translates
between this model and the native configuration of a concrete DHCP server.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ScopeOptions(BaseModel):
    """Options and lease timers that can be defined at several scopes."""

    domain_name: str = ""
    domain_search: list[str] = Field(default_factory=list)
    dns_servers: list[str] = Field(default_factory=list)
    routers: list[str] = Field(default_factory=list)
    subnet_mask: str = ""
    broadcast_address: str = ""
    ntp_servers: list[str] = Field(default_factory=list)
    default_lease_time: int | None = None
    max_lease_time: int | None = None
    # Native statements that this version does not edit. They are preserved
    # verbatim so opening and saving a config never silently drops them.
    extras: list[str] = Field(default_factory=list)


class IpRange(BaseModel):
    start: str
    end: str


class Pool(BaseModel):
    ranges: list[IpRange] = Field(default_factory=list)
    options: ScopeOptions = Field(default_factory=ScopeOptions)
    implicit: bool = False
    extras: list[str] = Field(default_factory=list)


class Subnet(BaseModel):
    network: str
    netmask: str
    options: ScopeOptions = Field(default_factory=ScopeOptions)
    pools: list[Pool] = Field(default_factory=list)
    extras: list[str] = Field(default_factory=list)


class Reservation(BaseModel):
    name: str
    mac: str
    ip: str
    options: ScopeOptions = Field(default_factory=ScopeOptions)
    extras: list[str] = Field(default_factory=list)


class DhcpConfig(BaseModel):
    authoritative: bool = False
    server_options: ScopeOptions = Field(default_factory=ScopeOptions)
    next_server: str = ""
    boot_file: str = ""
    subnets: list[Subnet] = Field(default_factory=list)
    reservations: list[Reservation] = Field(default_factory=list)
    extras: list[str] = Field(default_factory=list)
    comments: list[str] = Field(default_factory=list)


class BackendCapabilities(BaseModel):
    shared_networks: bool = False
    global_settings: bool = True
    subnets: bool = True
    pools: bool = True
    reservations: bool = True
    raw_config: bool = True
    leases: bool = False


class BackendProbe(BaseModel):
    backend_id: str
    backend_name: str
    installed: bool
    service_state: str
    version: str = ""
    config_path: str = ""
    config_readable: bool = False
    healthy: bool = False
    detail: str = ""


class ConfigSnapshot(BaseModel):
    config: DhcpConfig
    revision: str
    source_text: str


class ValidationIssue(BaseModel):
    severity: Literal["error", "warning"] = "error"
    message: str
    field: str | None = None


class ValidationResult(BaseModel):
    ok: bool
    message: str = ""
    output: str = ""


class ApplyResult(BaseModel):
    ok: bool
    message: str
    revision: str | None = None
    rolled_back: bool = False
    output: str = ""

