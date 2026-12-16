"""Small translation layer with Russian source strings as message keys.

The original interface is Russian. English translations live in
``locales/en.json``; untranslated strings fall back to the Russian source.
"""

from __future__ import annotations

import json
import re
from importlib.resources import files
from typing import Any

SUPPORTED_LANGUAGES = ("ru", "en")
LANGUAGE_PREFERENCES = ("auto", "ru", "en")
THEME_PREFERENCES = ("system", "light", "dark")
DEFAULT_LANGUAGE = "en"


def _load_catalog() -> dict[str, str]:
    try:
        raw = files("dhcp_manager.locales").joinpath("en.json").read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, ValueError):
        return {}
    return {str(key): str(value) for key, value in data.items()}


_EN_CATALOG = _load_catalog()

# Diagnostic messages produced by the ISC backend contain runtime values
# (service names, paths, exception text) that cannot be static catalog keys.
# These anchored substitutions are applied after an exact catalog lookup.
_RUNTIME_EN_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"Служба (.+?) работает\."), r"The \1 service is running."),
    (re.compile(r"Служба (.+?) не найдена \(LoadState=([^)]*)\)\."),
     r"The \1 service was not found (LoadState=\2)."),
    (re.compile(r"Служба (.+?) в состоянии failed \(([^)]*)\)\."),
     r"The \1 service is in the failed state (\2)."),
    (re.compile(r"Служба (.+?) не активна \(([^)]*)\)\."),
     r"The \1 service is not active (\2)."),
    (re.compile(r"Неизвестное состояние службы: (.*?) \((.*?)\)\."),
     r"Unknown service state: \1 (\2)."),
    (re.compile(r"Не удалось получить состояние службы: (.+)"),
     r"Could not get service status: \1"),
    (re.compile(r"systemctl не вернул состояние службы\."),
     r"systemctl did not return the service status."),
    (re.compile(r"ISC DHCP не найден: исполняемый файл (.+?) недоступен\."),
     r"ISC DHCP not found: executable \1 is unavailable."),
    (re.compile(r"ISC DHCP не найден: (.+?) недоступен\."),
     r"ISC DHCP not found: \1 is unavailable."),
    (re.compile(r"Не удалось получить версию dhcpd: (.+)"),
     r"Could not get the dhcpd version: \1"),
    (re.compile(r"Файл конфигурации (.+?) недоступен для чтения\."),
     r"The configuration file \1 is not readable."),
    (re.compile(r"Не удалось запустить dhcpd -t: (.+)"),
     r"Could not run dhcpd -t: \1"),
    (re.compile(r"Не удалось прочитать текущий конфиг: (.+)"),
     r"Could not read the current config: \1"),
    (re.compile(r"Файл конфигурации изменился после открытия формы\. "
                r"Обновите страницу и повторите изменение\."),
     r"The configuration file changed after the form was opened. "
     r"Refresh the page and try the change again."),
    (re.compile(r"Не удалось записать конфигурацию: (.+)"),
     r"Could not write the configuration: \1"),
    (re.compile(r"Конфигурация применена, служба ISC DHCP работает\."),
     r"Configuration applied; the ISC DHCP service is running."),
    (re.compile(r"Новая конфигурация не запустилась; восстановлена предыдущая, "
                r"служба снова работает\."),
     r"The new configuration failed to start; the previous configuration "
     r"was restored and the service is running again."),
    (re.compile(r"Новая конфигурация не запустилась, и автоматический откат "
                r"не поднял службу\. Требуется вмешательство администратора\."),
     r"The new configuration failed to start and the automatic rollback "
     r"did not bring the service back. Administrator intervention is required."),
    (re.compile(r"Не удалось перезапустить службу: (.+)"),
     r"Could not restart the service: \1"),
    (re.compile(r"systemctl restart завершился с кодом (\d+)\.\s*(.*)"),
     r"systemctl restart exited with code \1. \2"),
    (re.compile(r"Не удалось установить блокировку конфигурации: (.+)"),
     r"Could not lock the configuration: \1"),
    (re.compile(r"Служба не поднялась после перезапуска\. (.+)"),
     r"The service did not start after the restart. \1"),
    (re.compile(r"UDP/67 не прослушивается\."), r"UDP/67 is not listening."),
    (re.compile(r"Не удалось прочитать (.+?): (.+)"),
     r"Could not read \1: \2"),
    (re.compile(r"Файл (.+?) не является текстом UTF-8\."),
     r"File \1 is not UTF-8 text."),
    (re.compile(r"Не удалось разобрать (.+?): (.+)"),
     r"Could not parse \1: \2"),
    (re.compile(r"Не удалось запустить helper ISC DHCP: (.+)"),
     r"Could not start the ISC DHCP helper: \1"),
    (re.compile(r"Helper ISC DHCP завершился с кодом (\d+): (.+)"),
     r"ISC DHCP helper exited with code \1: \2"),
    (re.compile(r"Helper ISC DHCP вернул некорректный JSON\."),
     r"The ISC DHCP helper returned invalid JSON."),
    (re.compile(r"Helper ISC DHCP вернул неожиданный ответ\."),
     r"The ISC DHCP helper returned an unexpected response."),
    (re.compile(r"Локальный режим не использует helper\."),
     r"Local mode does not use the helper."),
    (re.compile(r"Не задана команда привилегированного helper-процесса\."),
     r"The privileged helper command is not configured."),
    (re.compile(r"Ошибка проверки состояния: (.+)"),
     r"Status check error: \1"),
    (re.compile(r"Не удалось запустить helper: (.+)"),
     r"Could not start the helper: \1"),
]


