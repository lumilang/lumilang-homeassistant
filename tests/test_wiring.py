"""Typed wiring: what every HA domain offers of every input type, and which tile each gets."""  # @req HA-5

from __future__ import annotations

import pytest

from custom_components.lumilang import tiles, wiring
from custom_components.lumilang.tiles import Entity
from custom_components.lumilang.websocket import PALETTE_DOMAINS
from custom_components.lumilang.wiring import DATE, NAV, NUMBER, ONOFF, OPTIONS, PAGE, RUN, TIME, TYPES, VALUE

# Every attribute and feature a domain's parts need: what a fully featured entity has.
FULL = {
    "supported_features": (1 << 23) - 1,
    "supported_color_modes": ["color_temp", "hs"],
    "options": ["a", "b"],
    "hvac_modes": ["off", "heat"],
    "preset_modes": ["eco"],
    "fan_modes": ["low"],
    "source_list": ["TV"],
    "available_modes": ["auto"],
    "operation_list": ["eco"],
    "current_temperature": 20.5,
    "humidity": 40,
}
READ = {VALUE}
SWITCHED = {VALUE, ONOFF}
RUNS = {VALUE, RUN}
# domain: (the types it offers fully featured, the types it offers with no features or attributes at all)
MATRIX: dict[str, tuple[set[str], set[str]]] = {
    "light": ({VALUE, ONOFF, NUMBER}, SWITCHED),
    "switch": (SWITCHED, SWITCHED),
    "input_boolean": (SWITCHED, SWITCHED),
    "automation": (SWITCHED, SWITCHED),
    "siren": (SWITCHED, READ),
    "fan": ({VALUE, ONOFF, NUMBER, OPTIONS}, SWITCHED),
    "humidifier": ({VALUE, ONOFF, NUMBER, OPTIONS}, SWITCHED),
    "cover": ({VALUE, ONOFF, NUMBER}, READ),
    "valve": ({VALUE, ONOFF, NUMBER}, READ),
    "lock": ({VALUE, ONOFF, RUN}, SWITCHED),
    "media_player": ({VALUE, ONOFF, NUMBER, OPTIONS, RUN}, READ),
    "vacuum": ({VALUE, ONOFF, RUN}, READ),
    "timer": ({VALUE, ONOFF, RUN}, {VALUE, ONOFF, RUN}),
    "scene": (RUNS, RUNS),
    "script": (RUNS, RUNS),
    "button": (RUNS, RUNS),
    "input_button": (RUNS, RUNS),
    "climate": ({VALUE, NUMBER, OPTIONS}, READ),
    "water_heater": ({VALUE, NUMBER, OPTIONS}, READ),
    "number": ({VALUE, NUMBER}, {VALUE, NUMBER}),
    "input_number": ({VALUE, NUMBER}, {VALUE, NUMBER}),
    "select": ({VALUE, OPTIONS}, READ),
    "input_select": ({VALUE, OPTIONS}, READ),
    "alarm_control_panel": ({VALUE, OPTIONS}, {VALUE, OPTIONS}),
    **dict.fromkeys(
        ("sensor", "binary_sensor", "weather", "person", "camera", "sun", "device_tracker", "event", "update"),
        (READ, READ),
    ),
}
# The tile a fully featured entity of each domain gets; a bare one's, where it differs.
KIND = {d: (tiles.default_kind(d), tiles.default_kind(d)) for d in MATRIX} | {
    "cover": ("cover", "sensor"),
    "valve": ("toggle", "sensor"),
    "siren": ("toggle", "sensor"),
    "media_player": ("media", "sensor"),
    "vacuum": ("vacuum", "sensor"),
    "climate": ("climate", "sensor"),
    "water_heater": ("climate", "sensor"),
    "select": ("select", "sensor"),
    "input_select": ("select", "sensor"),
}


def test_every_domain_a_tile_can_show_is_in_the_matrix():
    known = set(PALETTE_DOMAINS) | set(tiles.TOGGLE_DOMAINS) | set(tiles.BUTTON_DOMAINS) | set(tiles.OWN_KIND)
    assert known | set(wiring.OFFERS) <= set(MATRIX)


