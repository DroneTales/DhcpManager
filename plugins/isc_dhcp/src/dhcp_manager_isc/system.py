"""System-specific operations for ISC DHCP.

This module is also called inside the privileged helper. It never invokes a
shell: all external commands are passed as argument lists.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

from dhcp_manager.backends.models import ApplyResult, BackendProbe, ValidationResult

from .settings import IscSettings


def _run_command(
    args: list[str], *, timeout: float = 20.0
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _output(proc: subprocess.CompletedProcess[str]) -> str:
    parts = [(proc.stdout or "").strip(), (proc.stderr or "").strip()]
    return "\n".join(part for part in parts if part)


def _first_line(text: str) -> str:
    for line in text.splitlines():
        if line.strip():
            return line.strip()
    return ""


def _systemctl() -> str:
    return shutil.which("systemctl") or "/usr/bin/systemctl"


def service_state(settings: IscSettings) -> tuple[str, str]:
    try:
        proc = _run_command(
            [
                _systemctl(),
                "show",
                settings.service_name,
                "--property=LoadState,ActiveState,SubState",
            ],
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return "unknown", f"Не удалось получить состояние службы: {exc}"
    props: dict[str, str] = {}
    for line in (proc.stdout or "").splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            props[key] = value
    load = props.get("LoadState", "")
    active = props.get("ActiveState", "")
    sub = props.get("SubState", "")
    if proc.returncode != 0:
        return "unknown", (_output(proc) or "systemctl не вернул состояние службы.")[:500]
    if load and load != "loaded":
        return "not-found", f"Служба {settings.service_name} не найдена (LoadState={load})."
    if active == "active":
        return "active", f"Служба {settings.service_name} работает."
    if active == "failed":
        return "failed", f"Служба {settings.service_name} в состоянии failed ({sub})."
    if active in ("inactive", "deactivating", "activating"):
        return "inactive", f"Служба {settings.service_name} не активна ({active}/{sub})."
    return "unknown", f"Неизвестное состояние службы: {active or '—'} ({sub or '—'})."


def _probe(settings: IscSettings) -> BackendProbe:
    binary = Path(settings.dhcpd_binary)
    installed = binary.is_file() and os.access(binary, os.X_OK)
    version = ""
    detail = ""
    if installed:
        try:
            proc = _run_command([str(binary), "--version"], timeout=5)
            version = _first_line(_output(proc))
        except (OSError, subprocess.TimeoutExpired) as exc:
            detail = f"Не удалось получить версию dhcpd: {exc}"
    if not installed:
        detail = f"ISC DHCP не найден: исполняемый файл {binary} недоступен."
    state, state_detail = service_state(settings)
    config_readable = settings.config_path.is_file() and os.access(settings.config_path, os.R_OK)
    healthy = installed and state == "active" and config_readable
    if installed and not detail:
        detail = state_detail
        if not config_readable:
            detail += f" Файл конфигурации {settings.config_path} недоступен для чтения."
    return BackendProbe(
        backend_id="isc_dhcp",
        backend_name="ISC DHCP",
        installed=installed,
        service_state=state,
        version=version,
        config_path=str(settings.config_path),
        config_readable=config_readable,
        healthy=healthy,
        detail=detail,
    )


def probe(settings: IscSettings) -> BackendProbe:
    return _probe(settings)


def validate_text(settings: IscSettings, candidate_text: str) -> ValidationResult:
    binary = Path(settings.dhcpd_binary)
    if not (binary.is_file() and os.access(binary, os.X_OK)):
        return ValidationResult(
            ok=False, message=f"ISC DHCP не найден: {binary} недоступен."
        )
    path = ""
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", suffix=".conf", prefix="dhcpm-", delete=False
        ) as handle:
            path = handle.name
            handle.write(candidate_text)
            handle.flush()
            os.fsync(handle.fileno())
        proc = _run_command([str(binary), "-t", "-cf", path], timeout=20)
        output = _output(proc)
        if proc.returncode == 0:
            return ValidationResult(
                ok=True,
                message="Синтаксическая проверка dhcpd пройдена.",
                output=output,
            )
        return ValidationResult(
            ok=False,
            message="dhcpd отклонил конфигурацию. Исправьте ошибки и повторите проверку.",
            output=output,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return ValidationResult(ok=False, message=f"Не удалось запустить dhcpd -t: {exc}")
    finally:
        if path:
            try:
                os.unlink(path)
            except OSError:
                pass


def _revision(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _udp67_listening() -> bool | None:
    """Check whether a DHCPv4 listener is present in /proc/net.

    Returns None when /proc/net is unavailable, so this check can be skipped
    on non-Linux development machines.
    """
    found_table = False
    for name in ("/proc/net/udp", "/proc/net/udp6"):
        try:
            lines = Path(name).read_text(encoding="ascii").splitlines()
        except OSError:
            continue
        found_table = True
        for line in lines[1:]:
            parts = line.split()
            if len(parts) < 2 or ":" not in parts[1]:
                continue
            if parts[1].rsplit(":", 1)[1].upper() == "0043":
                return True
    if not found_table:
        return None
    return False


def _wait_healthy(settings: IscSettings, timeout: float = 8.0) -> tuple[bool, str]:
    deadline = time.monotonic() + timeout
    last_state = ""
    while True:
        state, detail = service_state(settings)
        last_state = detail
        listening = _udp67_listening()
        if state == "active" and listening is not False:
            return True, detail
        if time.monotonic() >= deadline:
            suffix = " UDP/67 не прослушивается." if listening is False else ""
            return False, f"Служба не поднялась после перезапуска. {last_state}{suffix}"
        time.sleep(0.25)


def _atomic_write(path: Path, data: bytes, *, like: os.stat_result | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if like is not None:
            os.chmod(temp_name, like.st_mode & 0o7777)
            if os.geteuid() == 0:
                os.chown(temp_name, like.st_uid, like.st_gid)
        os.replace(temp_name, path)
        try:
            dir_fd = os.open(str(path.parent), os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            pass
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def _restart(settings: IscSettings) -> tuple[bool, str]:
    try:
        proc = _run_command([_systemctl(), "restart", settings.service_name], timeout=45)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"Не удалось перезапустить службу: {exc}"
    output = _output(proc)
    if proc.returncode != 0:
        return False, f"systemctl restart завершился с кодом {proc.returncode}. {output}".strip()
    return True, output


def _backup(settings: IscSettings, data: bytes) -> Path:
    settings.backups_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    backup = settings.backups_dir / f"dhcpd.conf.{stamp}.bak"
    fd = os.open(str(backup), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    return backup


def _prune_backups(settings: IscSettings, keep: int = 30) -> None:
    try:
        backups = sorted(settings.backups_dir.glob("dhcpd.conf.*.bak"), reverse=True)
        for old in backups[keep:]:
            old.unlink(missing_ok=True)
    except OSError:
        pass


def _apply_locked(
    settings: IscSettings, candidate_text: str, expected_revision: str
) -> ApplyResult:
    path = settings.config_path
    try:
        old_data = path.read_bytes()
    except OSError as exc:
        return ApplyResult(ok=False, message=f"Не удалось прочитать текущий конфиг: {exc}")
    current_revision = _revision(old_data)
    if current_revision != expected_revision:
        return ApplyResult(
            ok=False,
            message=(
                "Файл конфигурации изменился после открытия формы. "
                "Обновите страницу и повторите изменение."
            ),
        )
    validation = validate_text(settings, candidate_text)
    if not validation.ok:
        return ApplyResult(
            ok=False,
            message=validation.message,
            output=validation.output,
        )

    backup_path: Path | None = None
    new_data = candidate_text.encode("utf-8")
    try:
        backup_path = _backup(settings, old_data)
        _prune_backups(settings)
        old_stat = path.stat()
        _atomic_write(path, new_data, like=old_stat)
    except OSError as exc:
        # Restore only if the replacement actually happened.
        if backup_path is not None and path.read_bytes() != old_data:
            try:
                _atomic_write(path, old_data)
            except OSError:
                pass
        return ApplyResult(ok=False, message=f"Не удалось записать конфигурацию: {exc}")

    restarted, restart_output = _restart(settings)
    if restarted:
        healthy, detail = _wait_healthy(settings)
    else:
        healthy, detail = False, restart_output
    if healthy:
        return ApplyResult(
            ok=True,
            message="Конфигурация применена, служба ISC DHCP работает.",
            revision=_revision(new_data),
            output=detail,
        )

    # Automatic rollback.
    rolled_back = False
    rollback_detail = ""
    try:
        old_stat = path.stat()
        _atomic_write(path, old_data, like=old_stat)
        rb_restarted, rb_output = _restart(settings)
        if rb_restarted:
            rolled_back, rollback_detail = _wait_healthy(settings)
        else:
            rollback_detail = rb_output
    except OSError as exc:
        rollback_detail = str(exc)
    if rolled_back:
        message = (
            "Новая конфигурация не запустилась; восстановлена предыдущая, "
            "служба снова работает."
        )
    else:
        message = (
            "Новая конфигурация не запустилась, и автоматический откат не поднял службу. "
            "Требуется вмешательство администратора."
        )
    return ApplyResult(
        ok=False,
        message=message,
        revision=current_revision,
        rolled_back=rolled_back,
        output=f"{detail}\n{rollback_detail}".strip(),
    )


def apply_text(
    settings: IscSettings, candidate_text: str, expected_revision: str
) -> ApplyResult:
    try:
        import fcntl
    except ImportError:  # pragma: no cover - non-POSIX development only
        return _apply_locked(settings, candidate_text, expected_revision)
    lock_path = settings.config_path.parent / f".{settings.config_path.name}.dhcpm.lock"
    try:
        with open(lock_path, "a+", encoding="utf-8") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            try:
                return _apply_locked(settings, candidate_text, expected_revision)
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
    except OSError as exc:
        return ApplyResult(ok=False, message=f"Не удалось установить блокировку конфигурации: {exc}")
