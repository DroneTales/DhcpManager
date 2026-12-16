from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest
from dhcp_manager_isc import system
from dhcp_manager_isc.backend import IscDhcpBackend
from dhcp_manager_isc.settings import IscSettings

from dhcp_manager.backends import BackendError, BackendProbe, ValidationResult, create_backend
from tests.helpers import BASE_CONFIG


def _settings(tmp_path, **overrides) -> IscSettings:
    config = tmp_path / "dhcpd.conf"
    if not config.exists():
        config.write_text(BASE_CONFIG)
    values = {
        "config_path": config,
        "dhcpd_binary": "/usr/sbin/dhcpd",
        "service_name": "isc-dhcp-server",
        "backups_dir": tmp_path / "backups",
    }
    values.update(overrides)
    return IscSettings(**values)


def test_backend_entry_point_and_load_render_roundtrip(tmp_path):
    config_path = tmp_path / "dhcpd.conf"
    config_path.write_text(BASE_CONFIG)
    backend = create_backend("isc_dhcp", {"config_path": str(config_path), "local": True})
    assert isinstance(backend, IscDhcpBackend)
    snapshot = backend.load_config()
    assert len(snapshot.config.reservations) == 1
    assert backend.validate_config(snapshot.config) == []
    rendered = backend.render_config(snapshot.config)
    assert "host workstation" in rendered
    assert backend.id == "isc_dhcp"
    assert backend.capabilities.pools


def test_backend_reports_missing_config_as_backend_error(tmp_path):
    backend = IscDhcpBackend({"config_path": str(tmp_path / "missing.conf"), "local": True})
    with pytest.raises(BackendError) as excinfo:
        backend.load_config()
    assert "Не удалось прочитать" in str(excinfo.value)


def test_validate_text_uses_dhcpd_test_mode_and_cleans_tempfile(tmp_path):
    script = tmp_path / "fake-dhcpd"
    script.write_text(
        '#!/bin/sh\n'
        'if grep -q BROKEN "$3"; then echo "syntax error in test" >&2; exit 1; fi\n'
        'echo "dhcpd test passed"\n'
        'exit 0\n'
    )
    script.chmod(0o755)
    settings = _settings(tmp_path, dhcpd_binary=str(script))
    ok = system.validate_text(settings, "valid config\n")
    assert ok.ok
    assert "dhcpd test passed" in ok.output
    bad = system.validate_text(settings, "# BROKEN\n")
    assert not bad.ok
    assert "syntax error in test" in bad.output


def test_probe_marks_missing_dhcpd_unhealthy(tmp_path, monkeypatch):
    monkeypatch.setattr(system, "service_state", lambda _settings: ("inactive", "stopped"))
    settings = _settings(tmp_path, dhcpd_binary=str(tmp_path / "no-dhcpd"))
    result = system.probe(settings)
    assert isinstance(result, BackendProbe)
    assert result.installed is False
    assert result.healthy is False
    assert "не найден" in result.detail


def test_service_state_parses_systemctl_properties(tmp_path, monkeypatch):
    from subprocess import CompletedProcess

    def run(args, timeout=5):
        return CompletedProcess(
            args,
            0,
            stdout="LoadState=loaded\nActiveState=active\nSubState=running\n",
            stderr="",
        )

    monkeypatch.setattr(system, "_run_command", run)
    state, detail = system.service_state(_settings(tmp_path))
    assert state == "active"
    assert "работает" in detail


def test_apply_success_backs_up_and_replaces_config(tmp_path, monkeypatch):
    settings = _settings(tmp_path)
    settings.config_path.chmod(0o640)
    old = settings.config_path.read_text()
    new = old.replace("host workstation", "host workstation_new")
    monkeypatch.setattr(system, "validate_text", lambda _s, _t: ValidationResult(ok=True))
    monkeypatch.setattr(system, "_restart", lambda _s: (True, "restarted"))
    monkeypatch.setattr(system, "_wait_healthy", lambda _s: (True, "active"))
    result = system.apply_text(settings, new, system._revision(old.encode()))
    assert result.ok
    assert result.rolled_back is False
    assert settings.config_path.read_text() == new
    assert settings.config_path.stat().st_mode & 0o777 == 0o640
    backups = list(settings.backups_dir.glob("dhcpd.conf.*.bak"))
    assert len(backups) == 1
    assert backups[0].read_text() == old
    assert backups[0].stat().st_mode & 0o777 == 0o600
    second = system.apply_text(settings, old, system._revision(new.encode()))
    assert second.ok


def test_apply_rolls_back_when_service_does_not_become_healthy(tmp_path, monkeypatch):
    settings = _settings(tmp_path)
    old = settings.config_path.read_text()
    new = old.replace("host workstation", "host broken")
    outcomes = iter([(False, "service failed"), (True, "active again")])
    monkeypatch.setattr(system, "validate_text", lambda _s, _t: ValidationResult(ok=True))
    monkeypatch.setattr(system, "_restart", lambda _s: (True, "restarted"))
    monkeypatch.setattr(system, "_wait_healthy", lambda _s: next(outcomes))
    result = system.apply_text(settings, new, system._revision(old.encode()))
    assert not result.ok
    assert result.rolled_back is True
    assert settings.config_path.read_text() == old
    assert "восстановлена предыдущая" in result.message


def test_apply_rejects_stale_revision_and_failed_native_validation(tmp_path, monkeypatch):
    settings = _settings(tmp_path)
    old = settings.config_path.read_text()
    result = system.apply_text(settings, "new", "0" * 64)
    assert not result.ok
    assert "изменился" in result.message
    assert settings.config_path.read_text() == old
    monkeypatch.setattr(
        system, "validate_text", lambda _s, _t: ValidationResult(ok=False, message="bad config")
    )
    result = system.apply_text(settings, "new", system._revision(old.encode()))
    assert not result.ok
    assert result.message == "bad config"
    assert settings.config_path.read_text() == old
    assert not settings.backups_dir.exists()


def test_helper_cli_reads_json_and_reports_missing_dhcpd(tmp_path):
    env = {
        **os.environ,
        "DHCPM_ISC_BINARY": str(tmp_path / "missing-dhcpd"),
        "DHCPM_ISC_CONFIG_PATH": str(tmp_path / "missing-dhcpd.conf"),
        "DHCPM_ISC_HELPER": "",
    }
    proc = subprocess.run(
        [sys.executable, "-m", "dhcp_manager_isc.ctl"],
        input=json.dumps({"op": "probe"}),
        text=True,
        capture_output=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout)
    assert result["installed"] is False
    assert result["healthy"] is False

    bad = subprocess.run(
        [sys.executable, "-m", "dhcp_manager_isc.ctl"],
        input="not json",
        text=True,
        capture_output=True,
        env=env,
        check=False,
    )
    assert bad.returncode == 1
    assert "error" in json.loads(bad.stdout)
