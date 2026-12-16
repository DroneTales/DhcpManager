"""Small one-shot messages stored in the signed session cookie."""

from __future__ import annotations

from fastapi import Request


def add_flash(request: Request, message: str, level: str = "success") -> None:
    flashes = list(request.session.get("flashes") or [])
    flashes.append({"message": message, "level": level})
    request.session["flashes"] = flashes


def pop_flashes(request: Request) -> list[dict[str, str]]:
    flashes = list(request.session.pop("flashes", []) or [])
    return [item for item in flashes if isinstance(item, dict)]

