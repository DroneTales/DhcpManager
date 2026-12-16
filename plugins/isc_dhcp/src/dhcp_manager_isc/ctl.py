"""Privileged helper entry point for the ISC DHCP adapter.

Run as root through a narrow sudo rule. It accepts one JSON request on stdin
and prints one JSON response. It never accepts shell command text.
"""

from __future__ import annotations

import json
import sys

from dhcp_manager.backends.base import BackendError

from .backend import IscDhcpBackend
from .settings import options_from_env


def _read_request() -> dict[str, object]:
    try:
        payload = json.load(sys.stdin)
    except (OSError, ValueError) as exc:
        raise BackendError(f"Некорректный JSON-запрос: {exc}") from exc
    if not isinstance(payload, dict):
        raise BackendError("Запрос должен быть JSON-объектом.")
    return payload


def main() -> int:
    try:
        request = _read_request()
        options = options_from_env()
        options["local"] = True
        backend = IscDhcpBackend(options)
        op = request.get("op")
        if op == "probe":
            answer = backend.probe().model_dump(mode="json")
        elif op == "validate":
            config = request.get("config")
            if not isinstance(config, str):
                raise BackendError("Не передана конфигурация для проверки.")
            answer = backend.validate_native(config).model_dump(mode="json")
        elif op == "apply":
            config = request.get("config")
            expected = request.get("expected_revision")
            if not isinstance(config, str) or not isinstance(expected, str):
                raise BackendError("Для применения нужны config и expected_revision.")
            answer = backend.apply_config(config, expected).model_dump(mode="json")
        else:
            raise BackendError(f"Неизвестная операция: {op!r}")
    except BackendError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 1
    except Exception as exc:  # keep the helper's stdout machine-readable
        print(json.dumps({"error": f"Внутренняя ошибка helper: {exc}"}, ensure_ascii=False))
        return 1
    print(json.dumps(answer, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

