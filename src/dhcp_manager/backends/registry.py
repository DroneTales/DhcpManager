"""Discovery of backend plugins through Python entry points."""

from __future__ import annotations

import importlib.metadata as metadata
from collections.abc import Mapping

from .base import BackendError, DhcpBackend

ENTRY_POINT_GROUP = "dhcp_manager.backends"


def backend_entry_points() -> dict[str, metadata.EntryPoint]:
    try:
        eps = metadata.entry_points(group=ENTRY_POINT_GROUP)
    except TypeError:  # pragma: no cover - compatibility with older Python
        eps = metadata.entry_points().get(ENTRY_POINT_GROUP, [])
    return {ep.name: ep for ep in eps}


def create_backend(backend_id: str, options: Mapping[str, object] | None = None) -> DhcpBackend:
    eps = backend_entry_points()
    ep = eps.get(backend_id)
    if ep is None:
        available = ", ".join(sorted(eps)) or "none"
        raise BackendError(
            f"Backend module '{backend_id}' is not installed. "
            f"Available modules: {available}."
        )
    cls = ep.load()
    backend = cls(options) if options else cls()
    if not isinstance(backend, DhcpBackend):
        raise BackendError(
            f"Backend module '{backend_id}' does not implement the DhcpBackend contract."
        )
    return backend
