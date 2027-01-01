"""The LLM API: each tool, the expose settings, and the LumiLang MCP server or the local fallback."""

from __future__ import annotations

import base64
import json
from unittest.mock import patch

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er, llm
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
import voluptuous as vol

try:
    from probatio import to_openapi
except ImportError:  # HA before 2026.9
    from voluptuous_openapi import convert as to_openapi

from custom_components.lumilang import document as documents
from custom_components.lumilang.ai import SETTINGS
from custom_components.lumilang.const import CONF_LUMILANG_MCP, DOMAIN
from custom_components.lumilang.lumilang import state_keys

from .conftest import fire, published
from .test_spec import CTX, KITCHEN, MIXED, SIZES

MCP = "http://lumilang-mcp.test/mcp"
DOC = {"lumilang": 1, "id": "hello", "root": {"type": "label", "text": "{t}"}}
LAMP = {
    "lumilang": 1,
    "id": "lamp",
    "root": {"type": "button", "id": "b", "text": "Lamp", "on": {"tap": "lamp"}},
}
TOGGLE = {"lamp": [{"action": "light.toggle", "target": {"entity_id": "light.kitchen"}}]}


@pytest.fixture
async def ai(hass, mqtt_mock, panel_entry, monkeypatch):
    """The panel, with light.kitchen and sensor.outside exposed to Assist and switch.hidden not."""
    assert await async_setup_component(hass, "homeassistant", {})
    for entity_id, state in (("light.kitchen", "on"), ("sensor.outside", "12.5"), ("switch.hidden", "off")):
        hass.states.async_set(entity_id, state, {"friendly_name": entity_id.split(".")[1].title()})
        async_expose_entity(hass, "conversation", entity_id, entity_id != "switch.hidden")
    transport = panel_entry.runtime_data.transport
    publish = transport.async_publish

    async def publish_and_build(topic: str, payload: str, *args, **kwargs) -> None:
        await publish(topic, payload, *args, **kwargs)
        if topic.endswith("dn/lumilang/doc") and payload:  # the panel takes every document it is sent
            built = {"t": "built", "id": json.loads(payload)["id"], "nodes": 2}  # a report names its document
            hass.loop.call_soon(fire, hass, "up/lumilang/report", built)

    monkeypatch.setattr(transport, "async_publish", publish_and_build)
    return panel_entry


async def call(hass, tool: str, assistant: str | None = "conversation", **args):
    ctx = llm.LLMContext(platform="test", context=Context(), language="en", assistant=assistant, device_id=None)
    api = await llm.async_get_api(hass, DOMAIN, ctx)
    # Not api.async_call_tool: it imports conversation, whose requirements CI's pytest job lacks.
    (found,) = (t for t in api.tools if t.name == tool)
    return await found.async_call(hass, llm.ToolInput(tool, args), ctx)


async def test_every_tool_has_a_schema_the_providers_take(hass, ai):
    ctx = llm.LLMContext(platform="test", context=None, language="en", assistant="conversation", device_id=None)
    api = await llm.async_get_api(hass, DOMAIN, ctx)
    names = {t.name: to_openapi(t.parameters, custom_serializer=api.custom_serializer) for t in api.tools}
    assert set(names) == {
        "list_panels",
        "list_entities",
        "get_screen",
        "guide",
        "render_document",
        "apply_screen",
        "revert_screen",
    }
    # Anthropic's agent drops a top-level allOf/anyOf/oneOf: what is left must still name every field.
    for tool in ("render_document", "apply_screen"):  # one schema: a render takes what an apply takes
        assert names[tool]["required"] == ["panel"]
        assert {"document", "spec", "bindings", "actions", "state"} <= set(names[tool]["properties"])
    assert "apply_screen" in api.api_prompt and "![screen](image_url)" in api.api_prompt
    # HA-116: it drew one toggle for "open, stop and close" and said the three were there
    assert "Asked for such buttons, write a document, and name only controls the screen has." in api.api_prompt


