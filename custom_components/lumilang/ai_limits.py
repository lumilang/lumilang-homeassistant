"""@req HA-290 The model and output limit of the person's AI, where Home Assistant lets them be read."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant, split_entity_id
from homeassistant.helpers import device_registry as dr, entity_registry as er

_LOGGER = logging.getLogger(__name__)

# The output limit each integration sends while the person set none (its own const.py, read in 2026.2 to 2026.12).
# Any other integration's limit is unknown: nothing is guessed. Ollama has a context size and no output limit.
DEFAULT_TOKENS = {
    "anthropic": 3000,
    "openai_conversation": 3000,
    "google_generative_ai_conversation": 3000,
    "llama_cpp": 3000,
}
GOOGLE_AI_TASK = 19400  # Google's AI task has a higher default of its own
# Below this a whole screen or several pages may be cut off, by an AI task or a conversation agent. Measured with small
# models on whole screens: at 3,000 one of six answers was complete, at 30,000 all six, with up to 11,516 output tokens.
NEEDS = 16_000

UNKNOWN: dict[str, Any] = {"model": None, "limit": None, "small": False, "name": None, "settings": None}


def limit_of(hass: HomeAssistant, entity_id: str) -> dict[str, Any]:
    """The model and output limit behind an AI task or conversation entity; `small` where the limit is known to be
    below what a whole screen needs. These are each integration's internals: whatever does not read is unknown."""
    try:
        if (found := er.async_get(hass).async_get(entity_id)) is None or found.platform not in DEFAULT_TOKENS:
            return UNKNOWN
        entry = hass.config_entries.async_get_entry(found.config_entry_id or "")
        sub = entry.subentries.get(found.config_subentry_id or "") if entry else None
        if sub is None:
            return UNKNOWN
        default = DEFAULT_TOKENS[found.platform]
        if split_entity_id(entity_id)[0] == "ai_task" and found.platform == "google_generative_ai_conversation":
            default = GOOGLE_AI_TASK
        limit = sub.data.get("max_tokens", default)
        if not isinstance(limit, (int, float)) or limit <= 0:
            return UNKNOWN
        device = dr.async_get(hass).async_get(found.device_id) if found.device_id else None
        model = (device.model if device else None) or sub.data.get("chat_model")
        return {
            "model": str(model) if model else None,
            "limit": int(limit),
            "small": limit < NEEDS,
            # Home Assistant's page of the integration, opened at this account, and the row whose gear holds the limit.
            "name": sub.title or None,
            "settings": f"/config/integrations/integration/{found.platform}#config_entry={found.config_entry_id}",
        }
    except Exception:  # whatever Home Assistant or an integration changes there, the limit is unknown
        _LOGGER.debug("the output limit of %s could not be read", entity_id, exc_info=True)
        return UNKNOWN