def types_of(entity):
    return {o["type"] for o in wiring.offers(entity)}


@pytest.mark.parametrize("domain", sorted(MATRIX))
@pytest.mark.parametrize("kind", TYPES)
def test_domain_against_type(domain, kind):
    """Every domain against every input type: offered exactly when the matrix says, fully featured and bare."""
    full, bare = MATRIX[domain]
    assert (kind in types_of(Entity(f"{domain}.x", "X", attributes=FULL))) == (kind in full)
    assert (kind in types_of(Entity(f"{domain}.x", "X"))) == (kind in bare)


@pytest.mark.parametrize("domain", sorted(MATRIX))
def test_the_tile_each_domain_gets(domain):
    full, bare = KIND[domain]
    assert wiring.kind_for(Entity(f"{domain}.x", "X", attributes=FULL)) == full
    assert wiring.kind_for(Entity(f"{domain}.x", "X")) == bare


def test_every_kind_has_its_inputs_and_every_type_is_used():
    assert set(wiring.KIND_INPUTS) == set(tiles.KINDS)
    used = {i.type for inputs in wiring.KIND_INPUTS.values() for i in inputs}
    offered = {r.type for d in MATRIX for r in wiring.rows(d)}
    assert used | offered | {NAV} == set(TYPES)
    assert {TIME, DATE, PAGE} <= used


def test_a_number_carries_its_range_step_and_unit():
    temp = Entity("climate.x", "X", attributes={"supported_features": 1, "min_temp": 5, "max_temp": 30})
    setpoint = next(o for o in wiring.offers(temp, "°F") if o["part"] == "setpoint")
    assert setpoint == {
        "type": NUMBER,
        "part": "setpoint",
        "service": "climate.set_temperature",
        "field": "temperature",
        "attribute": "temperature",
        "lo": 5,
        "hi": 30,
        "step": 0.5,
        "unit": "°F",
    }
    level = Entity("input_number.x", "X", attributes={"min": 1, "max": 9, "step": 2, "unit_of_measurement": "W"})
    value = next(o for o in wiring.offers(level) if o["type"] == NUMBER)
    assert (value["service"], value["lo"], value["hi"], value["step"], value["unit"]) == (
        "input_number.set_value",
        1,
        9,
        2,
        "W",
    )


def test_a_readable_value_carries_its_unit_or_device_class():
    t = Entity("sensor.t", "T", attributes={"unit_of_measurement": "°C", "device_class": "temperature"})
    assert wiring.offers(t) == [{"type": VALUE, "part": "state", "unit": "°C", "device_class": "temperature"}]


def test_a_script_with_fields_runs_by_its_own_service():
    fields = {"minutes": {"required": True, "selector": {"number": {}}}}
    script = Entity("script.nap", "Nap")
    run = next(o for o in wiring.offers(script, script={"service": "script.nap", "fields": fields}) if o["type"] == RUN)
    assert run == {"type": RUN, "part": "run", "service": "script.nap", "fields": fields}
    plain = next(o for o in wiring.offers(script, script={"service": "script.nap", "fields": {}}) if o["type"] == RUN)
    assert plain["service"] == "script.turn_on"


def test_alarm_options_follow_its_features():
    alarm = Entity("alarm_control_panel.x", "X", attributes={"supported_features": 1 | 4})
    arm = next(o for o in wiring.offers(alarm) if o["type"] == OPTIONS)
    assert arm["options"] == ["disarm", "arm_home", "arm_night"]


def test_a_kind_a_domain_owns_is_for_that_domain_only():
    switch = Entity("switch.x", "X", attributes=FULL)
    assert [why for _, why in wiring.unmet("light", switch)] == ["a light tile is for light"]
    assert wiring.fits("toggle", switch) and wiring.fits("sensor", switch)


