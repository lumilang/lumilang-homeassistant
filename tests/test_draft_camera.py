"""A real camera in a screen an AI draws (HA-117): only one it may know, its picture never sent to it."""

import json
from unittest.mock import patch

import pytest

from custom_components.lumilang import draft
from tests.test_draft import Ai, allowed, answer, asking, home, tile_of, ws  # noqa: F401

GLASS = {"w": 800, "h": 480, "dpi": 217}
IMAGE = {"type": "image", "src": "{cam}", "alt": "Printer camera", "fit": "cover", "width": "fill", "height": 200}
CAM = {"cam": {"entity": "camera.printer", "attribute": "picture"}}


@pytest.fixture
def camera(hass, home):  # noqa: F811
    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity

    said = {"friendly_name": "Printer camera", "entity_picture": "/api/camera_proxy/camera.printer?token=s3cret"}
    for e, may in (("camera.printer", True), ("camera.hall", False)):
        hass.states.async_set(e, "idle", said | {"access_token": "s3cret"})
        async_expose_entity(hass, "conversation", e, may)
    return home


def drawn(*children, inputs=CAM):
    return answer(inputs=inputs, controls={}, children=list(children))


def images(node):
    if isinstance(node, dict):
        yield from [node] if node.get("type") == "image" else []
        for v in node.values():
            yield from images(v)
    elif isinstance(node, list):
        for v in node:
            yield from images(v)


@pytest.mark.parametrize("attribute", ["picture", "entity_picture", None])
async def test_a_camera_the_ai_may_know_is_shown_as_its_picture(camera, attribute):
    built = tile_of(
        draft.build(
            camera,
            drawn(IMAGE, inputs={"cam": {"entity": "camera.printer", "attribute": attribute}}),
            allowed(camera),
        )
    )
    bound = built["bindings"]["cam"]
    assert (bound["camera"], bound["height"]) == ("camera.printer", 200)
    assert "pace" not in bound  # as a tile's: as fast as the camera and the panel manage (HA-303)
    (picture,) = images(built["node"])
    assert (picture["src"], picture["fit"]) == ("{cam}", "cover")
    assert picture["hidden"] == "{cam == ''}"  # without a picture its name stands there, never an old or made-up one
    assert "Printer camera" in json.dumps(built["node"]) and "s3cret" not in json.dumps(built)


async def test_a_camera_the_ai_may_not_know_is_refused(camera):
    with pytest.raises(draft.Faults, match=r"there is no entity camera\.hall"):
        draft.build(camera, drawn(IMAGE, inputs={"cam": {"entity": "camera.hall"}}), allowed(camera))


async def test_its_link_is_never_a_text(camera):
    label = {"type": "label", "text": "{cam}"}
    with pytest.raises(draft.Faults, match='only shown as "src"'):
        draft.build(camera, drawn(IMAGE, label), allowed(camera))
    with pytest.raises(draft.Faults):
        draft.build(
            camera,
            drawn(LABEL, inputs={"level": {"entity": "camera.printer", "attribute": "access_token"}}),
            allowed(camera),
        )


async def test_the_picture_is_made_no_larger_than_its_box(camera):
    spec = draft.build(camera, drawn(IMAGE | {"width": 320, "height": "20mm"}), allowed(camera), glass=GLASS)
    bound = tile_of(spec)["bindings"]["cam"]
    assert (bound["width"], bound["height"]) == (320, round(20 * 217 / 25.4))


async def test_the_ai_reads_that_there_is_a_camera_and_nothing_of_its_picture(camera):
    text = draft.prompt("GUIDE", camera, "the printer with its camera", 400, "en")
    assert "# A camera" in text and "camera.printer" in text
    assert "camera.hall" not in text and "s3cret" not in text and "camera_proxy" not in text


async def test_a_home_whose_cameras_are_not_shared_is_asked_as_before(home):  # noqa: F811
    assert "# A camera" not in draft.prompt("GUIDE", home, "lamp", 400, "en")


