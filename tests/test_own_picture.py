"""HA-82: a picture that names a camera and not the camera's picture shows it, whichever way the design came in."""

# ruff: noqa: F811

from __future__ import annotations

import json

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.exceptions import HomeAssistantError
import pytest

from custom_components.lumilang import relay_protocol as proto
from custom_components.lumilang.assistant_document import refusal
from custom_components.lumilang.bindings import short_name
from custom_components.lumilang.controls import KEY_LEN
from custom_components.lumilang.files import FILES
from custom_components.lumilang.lumilang import parse_document
from custom_components.lumilang.messages import async_reason
from custom_components.lumilang.spec import SPEC_SCHEMA

from .test_ai import ai, call as ask_ai  # noqa: F401
from .test_assist import call
from .test_assistant_document import page, picture
from .test_claim import C
from .test_relay import SHOT, cloud, make, ws  # noqa: F401
from .test_screen_edit import client, op, screen, ws as edit  # noqa: F401

CLAIMED = 'claim:\n  source: link\n  at: "2026-01-01T00:00:00"\n  actions: design\n  controls: {}\n'
CAMERA = "camera.3d_drucker"  # a digit after the dot, as Home Assistant names a "3D Drucker"
LONG = "camera.werkstatt_3d_drucker_kamera_oben"
KEY = f"{CAMERA}.entity_picture"
SHORT_KEY = f"{short_name(LONG)}.entity_picture"


def src(document: dict) -> object:
    return document["root"]["children"][0]["src"]


@pytest.fixture
def cameras(hass):
    for entity_id in (CAMERA, LONG):
        hass.states.async_set(entity_id, "idle", {"entity_picture": f"/api/camera_proxy/{entity_id}?token=abc"})
    hass.states.async_set("sensor.layer", "7")


@pytest.mark.parametrize(
    ("written", "read"),
    [
        (f"{{{CAMERA}}}", KEY),
        (f"{{ {CAMERA} }}", KEY),
        (CAMERA, KEY),
        ({"$": CAMERA}, KEY),
        (f"{{{LONG}}}", SHORT_KEY),
        (f"{{{short_name(LONG)}}}", SHORT_KEY),
        ("{image.tuer}", "image.tuer.entity_picture"),
        ("{media_player.tv}", "media_player.tv.entity_picture"),
    ],
)
def test_the_entity_alone_is_its_picture(written, read):  # @req HA-82
    document = parse_document(page(picture(written)))
    assert src(document) == f"{{{read}}}" and len(read) <= KEY_LEN
    assert parse_document(document) == document  # read again: the same
    assert src(parse_document(json.dumps(page(picture(written))))) == f"{{{read}}}"


@pytest.mark.parametrize("written", ["{sensor.layer}", "{person.ann}", "mdi:camera", "{camera.a}{camera.b}", "{cam}"])
def test_nothing_else_is_read_as_a_picture(written):  # @req HA-82
    assert src(parse_document(page(picture(written)))) == written


def test_a_name_something_else_fills_stays_that():  # @req HA-82
    own = page(picture("{image.now}"))
    assert src(parse_document(own, {"image.now": {"camera": CAMERA}})) == "{image.now}"
    assert src(parse_document(own, None, {"image.now": "mdi:door"})) == "{image.now}"
    tap = {"type": "button", "id": "b", "text": "x", "on": {"tap": {"set": {"image.now": "mdi:door"}}}}
    assert src(parse_document(page(picture("{image.now}"), tap))) == "{image.now}"
    rows = {"type": "repeat", "each": {"$": "l"}, "as": "image", "children": [picture("{image.now}")]}
    assert parse_document(page(rows))["root"]["children"][0]["children"][0]["src"] == "{image.now}"
    # The entity's own state is a word: a binding to it does not make it a picture.
    assert src(parse_document(own, {"image.now": "image.now"})) == "{image.now.entity_picture}"


def test_the_judgement_itself_still_refuses_a_state():  # @req HA-82
    assert refusal(page(picture(f"{{{CAMERA}}}")))
    assert refusal(parse_document(page(picture(f"https://evil.example/?{{{CAMERA}}}"))))


def test_a_drawn_tile_gets_the_binding_too():  # @req HA-82
    def tile(**more):
        spec = {"tiles": [{"tile": "lumilang", "node": picture(f"{{{LONG}}}"), **more}]}
        return SPEC_SCHEMA(SPEC_SCHEMA(spec))["tiles"][0]

    got = tile()
    assert got["node"]["src"] == f"{{{SHORT_KEY}}}" and got["bindings"] == {SHORT_KEY: f"{LONG}.entity_picture"}
    assert tile(bindings={LONG: {"camera": LONG}})["node"]["src"] == f"{{{LONG}}}"


