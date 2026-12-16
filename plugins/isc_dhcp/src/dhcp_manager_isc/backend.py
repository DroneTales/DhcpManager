"""ISC DHCP backend adapter."""

from __future__ import annotations

import hashlib
import json
import subprocess
from collections.abc import Mapping

from dhcp_manager.backends.base import BackendError, DhcpBackend
from dhcp_manager.backends.models import (
    ApplyResult,
    BackendCapabilities,
    BackendProbe,
    ConfigSnapshot,
    DhcpConfig,
    ValidationIssue,
    ValidationResult,
)

from . import system
from .parser import ConfigParseError, parse_config
from .settings import IscSettings, options_from_env
from .validation import validate_config


class IscDhcpBackend(DhcpBackend):
    id = "isc_dhcp"
    display_name = "ISC DHCP"
    capabilities = BackendCapabilities(
        shared_networks=False,
        global_settings=True,
        subnets=True,
        pools=True,
        reservations=True,
        raw_config=True,
        leases=False,
    )

    def __init__(
        self,
        options: Mapping[str, object] | None = None,
        *,
        local: bool | None = None,
    ) -> None:
        merged: dict[str, object] = options_from_env()
        if options:
            merged.update(dict(options))
        if local is not None:
            merged["local"] = local
        super().__init__(merged)
        self.settings = IscSettings.from_options(merged)

    # ---- pure config codec ------------------------------------------------
    def load_config(self) -> ConfigSnapshot:
        path = self.settings.config_path
        try:
            data = path.read_bytes()
        except OSError as exc:
            raise BackendError(f"Не удалось прочитать {path}: {exc}") from exc
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise BackendError(f"Файл {path} не является текстом UTF-8.") from exc
        try:
            config = parse_config(text)
        except ConfigParseError as exc:
            raise BackendError(f"Не удалось разобрать {path}: {exc}") from exc
        return ConfigSnapshot(
            config=config,
            revision=hashlib.sha256(data).hexdigest(),
            source_text=text,
        )

    def validate_config(
        self, config: DhcpConfig, language: str = "ru"
    ) -> list[ValidationIssue]:
        return validate_config(config, language=language)

    def render_config(self, config: DhcpConfig) -> str:
        from .parser import render_config

        return render_config(config)

    # ---- privileged operations -------------------------------------------
    def _helper(self, payload: dict[str, object]) -> dict[str, object]:
        if self.settings.local:
            raise BackendError("Локальный режим не использует helper.")
        if not self.settings.helper_command:
            raise BackendError("Не задана команда привилегированного helper-процесса.")
        try:
            proc = subprocess.run(
                list(self.settings.helper_command),
                input=json.dumps(payload, ensure_ascii=False),
                capture_output=True,
                text=True,
                timeout=90,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise BackendError(f"Не удалось запустить helper ISC DHCP: {exc}") from exc
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()
            raise BackendError(
                f"Helper ISC DHCP завершился с кодом {proc.returncode}: {detail or 'нет вывода'}"
            )
        try:
            result = json.loads(proc.stdout)
        except (TypeError, ValueError) as exc:
            raise BackendError("Helper ISC DHCP вернул некорректный JSON.") from exc
        if not isinstance(result, dict):
            raise BackendError("Helper ISC DHCP вернул неожиданный ответ.")
        return result

    def probe(self) -> BackendProbe:
        # Reading binary/service state does not require root. Running this in
        # the web process avoids spawning the privileged helper on every page.
        return system.probe(self.settings)

    def validate_native(self, candidate_text: str) -> ValidationResult:
        if self.settings.local:
            return system.validate_text(self.settings, candidate_text)
        result = self._helper({"op": "validate", "config": candidate_text})
        return ValidationResult.model_validate(result)

    def apply_config(self, candidate_text: str, expected_revision: str) -> ApplyResult:
        if self.settings.local:
            return system.apply_text(self.settings, candidate_text, expected_revision)
        result = self._helper(
            {
                "op": "apply",
                "config": candidate_text,
                "expected_revision": expected_revision,
            }
        )
        return ApplyResult.model_validate(result)
