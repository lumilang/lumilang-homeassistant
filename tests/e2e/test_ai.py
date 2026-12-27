"""Use your own AI: a conversation agent (harness/config's stub) designs, checks and applies a screen with the tools."""

from __future__ import annotations

import json
import os
from urllib.request import urlopen

import pytest

from .fixtures import PANEL, wait_for

DOC = {
    "lumilang": 1,
    "id": "ai_coffee",
    "root": {
        "type": "col",
        "children": [
            {"type": "label", "text": "{coffee}"},
            {"type": "button", "id": "brew", "text": "Coffee", "on": {"tap": "brew"}},
        ],
    },
}
AGENT = "conversation.stub_agent"
REVERT = "button.e2e_panel_revert_last_ai_change"
NOTE = {"lumilang": 1, "id": "ai_note", "root": {"type": "label", "text": "Hello"}}
BREW = {"brew": [{"action": "switch.toggle", "target": {"entity_id": "switch.coffee"}}]}


def _ask(ha, agent: str, *calls: tuple[str, dict]) -> list[dict]:
    text = json.dumps([{"tool": tool, "args": args} for tool, args in calls])
    reply = ha.ws(type="conversation/process", text=text, agent_id=agent, language="en")
    return json.loads(reply["response"]["speech"]["plain"]["speech"])


@pytest.fixture(scope="module")
def agent(ha) -> str:
    ha.flow("", {"handler": "e2e_agent"})
    return wait_for(lambda: ha.state(AGENT)["entity_id"], "the stub agent's entity")


def _expose(ha, entity_id: str, exposed: bool) -> None:
    ha.ws(
        type="homeassistant/expose_entity", assistants=["conversation"], entity_ids=[entity_id], should_expose=exposed
    )


def _set_mcp(ha, panel, url: str | None) -> None:
    """The LumiLang MCP server, set in this panel's options, for every panel."""
    step = ha.rest("POST", "/api/config/config_entries/options/flow", {"handler": panel.entry_id})
    step = ha.rest("POST", f"/api/config/config_entries/options/flow/{step['flow_id']}", {"next_step_id": "ai"})
    answer = {"lumilang_mcp_url": url} if url else {}
    assert (
        ha.rest("POST", f"/api/config/config_entries/options/flow/{step['flow_id']}", answer)["type"] == "create_entry"
    )


def test_an_agent_designs_checks_and_applies_a_screen(ha, panel, agent):
    _expose(ha, "switch.coffee", True)
    _expose(ha, "lock.door", False)

    panels, entities, checked, dead, rendered = _ask(
        ha,
        agent,
        ("list_panels", {}),
        ("list_entities", {}),
        ("render_document", {"panel": PANEL, "document": DOC, "actions": BREW}),
        ("render_document", {"panel": PANEL, "document": DOC}),
        ("render_document", {"panel": PANEL, "spec": {"tiles": ["switch.coffee"]}}),
    )
    ours = next(p for p in panels["panels"] if p["id"] == PANEL)
    assert ours["display"] == {"w": 800, "h": 480, "dpi": 133, "shape": "rect"}
    listed = {e["entity_id"] for e in entities["entities"]}
    assert "switch.coffee" in listed and "lock.door" not in listed
    assert checked["ok"] and checked["checked_by"] == "LumiLang" and checked["diagnostics"] == []
    assert dead["ok"] and [d["message"].split(":")[0] for d in dead["diagnostics"]] == ["brew"]
    assert rendered["ok"] and rendered["renders"] == []

    (refused,) = _ask(ha, agent, ("apply_screen", {"panel": PANEL, "spec": {"tiles": ["lock.door"]}}))
    assert "lock.door" in refused["error_text"]

    before = ha.state("switch.coffee")["state"]
    args = {"panel": PANEL, "document": DOC, "bindings": {"coffee": "switch.coffee"}, "actions": BREW}
    applied, screen = _ask(ha, agent, ("apply_screen", args), ("get_screen", {"panel": PANEL}))
    assert applied["report"]["t"] == "built", applied
    assert panel.doc["id"] == "ai_coffee" and panel.state["coffee"] == before
    assert screen["screen"]["document"] == DOC and screen["screen"]["actions"] == BREW

    panel.command("tap brew")
    after = {"on": "off", "off": "on"}[before]
    try:
        wait_for(lambda: ha.state("switch.coffee")["state"] == after, "the AI's button toggling the switch")
        wait_for(lambda: panel.state.get("coffee") == after, "the switch's new state on the glass")
    finally:
        ha.call(f"switch.turn_{before}", entity_id="switch.coffee")  # test_panel's taps expect it as it was


