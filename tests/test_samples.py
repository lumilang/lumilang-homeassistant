"""The setup's pictures show devices Home Assistant does not have, and it never gets them."""

from homeassistant.core import HomeAssistant
from homeassistant.helpers.template import Template

from custom_components.lumilang import energy
from custom_components.lumilang.samples import SAMPLE, sampled


async def test_a_sample_device_is_seen_by_the_picture_alone(hass: HomeAssistant) -> None:  # @req HA-58
    hass.states.async_set("light.own", "on")
    assert sampled(hass, None) is hass
    sample = {
        "states": {"light.demo": {"state": "off"}, "light.own": {"state": "off"}},
        "energy": {"solar": ["sensor.s"]},
    }
    other, both = sampled(hass, SAMPLE(sample)), "{{ states('light.own') }} {{ states('light.demo') }}"
    assert Template(both, other).async_render() == "on off"  # what the house has is never replaced
    assert Template(both, hass).async_render() == "on unknown"
    assert hass.states.get("light.demo") is None and len(hass.states.async_all()) == 1
    assert (await energy.async_setup_of(other)).solar == ("sensor.s",)