async def test_list_panels(hass, ai):
    area = ar.async_get(hass).async_create("Kitchen")
    dr.async_get(hass).async_update_device(ai.runtime_data.device_id, area_id=area.id)
    fire(hass, "up/status", "online")
    (panel,) = (await call(hass, "list_panels"))["panels"]
    assert panel == {
        "id": "disp-b2",
        "name": "Kitchen panel",
        "room": "Kitchen",
        "display": {"w": 480, "h": 320, "dpi": 165, "shape": "rect"},
        "widget_budget": 200,
        "online": True,
    }


async def test_list_entities_only_exposed(hass, ai):
    listed = {e["entity_id"] for e in (await call(hass, "list_entities"))["entities"]}
    assert "light.kitchen" in listed and "sensor.outside" in listed
    assert "switch.hidden" not in listed
    assert [e["entity_id"] for e in (await call(hass, "list_entities", domain="light"))["entities"]] == [
        "light.kitchen"
    ]
    assert (await call(hass, "list_entities", assistant=None))["entities"] == []
    hass.states.async_set("light.kitchen", "on", {"friendly_name": "Kitchen", "brightness": 128, "icon": "mdi:x"})
    (light,) = (await call(hass, "list_entities", domain="light"))["entities"]
    assert light["attributes"] == ["brightness"]  # what a document may bind, not what only names it
    assert "Expose" in (await call(hass, "list_entities"))["hint"]
    hass.states.async_set("light.kitchen", "on", {"percentage": 50, "percentage_step": 25.0})
    (stepped,) = (await call(hass, "list_entities", domain="light"))["entities"]
    assert stepped["percentage_step"] == 25.0  # HA-116: a button per speed needs to know the speeds


async def test_get_screen(hass, ai):
    assert (await call(hass, "get_screen", panel="disp-b2")) == {"screen": None}
    await ai.runtime_data.async_show(DOC, {"t": "sensor.outside"})
    screen = (await call(hass, "get_screen", panel="disp-b2"))["screen"]
    assert screen["document"] == DOC and screen["bindings"] == {"t": "sensor.outside"}
    with pytest.raises(HomeAssistantError, match="list_panels"):
        await call(hass, "get_screen", panel="nope")


async def test_a_spec_screen_is_edited_as_its_spec(hass, ai, mqtt_mock):
    """Its compiled document reads templates apply_screen refuses: an edit of that would lose what they show."""
    spec = {"title": "Kitchen", "tiles": [{"entity": "light.kitchen", "size": "2x1"}]}
    await _applied(hass, spec=spec)
    screen = (await call(hass, "get_screen", panel="disp-b2"))["screen"]
    assert screen["spec"]["tiles"] == spec["tiles"] and "document" not in screen


async def test_render_checks_locally_without_a_server(hass, ai):
    out = await call(hass, "render_document", panel="disp-b2", document=DOC)
    assert out["ok"] and out["renders"] == [] and "LumiLang MCP" in out["note"]
    bad = await call(hass, "render_document", panel="disp-b2", document={**DOC, "root": {"type": "bogus"}})
    assert not bad["ok"] and "unknown node type" in bad["diagnostics"][0]["message"]
    many = {**DOC, "root": {"type": "col", "children": [{"type": "spacer"}] * 250}}
    assert (
        "this panel takes 200"
        in (await call(hass, "render_document", panel="disp-b2", document=many))["diagnostics"][0]["message"]
    )
    one = await call(hass, "render_document", panel="disp-b2", spec={"tiles": ["light.kitchen"]})
    assert one["ok"] and one["pages"] == 1
    many_tiles = {"tiles": [{"entity": "light.kitchen", "size": "2x2"}] * 4}
    assert (await call(hass, "render_document", panel="disp-b2", spec=many_tiles))["pages"] == 4
    with pytest.raises(HomeAssistantError, match="document"):
        await call(hass, "render_document", panel="disp-b2")


def _mcp_reply(result: dict, sse: bool = True) -> str:
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "result": result})
    return f"event: message\ndata: {body}\n\n" if sse else body


