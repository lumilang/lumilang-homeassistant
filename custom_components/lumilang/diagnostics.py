"""Diagnostics: what the panel announced and what HA drives on it; for a linked account, its state without tokens.

Every secret is redacted (#247): broker credentials, tokens and secrets by key wherever they sit, and by shape any text
that is one: a camera link, an assistant link's MCP address, an `Installation`/`Bearer` sign-in. The assistant link is
described by its state, never its id's secret part or the installation's id and secret."""

from __future__ import annotations

import re
from typing import Any

from homeassistant.components.diagnostics import REDACTED, async_redact_data
from homeassistant.core import HomeAssistant

from . import LumiLangConfigEntry, account, is_hub, pictures, relay_protocol as proto
from .ai import SETTINGS, agents_with_api
from .const import CONF_LUMILANG_MCP, DOMAIN, KIND_HUB
from .frontend import ABOUT
from .library import LIB_HA_SHA256, LIB_HA_VERSION, LIBRARY, LIBRARY_ERROR
from .link import ASSISTANTS

TO_REDACT = {
    "password",
    "username",
    "secret",
    "token",
    "access_token",
    "refresh_token",
    "authorization",
    "api_key",
    "client_secret",
    "url",  # a link's address carries its secret
}
# Text that is a credential whatever its key: a camera link, an MCP link, a relay sign-in.
SECRET_TEXT = re.compile(
    "|".join(
        (
            re.escape(proto.MCP_PATH),
            r"\bInstallation [\w-]{8,}\.[\w-]{8,}",
            r"\bBearer [\w.~+/=-]{8,}",
        )
    )
)


def scrub(data: Any, tokens: bool = False) -> Any:
    """`data` with every secret redacted: by key (TO_REDACT, at any depth), then any text shaped like one.
    `tokens`: a bare token of a camera too, where no hash is expected."""
    if isinstance(data, dict):
        return {k: REDACTED if str(k).lower() in TO_REDACT else scrub(v, tokens) for k, v in data.items()}
    if isinstance(data, list | tuple):
        return [scrub(v, tokens) for v in data]
    if isinstance(data, str) and (SECRET_TEXT.search(data) or pictures.is_link(data, tokens)):
        return REDACTED
    return data


def _assistant(hass: HomeAssistant) -> dict[str, Any] | None:
    """The connected assistants' state: socket, each one (short ids), identity's dates; never a secret."""
    if (assistants := hass.data.get(ASSISTANTS)) is None:
        return None
    status = assistants.status()
    return {
        **{k: status[k] for k in ("address", "insecure", "unusable", "state", "identity")},
        "signed_in": status["signed_in"] is not None,
        "assistants": [{**x, "id": x["id"][:8]} for x in status["assistants"]],
    }


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: LumiLangConfigEntry) -> dict[str, Any]:
    if is_hub(entry):
        return {"kind": KIND_HUB}  # it drives no panel: Home Assistant loads the integration from it
    if account.is_account(entry):
        return scrub(account.diagnostics(entry, hass))
    panel = entry.runtime_data.diagnostics()
    # What the house reported: a camera's token among it opens its picture.
    panel |= {key: scrub(panel[key], tokens=True) for key in ("screen", "state", "alert")}
    feed = hass.data.get(DOMAIN, {}).get("camera")
    return scrub(
        {
            "integration": hass.data.get(ABOUT),  # version, and the commit install_into_config.sh installed
            "entry": async_redact_data(dict(entry.data), TO_REDACT),
            "options": dict(entry.options),
            "panel": panel,
            "camera": feed.diagnostics() if feed else None,
            # The pinned `ha` library: in use, or why not (FMT-5; #157 went unseen without this).
            "library": {
                "version": LIB_HA_VERSION,
                "sha256": LIB_HA_SHA256,
                "in_use": LIBRARY in hass.data,
                "error": hass.data.get(LIBRARY_ERROR),
            },
            "assistant": _assistant(hass),
            # Design with Assist: the agents with this API turned on, and whether renders can be drawn.
            "ai": {
                "agents": agents_with_api(hass),
                "lumilang_mcp": bool(hass.data[SETTINGS].data.get(CONF_LUMILANG_MCP)),
            },
        }
    )