@pytest.mark.parametrize(("camera", "key"), [(CAMERA, KEY), (LONG, SHORT_KEY)])
async def test_a_design_of_the_own_ai_over_mcp_shows_it(ws, hass, cloud, cameras, panel_entry, camera, key):
    """Tried, previewed and kept; the kept screen binds the real camera."""  # @req HA-82
    link = (await make(ws, consent={"domains": ["camera"]}))["link_id"]
    got = await cloud.ask(
        proto.HISTORY_ADD, link_id=link, document=page(picture(f"{{{camera}}}")), renderings=SHOT, state={camera: "x"}
    )
    assert got["result"]["findings"] == []
    entry = got["result"]["entry_id"]
    assert (await call(ws, type="lumilang/assist/preview", entry_id=entry, panel_id="disp-b2"))["success"]
    await hass.async_block_till_done()
    assert src(hass.data["lumilang_previews"]["disp-b2"].written) == f"{{{key}}}"
    hass.data["lumilang_previews"]["disp-b2"].async_end("closed")
    await hass.async_block_till_done()
    review = (await call(ws, type=f"{C}/review", entry_id=entry))["result"]
    made = await call(ws, type=f"{C}/apply", claim_id=review["claim_id"], mode="new", name="Printer")
    assert made["success"], made
    await hass.data[FILES].async_poll()
    kept = hass.data[FILES].screens["printer.lumi.json"]
    assert src(kept.document) == f"{{{key}}}"
    bound = kept.sidecar["bindings"][key]
    assert (bound["entity_id"], bound["attribute"]) == (camera, "entity_picture")


@pytest.mark.parametrize(("camera", "key"), [(CAMERA, KEY), (LONG, SHORT_KEY)])
async def test_the_ai_of_home_assistant_puts_it_on_a_panel(hass, ai, cameras, camera, key):  # @req HA-82
    design = {"document": page(picture(f"{{{camera}}}"))}
    with pytest.raises(HomeAssistantError, match="not exposed"):
        await ask_ai(hass, "apply_screen", panel="disp-b2", **design)
    async_expose_entity(hass, "conversation", camera, True)
    await ask_ai(hass, "apply_screen", panel="disp-b2", **design)
    shown = ai.runtime_data.screen
    assert src(shown["document"]) == f"{{{key}}}" and shown["bindings"] == {key: f"{camera}.entity_picture"}


async def test_an_unshared_camera_is_not_told_by_its_short_name(hass, ai, cameras):  # @req HA-82
    for name in (LONG, "camera.nowhere_to_be_found_in_this_house"):
        with pytest.raises(HomeAssistantError, match="not exposed") as err:
            await ask_ai(hass, "apply_screen", panel="disp-b2", document=page(picture(f"{{{short_name(name)}}}")))
        assert "camera." not in str(err.value)


async def test_the_code_editor_takes_it_and_binds_it(hass, client, cameras):  # @req HA-82
    before = page({"type": "label", "text": "Drucker"})
    await screen(hass, json.dumps(before), CLAIMED)
    opened = (await edit(client, "edit", file="hall.lumi.json"))["result"]
    draft = {"text": json.dumps(page(picture(f"{{{CAMERA}}}"))), "added": {"values": {}, "controls": {}}}
    seen = (await edit(client, "edit", file="hall.lumi.json", **draft))["result"]
    assert seen["problem"] is None and src(seen["document"]) == f"{{{KEY}}}"
    saved = await edit(client, "edit_save", file="hall.lumi.json", base=opened["base"], **draft)
    assert saved["success"], saved
    await hass.data[FILES].async_poll()
    assert hass.data[FILES].screens["hall.lumi.json"].sidecar["bindings"] == {KEY: f"{CAMERA}.entity_picture"}


async def test_an_unknown_camera_is_named(ws, hass, cloud, cameras):  # @req HA-82
    link = (await make(ws, consent={"domains": ["camera"]}))["link_id"]
    design = page(picture("{camera.3d_scanner}"))
    got = await cloud.ask(proto.HISTORY_ADD, link_id=link, document=design, renderings=SHOT)
    assert [(f["id"], f["message"]) for f in got["result"]["findings"]] == [
        ("unknown_entity", "camera.3d_scanner: no such entity")
    ]


async def test_what_is_still_refused_says_which_and_what_to_do(ws, hass, cloud, cameras):  # @req HA-82
    link = (await make(ws, consent={"domains": ["camera", "sensor"]}))["link_id"]
    got = await cloud.ask(proto.HISTORY_ADD, link_id=link, document=page(picture("{sensor.layer}")), renderings=SHOT)
    answer = await call(ws, type="lumilang/assist/preview", entry_id=got["result"]["entry_id"], panel_id="disp-b2")
    error = answer["error"]
    assert error["translation_key"] == "picture_no_picture"
    assert error["translation_placeholders"]["part"] == "sensor.layer"
    assert "outside the house" not in error["message"]
    hass.config.language = "de"
    why = refusal(page(picture("{sensor.layer}")))
    assert (await async_reason(hass, why)).startswith("sensor.layer ist kein Bild")
    why = refusal(page(picture("https://evil.example/?{sensor.layer}")))
    assert "außerhalb deines Zuhauses" in await async_reason(hass, why)