def test_revert_puts_back_what_the_agent_replaced(ha, panel, agent):
    assert panel.show("before", "input_boolean.hall")["t"] == "built"
    for undo in ("tool", "button"):
        (applied,) = _ask(ha, agent, ("apply_screen", {"panel": PANEL, "document": NOTE}))
        assert applied["report"]["t"] == "built", applied
        # The listener is a second MQTT client: its copy of the doc may land after the panel's report reached HA.
        wait_for(lambda: panel.doc.get("id") == "ai_note", "the agent's screen on the listener")
        wait_for(lambda: ha.state(REVERT)["state"] != "unavailable", "the revert button offered")
        if undo == "tool":
            (reverted,) = _ask(ha, agent, ("revert_screen", {"panel": PANEL}))
            assert reverted["report"]["t"] == "built", reverted
        else:
            ha.call("button.press", entity_id=REVERT)
        wait_for(lambda: panel.doc.get("id") == "ha_before", f"the screen before, back by the {undo}")
        wait_for(lambda: ha.state(REVERT)["state"] == "unavailable", "the revert button spent")


def test_a_room_screen_leaves_out_what_is_not_exposed(ha, panel, agent):
    area = ha.ws(type="config/area_registry/create", name="AI room")["area_id"]
    try:
        for entity_id, exposed in (("light.kitchen", True), ("switch.coffee", False)):
            ha.ws(type="config/entity_registry/update", entity_id=entity_id, area_id=area)
            _expose(ha, entity_id, exposed)
        (applied,) = _ask(ha, agent, ("apply_screen", {"panel": PANEL, "spec": {"area": area}}))
        assert applied["report"]["t"] == "built", applied
        assert applied["skipped"] == [{"entity_id": "switch.coffee", "why": "not exposed to Assist"}]
        shown = json.dumps(panel.doc)
        assert "Kitchen" in shown and "Coffee" not in shown
    finally:
        # Off the room first: its registry updates would recompile a room screen under the next test.
        panel.show("after", "input_boolean.hall")
        ha.ws(type="config/area_registry/delete", area_id=area)
        _expose(ha, "switch.coffee", True)


def test_the_mcp_server_is_one_setting_the_tools_use(ha, panel, agent):
    _set_mcp(ha, panel, "http://127.0.0.1:9/mcp")
    try:
        (failed,) = _ask(ha, agent, ("render_document", {"panel": PANEL, "document": NOTE}))
        assert "127.0.0.1:9" in failed["error_text"], failed
    finally:
        _set_mcp(ha, panel, None)
    (checked,) = _ask(ha, agent, ("render_document", {"panel": PANEL, "document": NOTE}))
    assert checked["checked_by"] == "LumiLang"


@pytest.mark.skipif(not os.environ.get("E2E_LUMILANG_MCP"), reason="needs a LumiLang MCP server at $E2E_LUMILANG_MCP")
def test_a_lumilang_mcp_server_checks_and_renders(ha, panel, agent):
    _set_mcp(ha, panel, os.environ["E2E_LUMILANG_MCP"])
    try:
        (rendered,) = _ask(ha, agent, ("render_document", {"panel": PANEL, "document": DOC, "state": {"coffee": "on"}}))
        assert rendered["checked_by"] == "lumilang-mcp" and rendered["ok"], rendered
        (render,) = rendered["renders"]
        assert render["board"] == "800x480"
        with urlopen(ha.url + render["image_url"], timeout=30) as png:  # no login: the link is the credential
            assert png.read(8) == b"\x89PNG\r\n\x1a\n"
    finally:
        _set_mcp(ha, panel, None)
