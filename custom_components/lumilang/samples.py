"""Home Assistant as it would be with a few sample devices, for the setup's pictures (HA-58): what compiles and reads a
design sees them beside the house's own, and nothing of them is ever in Home Assistant."""

from __future__ import annotations

from typing import Any, cast

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import config_validation as cv
import voluptuous as vol

SAMPLE = vol.Schema(
    {
        vol.Required("states"): {
            cv.entity_id: {vol.Required("state"): str, vol.Optional("attributes", default=dict): dict}
        },
        vol.Optional("energy"): {
            **{vol.Optional(k, default=list): [cv.entity_id] for k in ("solar", "grid", "battery")},
            vol.Optional("devices", default=list): [vol.All([str], vol.Length(min=2, max=2))],
        },
    }
)


class _Over:
    """An object with some of its attributes its own."""

    def __init__(self, base: Any, **own: Any) -> None:
        self._base = base
        self.__dict__.update(own)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._base, name)


def sampled(hass: HomeAssistant, sample: dict[str, Any] | None) -> HomeAssistant:
    """`hass`, and `sample`'s entities where it has none of that name."""
    if not sample:
        return hass
    more = {e: State(e, s["state"], s["attributes"]) for e, s in sample["states"].items()}
    states = _Over(hass.states, get=lambda entity_id: hass.states.get(entity_id) or more.get(entity_id))
    # Without the template environments: each is bound to the Home Assistant it was made with.
    data = {k: v for k, v in hass.data.items() if not str(k).startswith("template.environment")}
    return cast(HomeAssistant, _Over(hass, states=states, data=data, sample_energy=sample.get("energy")))