PNG = b"\x89PNG\r\n\x1a\n" + b"render"
WARNING = {"severity": "warning", "message": "style 'tile' is used only by the component tile", "code": "x"}
ERROR = {"severity": "error", "message": "`states` is not a property", "pointer": "/root", "range": [0, 1]}


def _rendered(diagnostics: list, png: bytes = PNG) -> dict:
    blob = {"uri": "lumilang://render/480x320/x.png", "mimeType": "image/png", "blob": base64.b64encode(png).decode()}
    found = {"ok": True, "diagnostics": diagnostics, "renders": [{"board": "480x320", "uri": blob["uri"]}]}
    return {
        "content": [{"type": "text", "text": "{}"}, {"type": "resource", "resource": blob}],
        "structuredContent": found,
    }


async def test_render_on_the_mcp_server_links_an_image_the_chat_shows(hass, ai, aioclient_mock, hass_client_no_auth):
    await hass.data[SETTINGS].async_set(**{CONF_LUMILANG_MCP: MCP})
    aioclient_mock.post(MCP, text=_mcp_reply(_rendered([WARNING])))
    out = await call(hass, "render_document", panel="disp-b2", document=DOC, bindings={"t": "sensor.outside"})
    (_, _, sent, headers) = aioclient_mock.mock_calls[-1]
    assert sent["method"] == "tools/call" and "text/event-stream" in headers["Accept"]
    # The live value of what it binds, so the render shows the home as it is.
    assert sent["params"] == {
        "name": "render",
        "arguments": {"document": DOC, "state": {"t": 12.5}, "boards": ["480x320"]},
    }
    assert out["ok"] and out["diagnostics"] == [{"severity": "warning", "message": WARNING["message"]}]
    (render,) = out["renders"]
    assert render["board"] == "480x320" and "lumilang://" not in json.dumps(out)
    client = await hass_client_no_auth()  # an <img> in the chat sends no HA login: the link is the credential
    got = await client.get(render["image_url"])
    assert got.status == 200 and got.content_type == "image/png" and await got.read() == PNG
    assert (await client.get(render["image_url"].replace(".png", "x.png"))).status == 404


async def test_a_server_that_asks_for_a_sign_in_is_used_without_an_account(hass, ai, aioclient_mock):
    await hass.data[SETTINGS].async_set(**{CONF_LUMILANG_MCP: MCP})
    aioclient_mock.post(MCP, status=401)
    aioclient_mock.post(f"{MCP}/anonymous", text=_mcp_reply({"structuredContent": {"text": "t", "topics": []}}))
    assert (await call(hass, "guide"))["text"] == "t"
    assert [str(call[1]) for call in aioclient_mock.mock_calls] == [MCP, f"{MCP}/anonymous"]


async def test_a_spec_render_reads_current_lumilang_and_hides_the_compilers_warnings(hass, ai, aioclient_mock):
    await hass.data[SETTINGS].async_set(**{CONF_LUMILANG_MCP: MCP})
    aioclient_mock.post(MCP, text=_mcp_reply(_rendered([WARNING, ERROR]), sse=False))
    out = await call(hass, "render_document", panel="disp-b2", spec={"tiles": ["light.kitchen"]}, state={"a": 1})
    assert out["diagnostics"] == [{"severity": "error", "message": ERROR["message"], "pointer": "/root"}]
    args = aioclient_mock.mock_calls[-1][2]["params"]["arguments"]
    assert args["boards"] == ["480x320"] and args["state"]["a"] == 1 and args["document"]["lumilang"] == 1
    assert '"states"' not in json.dumps(args["document"])  # the panel announced no `while`; the checker reads it


async def test_render_refuses_what_is_not_exposed(hass, ai, aioclient_mock):
    await hass.data[SETTINGS].async_set(**{CONF_LUMILANG_MCP: MCP})
    with pytest.raises(HomeAssistantError, match=r"switch\.hidden"):
        await call(hass, "render_document", panel="disp-b2", document=DOC, bindings={"t": "switch.hidden"})
    with pytest.raises(HomeAssistantError, match=r"switch\.hidden"):
        await call(hass, "render_document", panel="disp-b2", spec={"tiles": ["switch.hidden"]})
    assert not aioclient_mock.mock_calls