async def test_a_drawing_with_a_camera_is_never_sent_back_as_a_picture(camera):
    async def ai(*_):
        return drawn(IMAGE)

    said, known = [], {"agents": [{"id": "ai_task.one", "name": "One"}], "preferred": "ai_task.one"}
    msg = {"wish": "the printer with its camera", "width": 400, "language": "en", "glass": GLASS, "look": True}
    with (
        patch.object(draft, "_ask", ai),
        patch.object(draft, "agents", return_value=known),
        patch.object(draft.draft_look, "can_see", return_value=True),
        patch.object(draft.draft_look, "async_look") as look,
    ):
        await draft.async_make(camera, msg, None, said.append, who=(1, None))
    made = next(s for s in said if "made" in s)
    assert made["made"]["looks"] is False and made["nolook"] == "camera"
    look.assert_not_called()


async def test_a_design_with_twelve_cameras_is_kept_whole(hass, camera):
    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity

    ids = [f"camera.yard_{n}" for n in range(12)]
    for n, e in enumerate(ids):
        hass.states.async_set(e, "idle", {"friendly_name": f"Yard {n}"})
        async_expose_entity(hass, "conversation", e, True)
    inputs = {f"cam{chr(97 + n)}": {"entity": e, "attribute": "picture"} for n, e in enumerate(ids)}
    boxes = [
        {"type": "image", "src": f"{{{key}}}", "alt": f"Yard {n}", "width": 190, "height": 100}
        for n, key in enumerate(inputs)
    ]
    rows = [{"type": "row", "gap": 4, "children": boxes[at : at + 4]} for at in (0, 4, 8)]
    built = tile_of(draft.build(camera, drawn(*rows, inputs=inputs), allowed(camera), glass=GLASS))
    assert [built["bindings"][key]["camera"] for key in inputs] == ids
    pictures = {p["src"]: p for p in images(built["node"])}
    # Each has its picture, its name while that is loading, and the box with its name where there is none.
    whole = json.dumps(built["node"])
    for n, key in enumerate(inputs):
        assert pictures[f"{{{key}}}"]["alt"] == f"Yard {n}"
        assert json.dumps({"hidden": f"{{{key} != ''}}"})[1:-1] in whole


async def test_a_kept_screen_with_a_camera_takes_a_second_wish(camera):
    asked, made = [], []
    lamp = {"level": {"entity": "light.sofa", "attribute": "brightness"}}

    async def ai(_hass, _agent, text, *_):
        asked.append(text)
        return drawn(IMAGE) if len(asked) == 1 else drawn(IMAGE, LABEL, inputs=CAM | lamp)

    known = {"agents": [{"id": "ai_task.one", "name": "One"}], "preferred": "ai_task.one"}
    msg = {"width": 400, "language": "en", "glass": GLASS}
    with patch.object(draft, "_ask", ai), patch.object(draft, "agents", return_value=known):
        for wish in ("the printer with its camera", "add how bright the lamp is"):
            said = []
            before = {"draft": made[-1]["screen"]} if made else {}
            await draft.async_make(camera, msg | {"wish": wish} | before, None, said.append, who=(1, None))
            made.append(next(s["made"] for s in said if "made" in s))
    first, second = asked  # each wish asked once: nothing was sent back
    assert '"{cam}"' in second and '"{cam}"' not in first.split("# A camera")[0]  # the screen it wrote goes on
    assert not [w for w in ("s3cret", "camera_proxy", draft.draft_camera.NODE) if w in second]
    built = json.dumps(made[-1]["config"] if "config" in made[-1] else made[-1])
    assert "s3cret" not in built
    spec = draft.build(camera, camera.data[draft.DRAFTS].as_it_is(made[-1]["screen"]), allowed(camera), glass=GLASS)
    assert tile_of(spec)["bindings"]["cam"]["camera"] == "camera.printer" and "level" in tile_of(spec)["bindings"]


LABEL = {"type": "label", "text": "{level}", "font": "body"}


async def test_a_picture_makes_room_for_what_is_under_it_without_a_second_request(camera, asking):  # noqa: F811
    room = draft.glass_room(GLASS)["h"]
    rows = [{"type": "box", "height": 40, "children": []}] * 4
    high = room - 4 * 40 + 30
    ai = Ai(drawn({**IMAGE, "height": high}, *rows) | {"root": {"type": "col", "gap": 0, "children": [
        {**IMAGE, "height": high}, *rows
    ]}})  # fmt: skip
    said = await asking(ai, glass=GLASS)
    assert len(ai.asked) == 1 and "scrolls" not in said[-1]["made"] and not said[-1]["made"]["mended"]
