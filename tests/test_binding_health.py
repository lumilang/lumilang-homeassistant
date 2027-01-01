"""A deployed design's broken bindings are re-checked as HA changes, classed, counted in the designs list, shown to
the editor and raised as a repair whose one-step fix clears them all."""  # @req HA-11

from __future__ import annotations

from homeassistant.components.repairs import DOMAIN as REPAIRS
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumilang import display as displays, wiring
from custom_components.lumilang.bindings import convert, parse_bindings, read_out
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.health import HEALTH, classify, issue_id
from custom_components.lumilang.spec import Context, compile_spec
from custom_components.lumilang.tiles import Entity

T = f"{DOMAIN}/designs"
GARDEN = {"entity": "switch.coffee", "name": "Garden", "tap": [{"action": "script.water_the_garden"}]}
DIMMABLE = {"friendly_name": "Kitchen", "supported_color_modes": ["brightness"], "color_mode": "brightness"}


async def _send(client, **msg) -> dict:
    await client.send_json_auto_id(msg)
    res = await client.receive_json()
    assert res["success"], res
    return res["result"]


def _issue(hass, design_id: str):
    return ir.async_get(hass).async_get_issue(DOMAIN, issue_id(design_id))


async def _fix(hass, hass_client, design_id: str, answer: dict) -> dict:
    client = await hass_client()
    flow = await (
        await client.post("/api/repairs/issues/fix", json={"handler": DOMAIN, "issue_id": issue_id(design_id)})
    ).json()
    assert flow["step_id"] in ("gone", "replace"), flow
    done = await (await client.post(f"/api/repairs/issues/fix/{flow['flow_id']}", json=answer)).json()
    assert done["type"] == "create_entry", done
    await hass.async_block_till_done()
    return flow


async def test_classes():
    assert classify({"status": wiring.OK}) is None
    assert classify({"status": "missing", "entity": "light.x", "gone": True}) == "missing"
    assert classify({"status": "missing", "service": "script.gone", "type": "run"}) == "service"
    assert classify({"status": "mismatch"}) == "unfit"
    assert classify({"status": wiring.UNAVAILABLE, "entity": "light.x"}) == "unavailable"
    assert classify({"status": wiring.OVERRIDE}) == "override"


async def test_lost_feature_and_deleted_entity_are_shown_and_fixed(
    hass, mqtt_mock, panel_entry, hass_ws_client, hass_client
):
    source = MockConfigEntry(domain="demo")
    source.add_to_hass(hass)
    reg = er.async_get(hass)
    for domain, uid, oid in (("light", "k", "kitchen"), ("switch", "c", "coffee"), ("switch", "c2", "coffee_2")):
        reg.async_get_or_create(domain, "demo", uid, config_entry=source, suggested_object_id=oid)
    hass.states.async_set("light.kitchen", "on", DIMMABLE)
    hass.states.async_set("switch.coffee", "off", {"friendly_name": "Coffee"})
    hass.states.async_set("switch.coffee_2", "off", {"friendly_name": "Coffee 2"})
    assert await async_setup_component(hass, REPAIRS, {})
    client = await hass_ws_client(hass)
    tiles = [{"entity": "light.kitchen", "size": "2x1"}, {"entity": "switch.coffee"}]
    made = await _send(client, type=f"{T}/create", name="Kitchen", pages=[{"tiles": tiles}])
    await _send(client, type=f"{T}/assign", design_id=made["id"], panel_ids=[panel_entry.runtime_data.panel_id])
    await hass.async_block_till_done()
    health = hass.data[HEALTH]

    async def shown() -> tuple[int, bool, list[str]]:
        """The designs list's count, whether a repair is up, and the editor's binding findings."""
        await hass.async_block_till_done()
        await health.async_refresh()  # the debounced check, now
        listed = {d["id"]: d for d in (await _send(client, type=f"{T}/list"))["designs"]}
        compiled = await _send(client, type=f"{T}/compile", design_id=made["id"])
        codes = [
            f["code"] for f in compiled["findings"] if f["code"].startswith("binding_") or f["code"] == "missing_entity"
        ]
        return listed[made["id"]]["broken"], _issue(hass, made["id"]) is not None, codes

    assert await shown() == (0, False, [])

    # A light that is no longer dimmable: its 2x1 tile's brightness no longer fits.
    hass.states.async_set("light.kitchen", "on", {"friendly_name": "Kitchen", "supported_color_modes": ["onoff"]})
    assert await shown() == (1, True, ["binding_mismatch"])
    await _fix(hass, hass_client, made["id"], {"keep": True})
    assert await shown() == (0, False, [])
    assert (await _send(client, type=f"{T}/get", design_id=made["id"]))["pages"][0]["tiles"][0].get("size") is None

    # A switch deleted from HA: replaced in one step, the likeliest first.
    reg.async_remove("switch.coffee")
    hass.states.async_remove("switch.coffee")
    assert await shown() == (1, True, ["missing_entity"])
    flow = await _fix(hass, hass_client, made["id"], {"entity_id": "switch.coffee_2"})
    assert flow["data_schema"][0]["selector"]["select"]["options"][0]["value"] == "switch.coffee_2"
    assert await shown() == (0, False, [])

    # Renamed: the binding follows it, and nothing is broken.
    reg.async_update_entity("light.kitchen", new_entity_id="light.kitchen_main")
    hass.states.async_set("light.kitchen_main", "on", {"friendly_name": "Kitchen"})
    assert await shown() == (0, False, [])

    # Unavailable: counted and shown, but no repair (it passes on its own).
    hass.states.async_set("switch.coffee_2", "unavailable", {})
    assert await shown() == (1, False, ["binding_unavailable"])