async def test_renders_are_kept_a_while(hass, ai, freezer):
    from custom_components.lumilang.ai import RENDER_SECONDS, RENDERS_KEPT, Renders

    renders = Renders()
    first = renders.add(PNG).rsplit("/", 1)[1].removesuffix(".png")
    assert renders.get(first) == PNG
    freezer.tick(RENDER_SECONDS + 1)
    assert renders.get(first) is None
    links = [renders.add(PNG).rsplit("/", 1)[1].removesuffix(".png") for _ in range(RENDERS_KEPT + 1)]
    assert renders.get(links[0]) is None and renders.get(links[-1]) == PNG


async def test_the_guide_is_lumilang_mcps(hass, ai, aioclient_mock):
    assert "spec" in (await call(hass, "guide"))["note"]
    await hass.data[SETTINGS].async_set(**{CONF_LUMILANG_MCP: MCP})
    guide = {"version": "1", "hash": "h", "text": "# LumiLang", "topics": ["paint"], "tokens": 9}
    aioclient_mock.post(MCP, text=_mcp_reply({"structuredContent": guide}))
    assert await call(hass, "guide") == {"text": "# LumiLang", "topics": ["paint"]}
    sent = aioclient_mock.mock_calls[-1][2]["params"]
    assert sent["name"] == "guide" and len(sent["arguments"]["topics"]) == 8  # the most one call takes
    await call(hass, "guide", topics=["ex-knob"])
    assert aioclient_mock.mock_calls[-1][2]["params"]["arguments"] == {"topics": ["ex-knob"]}


async def test_mcp_errors_reach_the_model(hass, ai, aioclient_mock):
    await hass.data[SETTINGS].async_set(**{CONF_LUMILANG_MCP: MCP})
    aioclient_mock.post(MCP, text=_mcp_reply({"content": [{"type": "text", "text": "bad board"}], "isError": True}))
    with pytest.raises(HomeAssistantError, match="bad board"):
        await call(hass, "render_document", panel="disp-b2", document=DOC)
    aioclient_mock.clear_requests()
    aioclient_mock.post(MCP, status=502)
    with pytest.raises(HomeAssistantError, match=r"lumilang-mcp\.test"):
        await call(hass, "render_document", panel="disp-b2", document=DOC)


async def _applied(hass, tool: str = "apply_screen", **args) -> dict:
    return await call(hass, tool, panel="disp-b2", **args)


async def test_apply_a_spec_and_a_document(hass, ai, mqtt_mock):
    out = await _applied(hass, spec={"title": "Kitchen", "tiles": ["light.kitchen", "sensor.outside"]})
    assert out == {"report": {"t": "built", "id": "ha_kitchen", "nodes": 2}}
    assert json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0])["id"] == "ha_kitchen"
    await _applied(hass, document=LAMP, actions=TOGGLE)
    assert ai.runtime_data.screen["document"] == LAMP and ai.runtime_data.screen["actions"] == TOGGLE


