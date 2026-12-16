"""Short-lived, server-side pending configuration changes.

This is deliberately not a second source of truth for DHCP: files live for a
few minutes, contain one already rendered candidate, and are deleted after
apply or cancellation. Applied configuration always comes from the native
server config.
"""

from __future__ import annotations

import difflib
import json
import os
import re
import secrets
import time
from pathlib import Path

from pydantic import BaseModel, Field

TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{20,100}$")


class DiffLine(BaseModel):
    kind: str
    text: str


class PendingChange(BaseModel):
    token: str
    user_id: int
    base_revision: str
    candidate_text: str
    description: str
    redirect_to: str
    created_at: float
    diff: list[DiffLine] = Field(default_factory=list)


def build_diff(old_text: str, new_text: str) -> list[DiffLine]:
    lines: list[DiffLine] = []
    for raw in difflib.unified_diff(
        old_text.splitlines(),
        new_text.splitlines(),
        fromfile="текущий конфиг",
        tofile="новый конфиг",
        lineterm="",
        n=2,
    ):
        if raw.startswith("+++") or raw.startswith("---"):
            continue
        if raw.startswith("@@"):
            kind = "hunk"
        elif raw.startswith("+"):
            kind = "add"
        elif raw.startswith("-"):
            kind = "del"
        else:
            kind = "context"
        lines.append(DiffLine(kind=kind, text=raw))
    return lines


class PendingStore:
    def __init__(self, directory: Path, ttl_seconds: int = 30 * 60) -> None:
        self.directory = directory
        self.ttl_seconds = ttl_seconds
        self.directory.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.directory, 0o700)
        except OSError:
            pass

    def _path(self, token: str) -> Path | None:
        if not TOKEN_RE.fullmatch(token or ""):
            return None
        return self.directory / f"{token}.json"

    def create(
        self,
        *,
        user_id: int,
        base_revision: str,
        old_text: str,
        candidate_text: str,
        description: str,
        redirect_to: str,
    ) -> PendingChange:
        self.cleanup()
        token = secrets.token_urlsafe(24)
        pending = PendingChange(
            token=token,
            user_id=user_id,
            base_revision=base_revision,
            candidate_text=candidate_text,
            description=description,
            redirect_to=redirect_to,
            created_at=time.time(),
            diff=build_diff(old_text, candidate_text),
        )
        path = self._path(token)
        assert path is not None
        temp = path.with_suffix(".tmp")
        temp.write_text(pending.model_dump_json(), encoding="utf-8")
        try:
            os.chmod(temp, 0o600)
        except OSError:
            pass
        os.replace(temp, path)
        return pending

    def get(self, token: str) -> PendingChange | None:
        path = self._path(token)
        if path is None or not path.is_file():
            return None
        try:
            pending = PendingChange.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.delete(token)
            return None
        if time.time() - pending.created_at > self.ttl_seconds:
            self.delete(token)
            return None
        return pending

    def delete(self, token: str) -> None:
        path = self._path(token)
        if path is not None:
            path.unlink(missing_ok=True)

    def cleanup(self) -> None:
        now = time.time()
        for path in self.directory.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                created = float(data.get("created_at", 0))
            except (OSError, ValueError, TypeError):
                created = 0
            if now - created > self.ttl_seconds:
                path.unlink(missing_ok=True)

