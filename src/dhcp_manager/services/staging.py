"""Stage a validated candidate config into a short-lived preview."""

from __future__ import annotations

from dataclasses import dataclass, field

from fastapi import Request

from dhcp_manager.backends import (
    BackendError,
    ConfigSnapshot,
    DhcpConfig,
    ValidationIssue,
    ValidationResult,
)
from dhcp_manager.i18n import language_for_request, translate_text

from .status import StatusSnapshot


@dataclass
class StageResult:
    token: str | None = None
    unchanged: bool = False
    issues: list[ValidationIssue] = field(default_factory=list)
    native: ValidationResult | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.token is not None or self.unchanged


def writes_allowed(request: Request) -> tuple[bool, str]:
    snapshot: StatusSnapshot = request.app.state.status_cache.get(force=True)
    if snapshot.healthy:
        return True, ""
    if snapshot.error:
        return False, snapshot.error
    if snapshot.probe is not None:
        return False, snapshot.probe.detail or translate_text(
            language_for_request(request), "ISC DHCP недоступен."
        )
    return False, translate_text(language_for_request(request), "Состояние ISC DHCP неизвестно.")


def stage_change(
    request: Request,
    *,
    user_id: int,
    snapshot: ConfigSnapshot,
    config: DhcpConfig,
    description: str,
    redirect_to: str,
) -> StageResult:
    backend = request.app.state.backend
    language = language_for_request(request)
    issues = backend.validate_config(config, language=language)
    errors = [issue for issue in issues if issue.severity == "error"]
    if errors:
        return StageResult(issues=issues)
    try:
        candidate = backend.render_config(config)
    except Exception as exc:
        return StageResult(
            error=translate_text(
                language,
                "Не удалось сформировать конфигурацию: {error}",
                error=exc,
            )
        )
    if candidate == snapshot.source_text:
        return StageResult(unchanged=True)
    try:
        native = backend.validate_native(candidate)
    except BackendError as exc:
        return StageResult(error=str(exc))
    if not native.ok:
        return StageResult(native=native, error=native.message)
    pending = request.app.state.pending_store.create(
        user_id=user_id,
        base_revision=snapshot.revision,
        old_text=snapshot.source_text,
        candidate_text=candidate,
        description=description,
        redirect_to=redirect_to,
    )
    return StageResult(token=pending.token)