@pytest.mark.parametrize(
    ("args", "why"),
    [
        ({"spec": {"tiles": ["switch.hidden"]}}, "not exposed"),
        ({"document": DOC, "bindings": {"t": "switch.hidden"}}, "not exposed"),
        ({"document": DOC, "bindings": {"t": "{{ states('switch.hidden') }}"}}, "not a template"),
        (
            {
                "document": LAMP,
                "actions": {"lamp": [{"action": "switch.turn_on", "target": {"entity_id": "switch.hidden"}}]},
            },
            "not exposed",
        ),
        (
            {
                "document": LAMP,
                "actions": {"lamp": [{"action": "lock.unlock", "target": {"entity_id": "light.kitchen"}}]},
            },
            "lock entities only",
        ),
        ({"document": LAMP, "actions": {"lamp": [{"action": "shell_command.x"}]}}, "each step"),
        ({"document": LAMP, "actions": {"lamp": [{"delay": 1}]}}, "each step"),
        (
            {
                "document": LAMP,
                "actions": {"lamp": [{"action": "homeassistant.turn_on", "target": {"entity_id": "{{ x }}"}}]},
            },
            "Entity ID",
        ),
        (
            {"document": LAMP, "actions": {"lamp": [{**TOGGLE["lamp"][0], "data": {"x": ["{{ states('a.b') }}"]}}]}},
            "value",
        ),
        (
            {
                "spec": {
                    "tiles": [
                        {
                            "entity": "light.kitchen",
                            "tap": [{"action": "script.turn_on", "target": {"entity_id": "script.x"}}],
                        }
                    ]
                }
            },
            "not exposed",
        ),
    ],
)
async def test_apply_refuses_what_is_not_exposed(hass, ai, mqtt_mock, args, why):
    with pytest.raises((HomeAssistantError, vol.Invalid), match=why):
        await call(hass, "apply_screen", panel="disp-b2", **args)
    assert not published(mqtt_mock, "dn/lumilang/doc")


@pytest.mark.parametrize("key", ["document", "parts", "screens", "places", "frame", "grouped"])
@pytest.mark.parametrize("tool", ["apply_screen", "render_document"])
async def test_a_spec_from_an_assistant_has_tiles_and_no_saved_document(hass, ai, mqtt_mock, tool, key):
    """What a saved design holds beside its tiles is taken as it is, so it comes from Home Assistant alone."""
    tiles = {"layout": "flow", "tiles": ["light.kitchen"]}
    saved = await documents.async_settled(hass, tiles)
    with pytest.raises(HomeAssistantError, match="has tiles or pages"):
        await call(hass, tool, panel="disp-b2", spec=saved)
    with pytest.raises(HomeAssistantError, match=key):
        await call(hass, tool, panel="disp-b2", spec={**tiles, key: saved.get(key, True)})
    assert not published(mqtt_mock, "dn/lumilang/doc")


async def test_apply_passes_a_value_template(hass, ai):
    step = {
        "action": "light.turn_on",
        "target": {"entity_id": ["light.kitchen"]},
        "data": {"brightness": "{{ value | int(0) }}"},
    }
    out = await _applied(hass, document=LAMP, actions={"lamp": [step]})
    assert out["report"]["t"] == "built"


async def test_one_mcp_server_for_every_panel_set_in_the_settings(hass, ai, hass_storage, panel_ws):
    for answer, want in ((MCP, MCP), ("", None)):
        assert (await panel_ws("settings/set", ai_url=answer))["success"]
        assert CONF_LUMILANG_MCP not in ai.options
        assert hass.data[SETTINGS].data.get(CONF_LUMILANG_MCP) == want
        assert hass_storage[f"{DOMAIN}.settings"]["data"].get(CONF_LUMILANG_MCP) == want


async def test_a_panels_old_mcp_option_moves_to_the_shared_setting(hass, mqtt_mock, announce):
    old = MockConfigEntry(
        domain=DOMAIN,
        unique_id="old",
        data={"panel_id": "old", "transport": "ha_mqtt", "announce": {**announce, "id": "old"}},
        options={CONF_LUMILANG_MCP: MCP, "theme": "ha_light"},
    )
    old.add_to_hass(hass)
    assert await hass.config_entries.async_setup(old.entry_id)
    await hass.async_block_till_done()
    assert old.options == {"theme": "ha_light"}
    assert hass.data[SETTINGS].data[CONF_LUMILANG_MCP] == MCP


