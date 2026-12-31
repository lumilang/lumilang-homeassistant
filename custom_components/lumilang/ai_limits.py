"""@req HA-290 The model, output limit and context of the person's AI, where Home Assistant lets them be read."""

from __future__ import annotations

import logging
import re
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
# Below these an answer may be cut off: the largest of 140 recorded drawn answers was 9,427 output tokens, the editor's
# Ask AI answers (tiles only) stayed far below 3,000.
DRAWN_NEEDS = 10_000
TILES_NEED = 3_000
# Ollama has no output limit but a context: the request and the answer share it, and what does not fit is dropped
# without a word. A drawing's request alone is about 8,000 tokens (28,000 characters measured), Ask AI's about 2,000.
OLLAMA_CONTEXT = 8192  # Ollama's own const.py, 2026.2 to 2026.12
DRAWN_CONTEXT = 16_000
TILES_CONTEXT = 6_000
MODEL_ONLY = ("ollama", "open_router")  # their device says the model; their output limit is not known

# The small ones of a family by the names their makers give them, and local models of up to 8 billion parameters. A name
# that is not here is not judged.
SMALL = re.compile(
    r"(?<![a-z])(?:haiku|mini|nano|flash[-_ ]?lite)(?![a-z])|(?<![\d.])(?:[0-7](?:\.\d+)?|8(?:\.0)?)b(?![a-z])",
    re.IGNORECASE,
)

UNKNOWN: dict[str, Any] = {
    "model": None,
    "limit": None,
    "small": False,
    "default_limit": False,
    "small_model": None,
    "settings": None,
}


def small_model(name: str | None) -> bool | None:
    """True for a model its maker sells as a small one; None where the name says nothing."""
    return True if name and SMALL.search(name) else None


def limit_of(hass: HomeAssistant, entity_id: str) -> dict[str, Any]:
    """The model and output limit behind an AI task or conversation entity; `small` where the limit is known to be
    below what its use needs. These are each integration's internals: whatever does not read is unknown."""
    try:
        if (found := er.async_get(hass).async_get(entity_id)) is None or (
            found.platform not in DEFAULT_TOKENS and found.platform not in MODEL_ONLY
        ):
            return UNKNOWN
        entry = hass.config_entries.async_get_entry(found.config_entry_id or "")
        sub = entry.subentries.get(found.config_subentry_id or "") if entry else None
        if sub is None:
            return UNKNOWN
        drawn = split_entity_id(entity_id)[0] == "ai_task"
        device = dr.async_get(hass).async_get(found.device_id) if found.device_id else None
        model = (device.model if device else None) or sub.data.get("chat_model") or sub.data.get("model")
        model = str(model) if model else None
        # Home Assistant's page of the integration, opened at this account; the agent's settings are behind its gear.
        told = UNKNOWN | {
            "model": model,
            "small_model": small_model(model),
            "settings": f"/config/integrations/integration/{found.platform}#config_entry={found.config_entry_id}",
        }
        if found.platform in MODEL_ONLY:
            out = dict(told)
            context = sub.data.get("num_ctx", OLLAMA_CONTEXT) if found.platform == "ollama" else None
            if isinstance(context, (int, float)) and 0 < context < (need := DRAWN_CONTEXT if drawn else TILES_CONTEXT):
                out |= {"context": int(context), "needs": need}
            return out
        default = DEFAULT_TOKENS[found.platform]
        if drawn and found.platform == "google_generative_ai_conversation":
            default = GOOGLE_AI_TASK
        limit = sub.data.get("max_tokens", default)
        if not isinstance(limit, (int, float)) or limit <= 0:
            return told
        return told | {
            "limit": int(limit),
            "default_limit": limit == default,
            "small": limit < (DRAWN_NEEDS if drawn else TILES_NEED),
        }
    except Exception:  # whatever Home Assistant or an integration changes there, the limit is unknown
        _LOGGER.debug("the output limit of %s could not be read", entity_id, exc_info=True)
        return UNKNOWN
