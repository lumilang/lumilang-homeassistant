"""HA-150: a person edits a screen they imported. Only the parts they touch change, an added device gets its value and
its allowed button as Connect keeps them, what a save replaces can be put back, and what the screen may do stays as it
was agreed."""  # @req HA-150

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from homeassistant.setup import async_setup_component
from homeassistant.util.yaml import parse_yaml
import pytest

from custom_components.lumilang import screen_edit, screen_text
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.files import FILES, SCREENS_DIR
from custom_components.lumilang.lumilang import parse_document
from custom_components.lumilang.write_out import async_write_out

# Written by hand: a key the editor does not know, a note, uneven spacing and a clock.
TEXT = """{
    "lumilang": 1,  "id": "hall",
    "x_mine": {"keep":   [1.50, "me"]},
    "root": {"type": "col", "children": [
        {"type": "label", "id": "time", "text": "{g.time.hour}:{g.time.minute}", "x_note": "mine"},
        {"type": "label", "text": "Lamp {lamp}"},
        {"type": "button",   "id": "go", "text": "Lamp", "on": {"tap": "lamp.go"}}
    ]}
}
"""
XML = """<lumilang version="1" id="hall">
  <!-- mine -->
  <col width="fill">
    <label id="time" text="{g.time.hour}"/>
    <label>Lamp {lamp}</label>
  </col>
</lumilang>
"""


def test_a_windows_file_keeps_its_line_ends_and_a_commented_text_is_left_alone():
    for source, path in ((TEXT, "r/1"), (XML, "r/1")):
        source = source.replace("\n", "\r\n")
        for out in (screen_text.remove(source, path), screen_text.append(source, "r", {"type": "label", "text": "x"})):
            assert "\r\r" not in out and out.count("\n") == out.count("\r\n")
    noted = XML.replace("<label>Lamp {lamp}</label>", "<label>Lamp <!-- mine --></label>")
    with pytest.raises(screen_text.TextError):
        screen_text.set_text(noted, "r/1", "Yo")


def test_a_listed_need_is_added_and_taken_away_without_rewriting_the_others():
    mine = '{"key": "a",  "x": 1.50}'
    text = '{"_needs": {"ports": [\n  ' + mine + ',\n  {"key": "b"}\n]}}'
    less = screen_text.edit_needs(text, lambda have: [p for p in have if p["key"] != "b"])
    more = screen_text.edit_needs(text, lambda have: [*have, {"key": "c"}])
    assert mine in less and mine in more
    assert [p["key"] for p in json.loads(less)["_needs"]["ports"]] == ["a"]
    assert [p["key"] for p in json.loads(more)["_needs"]["ports"]] == ["a", "b", "c"]


def test_a_change_touches_only_its_part():
    gone = screen_text.remove(TEXT, "r/0")
    assert gone == TEXT.replace(
        '{"type": "label", "id": "time", "text": "{g.time.hour}:{g.time.minute}", "x_note": "mine"},\n        ', ""
    )
    assert screen_text.set_text(TEXT, "r/1", "Light {lamp}") == TEXT.replace('"Lamp {lamp}"', '"Light {lamp}"')
    last = screen_text.remove(TEXT, "r/2")
    assert last == TEXT.replace(
        ',\n        {"type": "button",   "id": "go", "text": "Lamp", "on": {"tap": "lamp.go"}}', ""
    )
    added = screen_text.append(TEXT, "r", {"type": "label", "text": "New"})
    before = added.split(",\n        {\n", 1)[0]
    assert TEXT.startswith(before) and added.endswith(TEXT[len(before) :])
    assert parse_document(added)["root"]["children"][-1] == {"type": "label", "text": "New"}
    only = screen_text.remove('{"lumilang":1,"root":{"type":"col","children":[{"type":"label"}]}}', "r/0")
    assert json.loads(only)["root"]["children"] == []
    assert json.loads(screen_text.append(only, "r", {"type": "label"}))["root"]["children"] == [{"type": "label"}]