def test_a_part_counts_only_where_the_tile_draws_it():
    onoff = Entity("light.x", "X", attributes={"supported_color_modes": ["onoff"]})
    assert wiring.fits("light", onoff, "1x1")
    assert [(i.name, why) for i, why in wiring.unmet("light", onoff, "2x1")] == [
        ("brightness", "light.x offers no brightness (number)")
    ]
    assert not wiring.unmet("light", onoff, "2x1", features=[])  # brightness not shown
    player = Entity("media_player.x", "X", attributes={"supported_features": 1})
    assert wiring.fits("media", player, "2x1") and not wiring.fits("media", player, "2x2")


# --- automatic wiring ---------------------------------------------------------------------------


def test_an_entity_is_wired_part_by_part():
    kitchen = Entity("light.kitchen", "Kitchen", attributes={"supported_color_modes": ["hs"]})
    wired = wiring.wire_entity(kitchen)
    assert (wired["tile"], wired["kind"], wired["size"]) == ({"entity": "light.kitchen"}, "light", "1x1")
    assert [(p["input"], p["type"], p["service"]) for p in wired["parts"]] == [("on", ONOFF, "light.turn_on")]
    player = Entity("media_player.tv", "TV", attributes={"supported_features": 1 | 4})
    wired = wiring.wire_entity(player)
    assert (wired["kind"], wired["size"], [p["input"] for p in wired["parts"]]) == ("media", "2x1", ["play"])


def test_an_entity_lacking_its_domains_tile_gets_one_that_fits():
    """A climate without a setpoint would draw a setpoint that does nothing: it is wired as a sensor."""
    fan_only = Entity("climate.fan", "Fan", attributes={"supported_features": 8, "fan_modes": ["low"]})
    wired = wiring.wire_entity(fan_only)
    assert wired["tile"] == {"entity": "climate.fan", "tile": "sensor"} and wired["parts"][0]["type"] == VALUE


def test_a_script_with_fields_runs_with_them():
    fields = {
        "minutes": {"required": True, "default": 20},
        "room": {"required": True},
        "note": {"selector": {"text": {}}},
    }
    wired = wiring.wire_entity(Entity("script.nap", "Nap"), script={"service": "script.nap", "fields": fields})
    assert wired["tile"] == {"entity": "script.nap", "data": {"minutes": 20}}  # HA-25: the defaults, as constants
    assert wired["unfilled"] == ["room"]
    assert "data" not in wiring.wire_entity(Entity("script.plain", "Plain"))["tile"]


def test_a_service_is_a_button_on_the_entity_it_acts_on():
    lamp = Entity("light.lamp", "Lamp")
    wired = wiring.wire_service("light.turn_on", lamp, {"brightness_pct": 40}, {"brightness_pct": {}})
    step = {"action": "light.turn_on", "target": {"entity_id": "light.lamp"}, "data": {"brightness_pct": 40}}
    assert wired["tile"] == {"entity": "light.lamp", "tile": "button", "tap": [step]} and "unfilled" not in wired
    assert wiring.wire_service("notify.x", lamp, {}, {"message": {"required": True}})["unfilled"] == ["message"]
    with pytest.raises(wiring.WireError, match="no service"):
        wiring.wire_service("light.nope", lamp, {}, None)
    with pytest.raises(wiring.WireError, match="needs an entity"):
        wiring.wire_service("light.turn_on", None, {}, {})


# --- the type checker -------------------------------------------------------------------------

ENTITY_KINDS = [k for k in tiles.KINDS if k not in tiles.NO_ENTITY]


def _world(*entities: Entity, services: dict | None = None, scripts: dict | None = None, pages: int = 1):
    known = {e.entity_id: e for e in entities}
    return wiring.World(known.get, (services or {}).get, lambda e: (scripts or {}).get(e), pages)


def _expected_fit(kind: str, domain: str) -> bool:
    """Independently of the table: a kind a domain owns fits it alone (fully featured, it offers all that kind
    draws); a toggle fits what switches, a button what runs, a sensor anything."""
    owners = [d for d, k in tiles.OWN_KIND.items() if k == kind]
    if owners:
        return domain in owners
    return {
        "toggle": ONOFF in MATRIX[domain][0],
        "button": domain in tiles.BUTTON_DOMAINS,
        "sensor": True,
        "weather": domain == "weather",
    }[kind]