async def test_the_panel_says_a_gone_or_unavailable_entity_in_home_assistants_words():
    """The fourth indication: on the panel, a broken binding reads as HA says it, never a stale value."""

    ctx = Context({"sensor.t": Entity("sensor.t", "T", attributes={"unit_of_measurement": "°C"}, state="20")})
    screen = compile_spec({"tiles": ["switch.gone", "sensor.t"]}, displays.BOARDS["dlc35010r"], ctx)
    text, unit = parse_bindings(None, {k: screen["bindings"][k] for k in ("t0.word", "t1.unit")})  # type: ignore[arg-type]
    assert convert(text, None) == "Entity not available" and convert(text, "unavailable") == "Unavailable"
    assert unit.default == "Entity not available" and read_out(unit, "unknown", {}, str) == "Unknown"


async def _flow(hass, hass_client, design_id: str):
    """The repair's fix opened as a person opens it, and a way to answer it."""
    client = await hass_client()
    issue = issue_id(design_id)
    flow = await (await client.post("/api/repairs/issues/fix", json={"handler": DOMAIN, "issue_id": issue})).json()

    async def answer(**fields) -> dict:
        res = await (await client.post(f"/api/repairs/issues/fix/{flow['flow_id']}", json=fields)).json()
        await hass.async_block_till_done()
        await hass.data[HEALTH].async_refresh()
        return res

    return flow, answer


async def _shown_design(hass, client, panel_entry, tiles, *more_pages) -> str:
    assert await async_setup_component(hass, REPAIRS, {})
    pages = [{"title": "Home", "tiles": tiles}, *more_pages]
    made = await _send(client, type=f"{T}/create", name="Kitchen", pages=pages)
    await _send(client, type=f"{T}/assign", design_id=made["id"], panel_ids=[panel_entry.runtime_data.panel_id])
    await hass.async_block_till_done()
    await hass.data[HEALTH].async_refresh()
    return made["id"]


def _fields(flow: dict) -> dict[str, dict]:
    return {f["name"]: f.get("selector") or {} for f in flow["data_schema"]}


async def test_a_gone_entity_nothing_can_replace_still_offers_every_entity_and_its_removal(
    hass, mqtt_mock, panel_entry, hass_ws_client, hass_client
):
    hass.states.async_set("sensor.humidity", "50", {"friendly_name": "Humidity"})
    client = await hass_ws_client(hass)
    design = await _shown_design(hass, client, panel_entry, ["vacuum.robot", "sensor.humidity"])
    assert _issue(hass, design)
    flow, answer = await _flow(hass, hass_client, design)
    assert flow["step_id"] == "gone" and flow["description_placeholders"]["entity"] == "vacuum.robot"
    fields = _fields(flow)
    assert "entity" in fields["entity_id"], "no list of candidates when it would be empty: any entity can be picked"
    assert (await answer(entity_id="sensor.humidity"))["type"] == "create_entry"
    tiles = (await _send(client, type=f"{T}/get", design_id=design))["pages"][0]["tiles"]
    assert [t if isinstance(t, str) else t["entity"] for t in tiles] == ["sensor.humidity", "sensor.humidity"]
    assert _issue(hass, design) is None