async def test_revert_puts_back_what_the_ai_replaced(hass, ai, mqtt_mock):
    panel = ai.runtime_data
    button = "button.kitchen_panel_revert_last_ai_change"
    assert hass.states.get(button).state == "unavailable"
    with pytest.raises(HomeAssistantError, match="no AI change"):
        await call(hass, "revert_screen", panel="disp-b2")

    await panel.async_show(DOC, {"t": "sensor.outside"})
    await _applied(hass, document=LAMP, actions=TOGGLE)
    await _applied(hass, spec={"tiles": ["light.kitchen"]})
    assert hass.states.get(button).state != "unavailable"
    out = await _applied(hass, "revert_screen")
    assert out["report"]["t"] == "built" and panel.screen["document"] == LAMP
    assert hass.states.get(button).state == "unavailable"  # one step: the last change

    await _applied(hass, spec={"tiles": ["light.kitchen"]})
    await hass.services.async_call("button", "press", {"entity_id": button}, blocking=True)
    assert panel.screen["document"] == LAMP
    assert json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0])["id"] == "lamp"


async def test_revert_survives_a_restart_and_can_clear(hass, ai, mqtt_mock):
    await _applied(hass, document=LAMP, actions=TOGGLE)  # nothing was shown before
    assert await hass.config_entries.async_reload(ai.entry_id)
    await hass.async_block_till_done()
    panel = ai.runtime_data
    assert panel.screen["document"] == LAMP and panel.before_ai == {}
    await call(hass, "revert_screen", panel="disp-b2")
    assert panel.screen is None and published(mqtt_mock, "dn/lumilang/doc")[-1][0] == ""


async def test_a_room_screen_leaves_out_what_is_not_exposed(hass, ai, mqtt_mock):
    kitchen = ar.async_get(hass).async_create("Kitchen")
    dr.async_get(hass).async_update_device(ai.runtime_data.device_id, area_id=kitchen.id)
    source = MockConfigEntry(domain="demo")
    source.add_to_hass(hass)
    registry = er.async_get(hass)
    for entity_id, exposed in (("light.pantry", True), ("switch.boiler", False)):
        domain, key = entity_id.split(".")
        registry.async_get_or_create(domain, "demo", key, config_entry=source, suggested_object_id=key)
        registry.async_update_entity(entity_id, area_id=kitchen.id)
        hass.states.async_set(entity_id, "off")
        async_expose_entity(hass, "conversation", entity_id, exposed)

    out = await _applied(hass, spec={"area": "this"})
    assert out["skipped"] == [{"entity_id": "switch.boiler", "why": "not exposed to Assist"}]
    panel = ai.runtime_data
    # It stays left out when the room screen recompiles, e.g. after the room changes.
    for _ in range(2):
        bound = json.dumps(panel.screen["bindings"])
        assert "light.pantry" in bound and "switch.boiler" not in bound
        await panel.async_try_show_spec(panel.screen["spec"], 0)


async def test_the_agents_with_the_api_turned_on_are_named(hass, ai, panel_ws):
    """How a person sees it is on: the settings page and the diagnostics name each agent that offers the tools."""
    from homeassistant.config_entries import ConfigSubentryData

    from custom_components.lumilang.diagnostics import async_get_config_entry_diagnostics

    assert (await panel_ws("settings/get"))["result"]["agents"] == []
    agent = ConfigSubentryData(
        data={"llm_hass_api": ["assist", DOMAIN]}, subentry_type="conversation", title="Claude", unique_id=None
    )
    MockConfigEntry(domain="anthropic", title="Anthropic", subentries_data=[agent]).add_to_hass(hass)
    MockConfigEntry(domain="openai_conversation", title="GPT", options={"llm_hass_api": DOMAIN}).add_to_hass(hass)
    MockConfigEntry(domain="ollama", title="Local", options={"llm_hass_api": ["assist"]}).add_to_hass(hass)
    assert (await panel_ws("settings/get"))["result"]["agents"] == ["Claude", "GPT"]
    diagnostics = await async_get_config_entry_diagnostics(hass, ai)
    assert diagnostics["ai"] == {"agents": ["Claude", "GPT"], "lumilang_mcp": False}


