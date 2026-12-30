"""Test cameras for the e2e harness, one per configured scenario; `fake_camera.set` switches one at runtime."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv, discovery
from homeassistant.helpers.typing import ConfigType
import voluptuous as vol

DOMAIN = "fake_camera"
SCENARIOS = ("still", "changing", "slow", "flaky", "unavailable", "frozen")
PARAMS = {
    vol.Optional("scenario"): vol.In(SCENARIOS),
    vol.Optional("scene"): vol.Any(None, vol.Match(r"^\w+$")),  # scenes/<scene>.png (draw_scenes.py), not the counter
    vol.Optional("size"): vol.Match(r"^\d{1,5}x\d{1,5}$"),  # WxH of every counter frame
    vol.Optional("fps"): vol.All(vol.Coerce(float), vol.Range(min=0.01)),  # changing: new frames a second
    vol.Optional("delay"): vol.All(vol.Coerce(float), vol.Range(min=0)),  # slow: seconds before each snapshot
    vol.Optional("every"): vol.All(vol.Coerce(int), vol.Range(min=1)),  # flaky: every Nth snapshot fails
}
DEFAULTS = {"scenario": "still", "scene": None, "size": "640x360", "fps": 1.0, "delay": 10.0, "every": 3}
CAMERA = vol.Schema({vol.Required("name"): cv.slug, **PARAMS})
CONFIG_SCHEMA = vol.Schema({DOMAIN: vol.All(cv.ensure_list, [CAMERA])}, extra=vol.ALLOW_EXTRA)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    cameras = [{**DEFAULTS, **c} for c in config[DOMAIN]]
    hass.async_create_task(discovery.async_load_platform(hass, Platform.CAMERA, DOMAIN, {"cameras": cameras}, config))
    return True