@pytest.mark.parametrize("domain", sorted(MATRIX))
@pytest.mark.parametrize("kind", ENTITY_KINDS)
def test_every_kind_on_every_domain(domain, kind):
    """Every domain against every tile kind: a mismatch unless it fits; with the override, never a mismatch."""
    e = Entity(f"{domain}.x", "X", attributes=FULL, state="on")
    got = {r["status"] for r in wiring.check_tile({"entity": e.entity_id, "tile": kind}, _world(e))}
    if _expected_fit(kind, domain):
        assert got == {wiring.OK}
    else:
        assert wiring.MISMATCH in got and got <= {wiring.OK, wiring.MISMATCH}
    forced = wiring.check_tile({"entity": e.entity_id, "tile": kind, "override": True}, _world(e))
    assert wiring.MISMATCH not in {r["status"] for r in forced}
    assert (wiring.OVERRIDE in {r["status"] for r in forced}) == (not _expected_fit(kind, domain))


def test_a_mismatch_says_why_and_offers_the_tile_that_fits():
    switch = Entity("switch.coffee", "Coffee", state="on")
    [res] = wiring.check_tile({"entity": "switch.coffee", "tile": "light"}, _world(switch))
    assert res == {
        "binding": "on",
        "type": ONOFF,
        "entity": "switch.coffee",
        "status": wiring.MISMATCH,
        "message": "a light tile is for light",
        "fix": "toggle",
    }
    wide = wiring.check_tile({"entity": "switch.coffee", "tile": "light", "size": "2x1"}, _world(switch))
    assert [(r["binding"], r["status"]) for r in wide] == [("on", wiring.MISMATCH), ("brightness", wiring.MISMATCH)]
    flat = Entity("light.bulb", "Bulb", attributes={"supported_color_modes": ["onoff"]}, state="on")
    got = wiring.check_tile({"entity": "light.bulb", "size": "2x1"}, _world(flat))
    assert [(r["binding"], r["status"]) for r in got] == [("on", wiring.OK), ("brightness", wiring.MISMATCH)]


def test_an_override_is_still_checked_where_it_can_be():
    """A number tile forced onto a sensor: badged as an override, and its value must still be a number."""
    for state, problem in (("21.5", False), ("on", True)):
        s = Entity("sensor.x", "X", state=state)
        [res] = wiring.check_tile({"entity": "sensor.x", "tile": "number", "override": True}, _world(s))
        assert res["status"] == wiring.OVERRIDE and ("not a number" in res["message"]) == problem


def test_a_gone_entity_is_missing():
    [res] = wiring.check_tile("light.gone", _world())
    assert (res["status"], res["gone"]) == (wiring.MISSING, True)
    assert wiring.findings([res]) == []  # layout()'s missing_entity says so already


def test_own_actions_are_checked():
    lamp = Entity("light.lamp", "Lamp", state="off")
    services = {"light.turn_on": {}, "notify.phone": {"message": {"required": True}}}
    tap = [
        {"action": "light.turn_on", "target": {"entity_id": "light.lamp"}},
        {"if": [], "then": [{"action": "notify.phone", "data": {}}]},
        {"action": "light.nope"},
        {"action": "light.turn_on", "target": {"entity_id": "light.gone"}},
        {"action": "{{ 'light.turn_on' }}"},
    ]
    got = wiring.check_tile({"entity": "light.lamp", "tile": "button", "tap": tap}, _world(lamp, services=services))
    assert [(r["binding"], r["status"]) for r in got] == [
        ("tap", wiring.OK),
        ("tap", wiring.MISMATCH),  # notify.phone needs message
        ("tap", wiring.MISSING),
        ("tap", wiring.MISSING),
        ("tap", wiring.OVERRIDE),
    ]  # a button's run is its own actions: no mismatch for a light that does not run