@pytest.mark.parametrize("tiles", [KITCHEN, MIXED])
def test_a_spec_render_declares_what_the_compiler_leaves_to_the_panel(tiles: list[str]) -> None:
    """lumilang-mcp refuses a document reading an undeclared key: a read-only chip's wait is 0 on the panel."""
    from custom_components.lumilang.ai import as_drawn
    from custom_components.lumilang.spec import compile_spec

    screen = compile_spec({"tiles": tiles}, SIZES["480x320"], CTX)
    drawn = as_drawn(screen["document"], screen["state"])
    assert state_keys(screen["document"]) - set(drawn) - set(screen["bindings"]) == set()


def test_a_list_a_tap_fills_is_drawn_empty() -> None:
    from custom_components.lumilang.ai import as_drawn

    bars = {"type": "repeat", "count": 3, "binding": {"v": {"$": "t0.hv"}}, "children": []}
    doc = {"lumilang": 1, "id": "e", "root": {"type": "box", "children": [bars]}}
    assert as_drawn(doc, {"t0.hv": []})["t0.hv"] == [0, 0, 0]
    assert as_drawn(doc, {"t0.hv": [5]})["t0.hv"] == [5]


async def test_the_energy_tiles_sensors_must_be_exposed_too(hass, ai):
    """It reads HA's Energy settings, not the spec: what it would show is checked after the compile."""
    hass.states.async_set("sensor.pv_power", "1200", {"unit_of_measurement": "W", "device_class": "power"})
    manager = type("Manager", (), {"data": {"energy_sources": [{"type": "solar", "stat_rate": "sensor.pv_power"}]}})()
    with (
        patch("custom_components.lumilang.energy.async_get_manager", return_value=manager),
        pytest.raises(HomeAssistantError, match=r"sensor\.pv_power"),
    ):
        await call(hass, "render_document", panel="disp-b2", spec={"tiles": [{"tile": "energy"}]})
    async_expose_entity(hass, "conversation", "sensor.pv_power", True)
    with patch("custom_components.lumilang.energy.async_get_manager", return_value=manager):
        assert (await call(hass, "render_document", panel="disp-b2", spec={"tiles": [{"tile": "energy"}]}))["ok"]


async def test_a_dead_button_is_named_to_the_ai_that_drew_it(hass, ai, mqtt_mock):
    """HA-12: a verb without its action does nothing; the AI hears which when it checks and when it applies."""
    hass.services.async_register("light", "toggle", lambda call: None)
    two = {
        **LAMP,
        "root": {"type": "col", "children": [LAMP["root"], {**LAMP["root"], "id": "b2", "on": {"tap": "blinds.up"}}]},
    }
    for args, dead in (({"document": two, "actions": TOGGLE}, ["blinds.up"]), ({"document": LAMP}, ["lamp"])):
        out = await call(hass, "render_document", panel="disp-b2", **args)
        assert out["ok"] and [d["message"].partition(":")[0] for d in out["diagnostics"]] == dead
        applied = await call(hass, "apply_screen", panel="disp-b2", **args)
        assert [d.partition(":")[0] for d in applied["dead_controls"]] == dead and "tell the person" in applied["hint"]
    whole = {"panel": "disp-b2", "document": LAMP, "actions": TOGGLE}
    assert "dead_controls" not in await call(hass, "apply_screen", **whole)


@pytest.mark.parametrize("tile", [False, True])
async def test_an_action_home_assistant_lacks_is_refused_with_the_ones_it_has(hass, ai, mqtt_mock, tile):
    hass.services.async_register("light", "toggle", lambda call: None)
    steps = [{"action": "light.dance", "target": {"entity_id": "light.kitchen"}}]
    screen = (
        {"spec": {"tiles": [{"entity": "light.kitchen", "tap": steps}]}}
        if tile
        else {"document": LAMP, "actions": {"lamp": steps}}
    )
    said = (await call(hass, "render_document", panel="disp-b2", **screen))["diagnostics"][0]
    assert said["severity"] == "error" and "no action light.dance; light has: " in said["message"]
    with pytest.raises(HomeAssistantError, match=r"no action light\.dance"):
        await call(hass, "apply_screen", panel="disp-b2", **screen)
