"""Bindings whose value Home Assistant computes from a read: a calendar's events, a to-do list, the sun.

Each is a `Source`: the spec's key, the entity domains it reads, its parts and how often it is read. `read` answers a
binding's value by key, or None when the read failed (the values stay as they were); a source that has no entity to ask
(the sun's arc is computed) still names one, so the screen refreshes when it changes. The panel never asks.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Any

import voluptuous as vol

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .bindings import Binding

# What a source's binding may carry beside its key and part; a source takes the ones it names (`options`).
OPTION_KEYS = ("count", "within_hours", "battery_entity")


@dataclass(frozen=True)
class Source:
    key: str  # the spec key: {"calendar": "calendar.family", ...}
    domains: tuple[str, ...]
    parts: tuple[str, ...]
    every: timedelta  # read at least this often
    settle: timedelta  # and when the entity changes, at most this often
    options: Callable[[str, dict[str, Any]], dict[str, Any]]  # a binding's options, or raises vol.Invalid
    empty: Callable[[str, dict[str, Any]], Any]  # a part's value before the first read
    read: Callable[[HomeAssistant, str, list[Binding], dict[str, str]], Awaitable[dict[str, Any] | None]]


def refuse_options(key: str, kind: str, spec: dict[str, Any], allowed: tuple[str, ...]) -> None:
    """Raises for an option `kind` has no use for, naming what it takes."""
    extra = [o for o in OPTION_KEYS if o in spec and o not in allowed]
    if extra:
        took = " and ".join(allowed) if allowed else "no options"
        raise vol.Invalid(f"binding {key}: {kind} takes {took}, not {extra[0]}")