def test_xml_keeps_its_comments_and_layout():
    assert screen_text.remove(XML, "r/0") == XML.replace('\n    <label id="time" text="{g.time.hour}"/>', "")
    assert screen_text.set_text(XML, "r/1", "A < B") == XML.replace("Lamp {lamp}", "A &lt; B")
    assert screen_text.set_text(XML, "r/0", 'x "y"') == XML.replace('"{g.time.hour}"', '"x &quot;y&quot;"')
    node = {"type": "button", "id": "n", "text": "N & N", "on": {"tap": "n.toggle"}}
    added = screen_text.append(XML, "r", node)
    assert '\n    <button id="n" on.tap="n.toggle">N &amp; N</button>\n  </col>' in added and "<!-- mine -->" in added
    assert parse_document(added)["root"]["children"][-1] == node
    empty = '<lumilang version="1" id="e"><col/></lumilang>'
    assert parse_document(screen_text.append(empty, "r", {"type": "label", "text": "1"}))["root"]["children"]


@pytest.fixture
def house(hass):
    hass.states.async_set("light.lamp", "on", {"friendly_name": "Lamp"})
    hass.states.async_set("lock.front", "locked", {"friendly_name": "Front door"})
    hass.states.async_set("sensor.outside", "7", {"friendly_name": "Outside", "unit_of_measurement": "°C"})


@pytest.fixture
async def client(hass, panel_entry, hass_ws_client):
    assert await async_setup_component(hass, DOMAIN, {})
    return await hass_ws_client(hass)


def folder(hass) -> Path:
    return Path(hass.config.path(*SCREENS_DIR))


async def screen(hass, text: str = TEXT, sidecar: str | None = None, name: str = "hall.lumi.json") -> None:
    folder(hass).mkdir(parents=True, exist_ok=True)
    (folder(hass) / name).write_text(text, encoding="utf-8")
    if sidecar is not None:
        (folder(hass) / "hall.lumi.yaml").write_text(sidecar, encoding="utf-8")
    await hass.data[FILES].async_poll()


async def ws(client, command: str, **kw) -> dict:
    await client.send_json_auto_id({"type": f"{DOMAIN}/screens/{command}", **kw})
    return await client.receive_json()


async def op(client, draft: dict, **change) -> dict:
    got = await ws(client, "edit", file="hall.lumi.json", text=draft["text"], added=draft["added"], op=change)
    assert got["success"], got
    return got["result"]


async def save(client, draft: dict, base: str) -> dict:
    return await ws(client, "edit_save", file="hall.lumi.json", text=draft["text"], added=draft["added"], base=base)


async def test_devices_are_added_a_part_removed_saved_and_put_back(hass, house, client):
    await screen(hass)
    opened = (await ws(client, "edit", file="hall.lumi.json"))["result"]
    assert opened["text"] == TEXT and opened["versions"] == []
    assert [p["clock"] for p in opened["parts"]] == [False, True, False, False]

    draft = await op(client, opened, op="add", entity_id="light.lamp")
    draft = await op(client, draft, op="add", entity_id="lock.front")
    draft = await op(client, draft, op="add", entity_id="sensor.outside")
    draft = await op(client, draft, op="remove", path="r/0")
    assert draft["added"] == {
        "values": {"lamp_2": "light.lamp", "front": "lock.front", "outside": "sensor.outside"},
        "controls": {"lamp_2_toggle": "light.lamp.toggle", "front_unlock": "lock.front.unlock"},
    }, "a name the screen already uses is not taken again"
    assert draft["state"]["outside"] == 7
    assert (folder(hass) / "hall.lumi.json").read_text() == TEXT, "nothing is written before the save"

    saved = (await save(client, draft, opened["base"]))["result"]
    text = (folder(hass) / "hall.lumi.json").read_text()
    assert '"x_mine": {"keep":   [1.50, "me"]}' in text and "g.time" not in text
    assert "Outside: {outside} °C" in text
    side = parse_yaml((folder(hass) / "hall.lumi.yaml").read_text())
    assert side["bindings"] == {k: {"entity_id": v} for k, v in draft["added"]["values"].items()}
    assert side["connect"]["controls"]["front_unlock"]["control"] == "lock.front.unlock"
    assert side["connect"]["controls"]["front_unlock"]["device"]["entity_id"] == "lock.front"

    assert (await save(client, draft, opened["base"]))["error"]["code"] == "changed"

    [version] = saved["versions"]
    back = (await ws(client, "edit_restore", file="hall.lumi.json", version=version["id"]))["result"]
    assert back["text"] == TEXT and not (folder(hass) / "hall.lumi.yaml").exists()
    assert len(back["versions"]) == 2, "what the restore replaced can be put back too"