async def test_a_gone_entitys_tile_can_be_removed(hass, mqtt_mock, panel_entry, hass_ws_client, hass_client):
    hass.states.async_set("switch.coffee", "off", {"friendly_name": "Coffee"})
    client = await hass_ws_client(hass)
    design = await _shown_design(hass, client, panel_entry, ["vacuum.robot", "switch.coffee"])
    _, answer = await _flow(hass, hass_client, design)
    assert (await answer())["errors"] == {"base": "pick_one"}
    assert (await answer(remove=True))["type"] == "create_entry"
    tiles = (await _send(client, type=f"{T}/get", design_id=design))["pages"][0]["tiles"]
    assert [t if isinstance(t, str) else t["entity"] for t in tiles] == ["switch.coffee"]
    assert _issue(hass, design) is None


async def test_a_tile_whose_action_is_gone_is_named_and_removed(
    hass, mqtt_mock, panel_entry, hass_ws_client, hass_client
):
    """Its entity is well, so no other entity mends it: the repair said the design was whole while its notice stayed."""
    hass.states.async_set("switch.coffee", "off", {"friendly_name": "Coffee"})
    client = await hass_ws_client(hass)
    tiles = ["switch.coffee", GARDEN]
    design = await _shown_design(hass, client, panel_entry, tiles)
    assert _issue(hass, design)
    flow, answer = await _flow(hass, hass_client, design)
    assert flow["step_id"] == "broken", flow
    assert flow["description_placeholders"]["tile"] == "Garden" and flow["description_placeholders"]["why"]
    assert flow["description_placeholders"]["editor"] == f"/lumilang/design/{design}"
    assert set(_fields(flow)) == {"remove"}
    assert (await answer(remove=True))["type"] == "create_entry"
    assert len((await _send(client, type=f"{T}/get", design_id=design))["pages"][0]["tiles"]) == 1
    assert _issue(hass, design) is None


async def test_several_broken_tiles_are_all_listed(hass, mqtt_mock, panel_entry, hass_ws_client, hass_client):
    client = await hass_ws_client(hass)
    hass.states.async_set("switch.coffee", "off", {"friendly_name": "Coffee"})
    tiles = ["vacuum.robot", "light.gone", GARDEN]
    design = await _shown_design(hass, client, panel_entry, tiles)
    issue = _issue(hass, design)
    flow, answer = await _flow(hass, hass_client, design)
    assert flow["step_id"] == "pick"
    options = _fields(flow)["tile"]["select"]["options"]
    assert issue.translation_placeholders["n"] == str(len(options)) == "3"
    assert ["vacuum.robot" in options[0]["label"], "light.gone" in options[1]["label"]] == [True, True]
    assert "Garden" in options[2]["label"]
    assert (await answer(tile="2"))["step_id"] == "broken"


async def test_an_answer_never_changes_another_tile_than_the_form_named(
    hass, mqtt_mock, panel_entry, hass_ws_client, hass_client
):
    """The design was edited while the repair was open: the tile's place holds another tile now."""
    client = await hass_ws_client(hass)
    design = await _shown_design(hass, client, panel_entry, ["vacuum.robot", "light.gone"])
    _, answer = await _flow(hass, hass_client, design)
    assert (await answer(tile="0"))["description_placeholders"]["entity"] == "vacuum.robot"
    await _send(client, type=f"{T}/update", design_id=design, design={"pages": [{"tiles": ["light.gone"]}]})
    again = await answer(remove=True)
    assert again["type"] == "form" and again["description_placeholders"]["entity"] == "light.gone"
    assert (await _send(client, type=f"{T}/get", design_id=design))["pages"][0]["tiles"]


async def test_a_gone_entity_its_own_action_also_names_is_called_gone(
    hass, mqtt_mock, panel_entry, hass_ws_client, hass_client
):
    client = await hass_ws_client(hass)
    hass.services.async_register("light", "toggle", lambda call: None)
    tap = [{"action": "light.toggle", "target": {"entity_id": "light.gone"}}]
    design = await _shown_design(hass, client, panel_entry, [{"entity": "light.gone", "tap": tap}])
    flow, _ = await _flow(hass, hass_client, design)
    assert flow["step_id"] == "gone"
