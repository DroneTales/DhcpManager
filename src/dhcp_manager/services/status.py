"""TTL cache around the backend status probe."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

from dhcp_manager.backends import BackendError, BackendProbe, DhcpBackend


@dataclass
class StatusSnapshot:
    probe: BackendProbe | None
    error: str | None
    checked_at: float

    @property
    def healthy(self) -> bool:
        return self.probe is not None and self.probe.healthy and self.error is None


class StatusCache:
    def __init__(self, backend: DhcpBackend, ttl: float = 2.0) -> None:
        self.backend = backend
        self.ttl = ttl
        self._snapshot: StatusSnapshot | None = None
        self._lock = threading.Lock()

    def get(self, *, force: bool = False) -> StatusSnapshot:
        now = time.monotonic()
        with self._lock:
            if (
                not force
                and self._snapshot is not None
                and now - self._snapshot.checked_at < self.ttl
            ):
                return self._snapshot
            try:
                probe = self.backend.probe()
                snapshot = StatusSnapshot(probe=probe, error=None, checked_at=now)
            except BackendError as exc:
                snapshot = StatusSnapshot(probe=None, error=str(exc), checked_at=now)
            except Exception as exc:  # never take the UI down because of a probe
                snapshot = StatusSnapshot(
                    probe=None, error=f"Ошибка проверки состояния: {exc}", checked_at=now
                )
            self._snapshot = snapshot
            return snapshot

    def invalidate(self) -> None:
        with self._lock:
            self._snapshot = None