async def test_removing_a_part_drops_its_device_and_permission_only(hass, house, client):
    sidecar = """# mine
bindings:
  lamp: light.lamp
  other: "{{ 1 }}"
connect:
  at: "2026-01-01T00:00:00"
  inputs: [lamp]
  controls:
    lamp.go: {control: light.lamp.toggle, device: {entity_id: light.lamp}}
"""
    await screen(hass, sidecar=sidecar)
    opened = (await ws(client, "edit", file="hall.lumi.json"))["result"]
    # A change that leaves every device where it is leaves the sidecar as it was written.
    draft = await op(client, opened, op="remove", path="r/0")
    opened = (await save(client, draft, opened["base"]))["result"]
    assert (folder(hass) / "hall.lumi.yaml").read_text() == sidecar
    draft = await op(client, opened, op="remove", path="r/1")
    opened = (await save(client, draft, opened["base"]))["result"]
    draft = await op(client, opened, op="remove", path="r/0")
    await save(client, draft, opened["base"])
    side = parse_yaml((folder(hass) / "hall.lumi.yaml").read_text())
    assert side["bindings"] == {"other": "{{ 1 }}"}
    assert side["connect"]["controls"] == {} and side["connect"]["inputs"] == []


async def test_a_kept_screen_keeps_what_was_agreed_and_stays_inside_the_house(hass, house, client):
    sidecar = 'claim:\n  source: link\n  at: "2026-01-01T00:00:00"\n  actions: design\n  controls: {}\n'
    await screen(hass, sidecar=sidecar)
    opened = (await ws(client, "edit", file="hall.lumi.json"))["result"]
    outside = opened["text"].replace('"Lamp {lamp}"}', '"Lamp"}, {"type": "image", "src": "https://example.com/x.png"}')
    refused = await save(client, {**opened, "text": outside}, opened["base"])
    assert refused["error"]["code"] == "bad_document"
    draft = await op(client, opened, op="add", entity_id="lock.front")
    assert (await save(client, draft, opened["base"]))["success"]
    side = parse_yaml((folder(hass) / "hall.lumi.yaml").read_text())
    assert side["claim"] == parse_yaml(sidecar)["claim"]


async def test_a_screen_that_lists_its_needs_can_still_be_connected_after_a_change(hass, house, client):
    ports = [
        {"key": "lamp", "domain": "light"},
        {"key": "lamp_go", "direction": "out", "domain": "light", "control": "toggle"},
    ]
    doc = json.loads(TEXT) | {"_needs": {"format": 1, "ports": ports, "x_mine": 1}}
    doc["root"]["children"][2]["on"]["tap"] = "lamp_go"
    await screen(hass, json.dumps(doc, indent=1))
    opened = (await ws(client, "edit", file="hall.lumi.json"))["result"]
    draft = await op(client, opened, op="add", entity_id="light.lamp")
    draft = await op(client, draft, op="remove", path="r/2")
    kept = json.loads(draft["text"])["_needs"]
    assert [p["key"] for p in kept["ports"]] == ["lamp", "lamp_2", "lamp_2_toggle"] and kept["x_mine"] == 1
    assert (await save(client, draft, opened["base"]))["success"]
    sheet = await ws(client, "connect_check", file="hall.lumi.json")
    errors = lambda got: [(f["code"], f["detail"]) for f in got["result"]["findings"] if f["level"] == "error"]  # noqa: E731
    # The one lamp of this home fills the line that was added: for the other it is offered, and the person picks it.
    assert sheet["success"] and errors(sheet) == [("missing_required", "lamp")]
    (lamp,) = [n for n in sheet["result"]["needs"] if n["key"] == "lamp"]
    assert [c["entity_id"] for c in lamp["candidates"]] == ["light.lamp"]
    mapping = sheet["result"]["mapping"]
    mapping = {**mapping, "values": {**mapping["values"], "lamp": "light.lamp"}}
    picked = await ws(client, "connect_check", file="hall.lumi.json", mapping=mapping)
    assert picked["success"] and not errors(picked), picked