def detect_language(accept_language: str | None) -> str:
    """Pick the best supported language from an Accept-Language header."""
    if not accept_language:
        return DEFAULT_LANGUAGE
    candidates: list[tuple[float, int, str]] = []
    for index, chunk in enumerate(accept_language.split(",")):
        pieces = chunk.strip().split(";")
        code = pieces[0].strip().lower().replace("_", "-")
        if not code or code == "*":
            continue
        quality = 1.0
        for piece in pieces[1:]:
            piece = piece.strip()
            if piece.startswith("q="):
                try:
                    quality = float(piece[2:])
                except ValueError:
                    quality = 0.0
        if quality <= 0:
            continue
        short = code.split("-", 1)[0]
        if short in SUPPORTED_LANGUAGES:
            candidates.append((-quality, index, short))
    if candidates:
        candidates.sort()
        return candidates[0][2]
    return DEFAULT_LANGUAGE


def resolve_language(preference: str | None, accept_language: str | None) -> str:
    if preference in SUPPORTED_LANGUAGES:
        return str(preference)
    return detect_language(accept_language)


def translate_text(language: str, text: str, **values: object) -> str:
    if language == "ru":
        translated = text
    else:
        translated = _EN_CATALOG.get(text)
        if translated is None:
            translated = text
            for pattern, replacement in _RUNTIME_EN_PATTERNS:
                translated = pattern.sub(replacement, translated)
    if values:
        try:
            translated = translated.format(**values)
        except (KeyError, ValueError):
            pass
    return translated


class Translator:
    def __init__(self, language: str) -> None:
        self.language = language

    def __call__(self, text: str, **values: object) -> str:
        return translate_text(self.language, text, **values)


def normalize_language_preference(value: str | None) -> str | None:
    return value if value in LANGUAGE_PREFERENCES else None


def normalize_theme_preference(value: str | None) -> str | None:
    return value if value in THEME_PREFERENCES else None


def resolve_theme_attr(preference: str | None) -> str:
    return preference if preference in ("light", "dark") else "light"


def language_for_request(request: Any) -> str:
    """Resolve and cache the effective language for the current request."""
    cached = getattr(request.state, "language", None)
    if cached in SUPPORTED_LANGUAGES:
        return cached
    user = getattr(request.state, "current_user", None)
    if user is not None:
        language = resolve_language(user.language, request.headers.get("accept-language"))
    else:
        language = detect_language(request.headers.get("accept-language"))
    request.state.language = language
    return language


def tr(request: Any, text: str, **values: object) -> str:
    return translate_text(language_for_request(request), text, **values)
