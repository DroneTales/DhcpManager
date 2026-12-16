"""Contract implemented by DHCP backend plugins."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping

from .models import (
    ApplyResult,
    BackendCapabilities,
    BackendProbe,
    ConfigSnapshot,
    DhcpConfig,
    ValidationIssue,
    ValidationResult,
)


class BackendError(RuntimeError):
    """A backend operation failed in a way that is not a config validation error."""


class DhcpBackend(ABC):
    """A DHCP server driver.

    The core never imports a concrete backend. New servers are added by
    implementing this contract in a separate distribution and registering it
    in the ``dhcp_manager.backends`` entry point group.
    """

    id: str
    display_name: str
    capabilities: BackendCapabilities

    def __init__(self, options: Mapping[str, object] | None = None) -> None:
        self.options = dict(options or {})

    @abstractmethod
    def probe(self) -> BackendProbe:
        """Return availability/service status of the managed server."""

    @abstractmethod
    def load_config(self) -> ConfigSnapshot:
        """Read the native config from disk and parse it into the common model."""

    @abstractmethod
    def validate_config(
        self, config: DhcpConfig, language: str = "ru"
    ) -> list[ValidationIssue]:
        """Validate the common model before rendering it."""

    @abstractmethod
    def render_config(self, config: DhcpConfig) -> str:
        """Render the common model into native config text."""

    @abstractmethod
    def validate_native(self, candidate_text: str) -> ValidationResult:
        """Run the native syntax/config validator for a candidate."""

    @abstractmethod
    def apply_config(self, candidate_text: str, expected_revision: str) -> ApplyResult:
        """Validate, back up, replace the config and reload the service."""

    def read_raw_config(self) -> str:
        return self.load_config().source_text
