"""Binding forms and value conversion."""

from __future__ import annotations

import pytest
import voluptuous as vol

from custom_components.lumilang.bindings import Binding, BindingSet, convert, parse_bindings


def test_forms(hass):
    b = {
        x.key: x
        for x in parse_bindings(
            hass,
            {
                "a": "light.x",
                "b": "light.x.brightness",
                "c": "{{ 1 + 1 }}",
                "d": {"entity_id": "sensor.t", "as": "number", "default": 0},
            },
        )
    }
    assert (b["a"].entity_id, b["a"].attribute) == ("light.x", None)
    assert (b["b"].entity_id, b["b"].attribute) == ("light.x", "brightness")
    assert b["c"].template is not None
    assert b["d"].as_type == "number" and b["d"].default == 0
    with pytest.raises(vol.Invalid):
        parse_bindings(hass, {"x": "not an entity"})
    with pytest.raises(vol.Invalid):
        parse_bindings(hass, {"x": {"as": "number"}})


@pytest.mark.parametrize(
    ("as_type", "raw", "want"),
    [
        ("auto", "21.5", 21.5),
        ("auto", "3", 3),
        ("auto", "on", "on"),
        ("auto", [1, 2], [1, 2]),
        ("bool", "on", True),
        ("bool", "off", False),
        ("bool", "playing", True),
        ("bool", 0, False),
        ("number", "12.0", 12),
        ("number", "nan", None),
        ("number", "x", None),
        ("string", 5, "5"),
        ("auto", "unavailable", None),
        ("auto", None, None),
    ],
)
def test_convert(as_type, raw, want):
    assert convert(Binding("k", as_type=as_type), raw) == want


def test_map_and_default():
    b = Binding("k", mapping={"on": 1, "off": 0}, default=-1)
    assert convert(b, "on") == 1 and convert(b, "unknown") == -1 and convert(b, "dim") == "dim"


@pytest.mark.parametrize(
    "raw", ["http://a.example/x.png", " HTTPS://a.example/x", "//a.example/x.png", " //a.example/x"]
)
def test_a_map_passes_no_address_on(raw):  # @req HA-82
    assert convert(Binding("k", mapping={"on": 1}, default=-1), raw) == -1


async def test_binding_set_reports_only_changes(hass):
    hass.states.async_set("sensor.t", "20")
    changes = []
    bs = BindingSet(
        hass, parse_bindings(hass, {"t": "sensor.t", "t2": "{{ states('sensor.t') | int * 2 }}"}), changes.append
    )
    assert bs.async_start() == {"t": 20, "t2": 40}
    hass.states.async_set("sensor.t", "21")
    await hass.async_block_till_done()
    assert {k: v for d in changes for k, v in d.items()} == {"t": 21, "t2": 42}
    changes.clear()
    hass.states.async_set("sensor.t", "21", {"unit": "C"})
    await hass.async_block_till_done()
    assert changes == []
    bs.async_stop()
    hass.states.async_set("sensor.t", "25")
    await hass.async_block_till_done()
    assert changes == []