async def test_what_cannot_be_edited_says_so_and_changes_nothing(hass, house, client):
    await screen(hass)
    assert (await ws(client, "edit", file="../secrets.yaml"))["error"]["code"] == "not_editable"
    assert (await ws(client, "edit", file="gone.lumi.json"))["error"]["code"] == "no_screen"
    opened = (await ws(client, "edit", file="hall.lumi.json"))["result"]
    broken = await ws(client, "edit", file="hall.lumi.json", text="{", added=opened["added"])
    assert broken["result"]["problem"] and broken["result"]["document"] is None
    assert (await save(client, {**opened, "text": "{"}, opened["base"]))["error"]["code"] == "bad_document"
    assert (folder(hass) / "hall.lumi.json").read_text() == TEXT
    store = (
        "store:\n  item: 00000000-0000-0000-0000-000000000000\n  version: 00000000-0000-0000-0000-000000000000\n"
        f"  sha256: '{'0' * 64}'\n"
    )
    await screen(hass, sidecar=store)
    assert (await ws(client, "edit", file="hall.lumi.json"))["error"]["code"] == "not_editable"


async def test_only_an_admin_edits(hass, house, client, hass_admin_user):
    await screen(hass)
    hass_admin_user.groups = []
    hass_admin_user.invalidate_cache() if hasattr(hass_admin_user, "invalidate_cache") else None
    assert (await ws(client, "edit", file="hall.lumi.json"))["error"]["code"] == "unauthorized"


async def test_of_two_saves_from_one_state_one_is_refused(hass, house, client):
    await screen(hass)
    opened = (await ws(client, "edit", file="hall.lumi.json"))["result"]
    drafts = [await op(client, opened, op="remove", path=path) for path in ("r/0", "r/1")]
    saves = (screen_edit.async_save(hass, "hall.lumi.json", d["text"], opened["base"], d["added"]) for d in drafts)
    outcomes = await asyncio.gather(*saves, return_exceptions=True)
    assert [isinstance(out, screen_edit.EditError) for out in outcomes].count(True) == 1


async def test_a_windows_file_typed_in_the_browser_keeps_its_line_ends(hass, house, client):
    await screen(hass, TEXT.replace("\n", "\r\n"))
    opened = (await ws(client, "edit", file="hall.lumi.json"))["result"]
    typed = {"text": TEXT.replace("Lamp {lamp}", "Light {lamp}"), "added": opened["added"]}
    assert (await save(client, typed, opened["base"]))["success"]
    written = (folder(hass) / "hall.lumi.json").read_bytes()
    assert b"Light" in written and written.count(b"\n") == written.count(b"\r\n")


def test_the_versions_kept_are_bounded(tmp_path):
    (tmp_path / "a.lumi.json").write_text("{}")
    for _ in range(screen_edit.KEPT + 3):
        screen_edit.keep(tmp_path, "a.lumi.json")
    assert len(screen_edit.versions(tmp_path, "a.lumi.json")) == screen_edit.KEPT


async def test_a_large_design_opens_though_keeping_it_indents_it(hass, house, client):
    rows = [{"type": "label", "text": f"Row {n}", "style": {"color": "#ffffff"}} for n in range(2500)]
    document = {"lumilang": 1, "id": "hall", "root": {"type": "col", "children": [{"type": "col", "children": rows}]}}
    text = json.dumps(document, indent=2)
    assert len(json.dumps(document)) < screen_edit.MAX_TEXT < len(text)
    await screen(hass, text)
    opened = (await ws(client, "edit", file="hall.lumi.json"))["result"]
    assert opened["problem"] is None and opened["document"] and len(opened["parts"]) == 2502
    draft = await op(client, opened, op="text", path="r/0/0", text="First")
    saved = await save(client, draft, opened["base"])
    assert saved["success"] and saved["result"]["parts"][2]["text"] == "First"
    more = json.dumps({**document, "x_note": "x" * screen_edit.MAX_TEXT})
    assert "256 KB" in (await ws(client, "edit", file="hall.lumi.json", text=more))["result"]["problem"]


async def test_the_preview_is_of_the_document_a_panel_is_sent(hass, house, client):
    root = {"type": "col", "color": "#ffffff", "children": [{"type": "scale"}]}
    document = {"lumilang": 1, "id": "hall", "root": root}
    await screen(hass, json.dumps(document))
    sent = await async_write_out(hass, parse_document(json.dumps(document)))
    assert sent != document
    assert (await ws(client, "edit", file="hall.lumi.json"))["result"]["document"] == sent
    assert (await ws(client, "connect_check", file="hall.lumi.json"))["result"]["document"] == sent
