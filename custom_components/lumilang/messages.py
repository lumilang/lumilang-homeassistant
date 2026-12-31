"""User-visible errors and texts by translation key (strings.json), never English in code.

An error is a HomeAssistantError with `translation_key`: HA shows it in the user's language, and a websocket error
carries the key and placeholders so the editor renders it in its own (frontend/src/api/ws.ts). `config_panel.text` is
for what the integration composes itself (a notification, a step's extra line), in HA's language, English per key as
fallback.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.translation import async_get_translations

from .const import DOMAIN, TEXTS_CATEGORY

_EN: dict[str, Any] = json.loads((Path(__file__).parent / "translations" / "en.json").read_text("utf-8"))
_ARG = re.compile(r"{(\w+)}")


def _fill(text: str, placeholders: dict[str, str]) -> str:
    return _ARG.sub(lambda m: placeholders.get(m.group(1), m.group(0)), text)


def english(key: str, **placeholders: Any) -> str:
    """strings.json's `exceptions.<key>.message` in English, filled (logs, and a websocket error's `message`)."""
    return _fill(_EN["exceptions"][key]["message"], {k: str(v) for k, v in placeholders.items()})


class TranslatedError(HomeAssistantError):
    """A HomeAssistantError whose English str() needs no translation cache (unit tests, logs)."""

    def __init__(self, key: str, **placeholders: Any) -> None:
        ph = {k: str(v) for k, v in placeholders.items()}
        super().__init__(
            english(key, **ph), translation_domain=DOMAIN, translation_key=key, translation_placeholders=ph
        )


def error(key: str, **placeholders: Any) -> HomeAssistantError:
    return TranslatedError(key, **placeholders)


def send_error(
    connection: websocket_api.ActiveConnection, msg_id: int, code: str, key: str, **placeholders: Any
) -> None:
    """A websocket error with its translation key, for the editor to show in the user's language."""
    ph = {k: str(v) for k, v in placeholders.items()}
    connection.send_error(
        msg_id, code, english(key, **ph), translation_key=key, translation_domain=DOMAIN, translation_placeholders=ph
    )


def send_translated(connection: websocket_api.ActiveConnection, msg_id: int, code: str, err: Exception) -> None:
    """`err` as a websocket error: with its translation key when it has one, else its text (a document's detail)."""
    key = getattr(err, "translation_key", None)
    if key and getattr(err, "translation_domain", None) == DOMAIN:
        send_error(connection, msg_id, code, key, **(err.translation_placeholders or {}))  # type: ignore[attr-defined]
    else:
        connection.send_error(msg_id, code, str(err))


async def async_error_text(hass: HomeAssistant, key: str, **placeholders: Any) -> str:
    """strings.json's `exceptions.<key>` in HA's language, filled: for a sentence that is no answer to a command."""
    found = await async_get_translations(hass, hass.config.language, "exceptions", {DOMAIN})
    text = found.get(f"component.{DOMAIN}.exceptions.{key}.message")
    return _fill(text, placeholders) if text else english(key, **placeholders)


async def async_text(hass: HomeAssistant, key: str, **placeholders: Any) -> str:
    """strings.json's `config_panel.text.<key>` in HA's language (English where it lacks one), filled."""
    found = await async_get_translations(hass, hass.config.language, TEXTS_CATEGORY, {DOMAIN})
    text = found.get(f"component.{DOMAIN}.{TEXTS_CATEGORY}.text.{key}") or _EN[TEXTS_CATEGORY]["text"][key]
    return _fill(text, {k: str(v) for k, v in placeholders.items()})


class Reason(str):
    """Why something is refused, in English for an assistant and a log, with the translation key a person reads."""

    __slots__ = ("key", "placeholders")
    key: str
    placeholders: dict[str, str]

    def __new__(cls, key: str, **placeholders: str) -> Reason:
        made = super().__new__(cls, english(key, **placeholders))
        made.key, made.placeholders = key, placeholders
        return made


def send_reason(connection: websocket_api.ActiveConnection, msg_id: int, code: str, why: str) -> None:
    """`why` as a websocket error, in the person's language where it is a Reason."""
    if isinstance(why, Reason):
        send_error(connection, msg_id, code, why.key, **why.placeholders)
    else:
        connection.send_error(msg_id, code, why)


async def async_reason(hass: HomeAssistant, why: str) -> str:
    """`why` in Home Assistant's language where it is a Reason."""
    return await async_error_text(hass, why.key, **why.placeholders) if isinstance(why, Reason) else why


class KeyedError(ValueError):
    """A ValueError a user reads (a design or theme refused): its text by translation key, English in str()."""

    translation_domain = DOMAIN

    def __init__(self, key: str, **placeholders: Any) -> None:
        self.translation_key = key
        self.translation_placeholders = {k: str(v) for k, v in placeholders.items()}
        super().__init__(english(key, **self.translation_placeholders))
