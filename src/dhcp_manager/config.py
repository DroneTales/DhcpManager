"""Application settings.

All values can be overridden by DHCPM_* environment variables. The only
persistent state created here is a generated session secret in the data dir.
"""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path


def _read_version() -> str:
    try:
        return version("dhcp-manager")
    except PackageNotFoundError:
        pass
    for parent in Path(__file__).resolve().parents:
        version_file = parent / "VERSION"
        if version_file.is_file():
            try:
                value = version_file.read_text(encoding="utf-8").strip()
            except OSError:
                continue
            if value:
                return value
    return "0.1.0"


def _bool_env(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _read_or_create_secret(data_dir: Path) -> str:
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / "session_secret"
    try:
        value = path.read_text(encoding="utf-8").strip()
        if value:
            return value
    except OSError:
        pass
    value = secrets.token_urlsafe(48)
    path.write_text(value + "\n", encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return value


@dataclass
class AppSettings:
    data_dir: Path
    database_path: Path
    session_secret: str
    backend_id: str = "isc_dhcp"
    cookie_secure: bool = True
    session_timeout_seconds: int = 2 * 60 * 60
    session_cookie: str = "dhcpm_session"
    app_name: str = "DHCP Manager"
    app_version: str = field(default_factory=_read_version)
    initial_admin_password: str | None = None
    host: str = "127.0.0.1"
    port: int = 8440

    @property
    def initial_password_file(self) -> Path:
        return self.data_dir / "initial_admin_password.txt"

    @property
    def pending_dir(self) -> Path:
        return self.data_dir / "pending"

    @classmethod
    def from_env(cls, *, base_dir: Path | None = None) -> AppSettings:
        root = base_dir or Path(__file__).resolve().parents[2]
        data_dir = Path(os.environ.get("DHCPM_DATA_DIR") or (root / "data")).expanduser()
        data_dir.mkdir(parents=True, exist_ok=True)
        secret = os.environ.get("DHCPM_SESSION_SECRET") or _read_or_create_secret(data_dir)
        database_path = Path(
            os.environ.get("DHCPM_DATABASE_PATH") or (data_dir / "dhcp-manager.db")
        ).expanduser()
        password = os.environ.get("DHCPM_INITIAL_ADMIN_PASSWORD") or None
        timeout_raw = os.environ.get("DHCPM_SESSION_TIMEOUT", str(2 * 60 * 60))
        try:
            timeout = max(60, int(timeout_raw))
        except ValueError:
            timeout = 2 * 60 * 60
        try:
            port = int(os.environ.get("DHCPM_PORT", "8440"))
        except ValueError:
            port = 8440
        return cls(
            data_dir=data_dir,
            database_path=database_path,
            session_secret=secret,
            backend_id=os.environ.get("DHCPM_BACKEND", "isc_dhcp"),
            cookie_secure=_bool_env("DHCPM_COOKIE_SECURE", True),
            session_timeout_seconds=timeout,
            initial_admin_password=password,
            host=os.environ.get("DHCPM_HOST", "127.0.0.1"),
            port=port,
        )
