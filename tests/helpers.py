from __future__ import annotations

import hashlib
import re
from contextlib import contextmanager
from pathlib import Path

from dhcp_manager_isc.backend import IscDhcpBackend
from fastapi.testclient import TestClient

from dhcp_manager.backends import (
    ApplyResult,
    BackendProbe,
    ValidationResult,
)
from dhcp_manager.config import AppSettings
from dhcp_manager.main import create_app

BASE_CONFIG = """# test DHCP config
option domain-name "example.test";
default-lease-time 600;
max-lease-time 7200;

subnet 192.0.2.0 netmask 255.255.255.0 {
    option subnet-mask 255.255.255.0;
    option routers 192.0.2.1;
    option domain-name-servers 192.0.2.1;
    range 192.0.2.200 192.0.2.250;
}

host workstation {
    hardware ethernet 02:00:00:00:00:10;
    fixed-address 192.0.2.20;
    option subnet-mask 255.255.255.0;
    option routers 192.0.2.1;
    option domain-name-servers 192.0.2.1;
    default-lease-time 604800;
    max-lease-time 2592000;
}
"""

INITIAL_PASSWORD = "initial-admin-pass"
ADMIN_PASSWORD = "admin-new-password-123"
TOKEN_RE = re.compile(r'name="csrf_token" value="([^"]+)"')
REVISION_RE = re.compile(r'name="revision" value="([0-9a-f]{64})"')


class FakeIscBackend(IscDhcpBackend):
    """Real parser/validator, but system operations are replaced for tests."""

    def __init__(self, path: Path, *, healthy: bool = True) -> None:
        super().__init__({"config_path": str(path), "local": True})
        self.path = path
        self.healthy_flag = healthy
        self.native_ok = True
        self.applied = 0

    def probe(self) -> BackendProbe:
        return BackendProbe(
            backend_id=self.id,
            backend_name=self.display_name,
            installed=True,
            service_state="active" if self.healthy_flag else "inactive",
            version="4.4.3-P1-test",
            config_path=str(self.path),
            config_readable=True,
            healthy=self.healthy_flag,
            detail="Test ISC backend.",
        )

    def validate_native(self, candidate_text: str) -> ValidationResult:
        if self.native_ok:
            return ValidationResult(ok=True, message="Тестовая проверка пройдена.")
        return ValidationResult(ok=False, message="Тестовая ошибка dhcpd -t.", output="syntax error")

    def apply_config(self, candidate_text: str, expected_revision: str) -> ApplyResult:
        current = self.path.read_bytes()
        if hashlib.sha256(current).hexdigest() != expected_revision:
            return ApplyResult(ok=False, message="Файл изменился.")
        self.path.write_text(candidate_text, encoding="utf-8")
        self.applied += 1
        return ApplyResult(
            ok=True,
            message="Конфигурация применена тестовым backend.",
            revision=hashlib.sha256(self.path.read_bytes()).hexdigest(),
        )


class AppHarness:
    def __init__(self, tmp_path: Path, *, config_text: str = BASE_CONFIG, healthy: bool = True) -> None:
        self.root = tmp_path
        self.config_path = tmp_path / "dhcpd.conf"
        self.config_path.write_text(config_text, encoding="utf-8")
        self.backend = FakeIscBackend(self.config_path, healthy=healthy)
        self.settings = AppSettings(
            data_dir=tmp_path / "data",
            database_path=tmp_path / "data" / "users.db",
            session_secret="test-secret-" * 5,
            cookie_secure=False,
            initial_admin_password=INITIAL_PASSWORD,
        )
        self.app = create_app(self.settings, backend=self.backend)

    @contextmanager
    def session(self, accept_language: str = "ru"):
        with TestClient(self.app, headers={"Accept-Language": accept_language}) as client:
            yield client


def token_from(response) -> str:
    match = TOKEN_RE.search(response.text)
    assert match is not None, f"CSRF token not found in {response.status_code} response"
    return match.group(1)


def get_token(client: TestClient, path: str = "/login") -> str:
    response = client.get(path, follow_redirects=False)
    assert response.status_code == 200, (path, response.status_code, response.headers.get("location"))
    return token_from(response)


def login(client: TestClient, username: str, password: str):
    token = get_token(client, "/login")
    return client.post(
        "/login",
        data={"csrf_token": token, "username": username, "password": password},
        follow_redirects=False,
    )


def login_admin(client: TestClient, *, change: bool = True) -> None:
    response = login(client, "Admin", INITIAL_PASSWORD)
    assert response.status_code == 303 and response.headers["location"] == "/"
    if change:
        token = get_token(client, "/change-password")
        response = client.post(
            "/change-password",
            data={
                "csrf_token": token,
                "old_password": INITIAL_PASSWORD,
                "new_password": ADMIN_PASSWORD,
                "confirm_password": ADMIN_PASSWORD,
            },
            follow_redirects=False,
        )
        assert response.status_code == 303 and response.headers["location"] == "/"


def form_data(client: TestClient, path: str, **values):
    response = client.get(path, follow_redirects=False)
    assert response.status_code == 200, (path, response.status_code)
    match = REVISION_RE.search(response.text)
    data = {"csrf_token": token_from(response)}
    if match:
        data["revision"] = match.group(1)
    data.update(values)
    return data


def option_form_values(options) -> dict[str, str]:
    return {
        "domain_name": options.domain_name,
        "domain_search": ", ".join(options.domain_search),
        "routers": ", ".join(options.routers),
        "dns_servers": ", ".join(options.dns_servers),
        "subnet_mask": options.subnet_mask,
        "broadcast_address": options.broadcast_address,
        "ntp_servers": ", ".join(options.ntp_servers),
        "default_lease_time": "" if options.default_lease_time is None else str(options.default_lease_time),
        "max_lease_time": "" if options.max_lease_time is None else str(options.max_lease_time),
    }


def reservation_form_values(reservation, **overrides) -> dict[str, str]:
    values = {
        "name": reservation.name,
        "mac": reservation.mac,
        "ip": reservation.ip,
        **option_form_values(reservation.options),
    }
    values.update(overrides)
    return values


def create_user(
    admin_client: TestClient,
    username: str,
    password: str,
    *,
    view: bool = False,
    edit: bool = False,
    own: bool = True,
    admin: bool = False,
    must_change: bool = False,
    active: bool = True,
):
    response = admin_client.get("/users/new")
    assert response.status_code == 200
    data = {
        "csrf_token": token_from(response),
        "username": username,
        "password": password,
    }
    if view:
        data["can_view_config"] = "on"
    if edit:
        data["can_edit_config"] = "on"
    if own:
        data["can_change_own_password"] = "on"
    if admin:
        data["is_admin"] = "on"
    if must_change:
        data["must_change_password"] = "on"
    if active:
        data["is_active"] = "on"
    return admin_client.post("/users/new", data=data, follow_redirects=False)


def submit_and_apply(client: TestClient, form_path: str, **values):
    """Submit a config form, return the preview response and apply it."""
    data = form_data(client, form_path, **values)
    response = client.post(form_path, data=data, follow_redirects=False)
    if response.status_code != 303 or not response.headers.get("location", "").startswith("/changes/"):
        return response, None
    preview_response = client.get(response.headers["location"])
    assert preview_response.status_code == 200, preview_response.text[:500]
    preview_token = token_from(preview_response)
    apply_response = client.post(
        f"{response.headers['location']}/apply",
        data={"csrf_token": preview_token},
        follow_redirects=False,
    )
    return response, apply_response