def test_a_script_run_without_its_required_fields_is_a_mismatch():
    nap = Entity("script.nap", "Nap", state="off")
    scripts = {"script.nap": {"service": "script.nap", "fields": {"minutes": {"required": True}}}}
    [res] = wiring.check_tile("script.nap", _world(nap, scripts=scripts))
    assert (res["status"], res["message"]) == (wiring.MISMATCH, "script.nap runs without minutes")
    tap = [{"action": "script.nap", "data": {"minutes": 5}}]
    services = {"script.nap": scripts["script.nap"]["fields"]}
    got = wiring.check_tile({"entity": "script.nap", "tap": tap}, _world(nap, services=services, scripts=scripts))
    assert [r["status"] for r in got] == [wiring.OK]


def test_panel_sources_and_pages_count_as_bound():
    world = _world(pages=2)
    assert {r["status"] for r in wiring.check_tile({"tile": "clock"}, world)} == {wiring.OK}
    assert wiring.check_tile({"tile": "page", "page": 2}, world)[0]["status"] == wiring.OK
    assert wiring.check_tile({"tile": "page", "page": 3}, world)[0]["status"] == wiring.MISSING
    lamp = Entity("light.lamp", "Lamp", state="on")
    held = wiring.check_tile({"entity": "light.lamp", "hold": {"page": 5}}, _world(lamp, pages=2))
    assert held[-1] == {
        "binding": "hold",
        "type": PAGE,
        "status": wiring.MISSING,
        "message": "hold: page 5 does not exist",
    }


def test_a_raw_lumilang_tiles_bindings():
    t = Entity("sensor.t", "T", attributes={"unit_of_measurement": "°C"}, state="warm")
    tile = {
        "tile": "lumilang",
        "node": {},
        "bindings": {
            "a": "sensor.t",
            "b": "sensor.t.unit_of_measurement",
            "c": "sensor.t.nope",
            "d": {"entity_id": "sensor.t", "as": "number"},
            "e": "{{ now() }}",
            "f": "sensor.gone",
        },
        "actions": {"go": [{"action": "light.nope"}]},
    }
    got = {r["binding"]: r["status"] for r in wiring.check_tile(tile, _world(t))}
    assert got == {
        "a": wiring.OK,
        "b": wiring.OK,
        "c": wiring.MISSING,
        "d": wiring.MISMATCH,
        "e": wiring.OVERRIDE,
        "f": wiring.MISSING,
        "go": wiring.MISSING,
    }


def test_findings_are_warnings_by_tile():
    switch = Entity("switch.coffee", "Coffee", state="on")
    checked = wiring.check(
        [{"tiles": ["switch.coffee"]}, {"tiles": [{"entity": "switch.coffee", "tile": "light"}]}], _world(switch)
    )
    assert [(r["index"], r["page"], r["status"]) for r in checked] == [(0, 0, wiring.OK), (1, 1, wiring.MISMATCH)]
    [finding] = wiring.findings(checked)
    assert (finding["severity"], finding["code"], finding["index"], finding["fix"]) == (
        "warning",
        "binding_mismatch",
        1,
        "toggle",
    )


def test_new_tiles_are_what_the_entity_offers() -> None:
    """The tile the setup and the palette give an entity (kind_for at its default size) is one check() finds nothing
    on: a range thermostat (HA demo's Ecobee) gets no setpoint keys it can't set. The editor holds its chooser to the
    same cases (frontend/test/newtile.test.ts)."""
    import json
    from pathlib import Path

    cases = json.loads((Path(__file__).parent / "fixtures/new_tiles.json").read_text("utf-8"))["cases"]
    entities = {
        c["entity_id"]: Entity(c["entity_id"], c["entity_id"], attributes=c["attributes"], state=c["state"])
        for c in cases
    }
    world = wiring.World(entity=entities.get, fields=lambda _s: {})
    for c in cases:
        entity = entities[c["entity_id"]]
        kind = wiring.kind_for(entity)
        tile = wiring.as_tile(entity, kind) | {"size": tiles.default_size(kind, entity)}
        assert (tile.get("tile"), tile["size"]) == (c["tile"], c["size"]), c["entity_id"]
        assert [r for r in wiring.check_tile(tile, world) if r["status"] != wiring.OK] == [], c["entity_id"]
