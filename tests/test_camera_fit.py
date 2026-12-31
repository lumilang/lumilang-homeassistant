"""How a camera's picture sits in its frame (HA-170, HA-160): the image element's `fit` and `object-position`."""

from __future__ import annotations

from http import HTTPStatus
import io
from unittest.mock import patch

from PIL import Image
import pytest
import voluptuous as vol

from custom_components.lumilang import alerts, camera_feed, display as displays
from custom_components.lumilang.bindings import BindingSet, parse_bindings
from custom_components.lumilang.lumilang import check_document
from custom_components.lumilang.spec import SPEC_SCHEMA, Context, compile_spec
from custom_components.lumilang.tiles import Entity

from .test_camera_feed import urls

PANEL = displays.from_dict({"w": 800, "h": 480, "dpi": 133})
CTX = Context({"camera.door": Entity("camera.door", "Door"), "media_player.tv": Entity("media_player.tv", "TV")})
RED, GREEN, BLUE, WHITE = (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)


def banded(size: tuple[int, int], down: bool) -> bytes:
    """Three equal bands: red, green, blue from the top (`down`) or from the left."""
    width, height = size
    picture = Image.new("RGB", size)
    for n, colour in enumerate((RED, GREEN, BLUE)):
        box = (0, n * height // 3, width, (n + 1) * height // 3)
        picture.paste(colour, box if down else (n * width // 3, 0, (n + 1) * width // 3, height))
    out = io.BytesIO()
    picture.save(out, "PNG")
    return out.getvalue()


PORTRAIT, PANORAMA = banded((90, 270), down=True), banded((270, 90), down=False)
WIDE, TALL = (160, 90), (90, 160)


def middle(picture: Image.Image) -> tuple[int, ...]:
    return picture.getpixel((picture.width // 2, picture.height // 2))


@pytest.mark.parametrize(
    ("raw", "box", "position", "seen"),
    [
        (PORTRAIT, WIDE, "center", GREEN),  # an upright doorbell camera on a wide tile
        (PORTRAIT, WIDE, "top", RED),
        (PORTRAIT, WIDE, "bottom", BLUE),
        (PORTRAIT, WIDE, "left", GREEN),  # nothing is cut across, so a side changes nothing
        (PANORAMA, TALL, "center", GREEN),
        (PANORAMA, TALL, "left", RED),
        (PANORAMA, TALL, "right", BLUE),
        (PANORAMA, TALL, "100% 0%", BLUE),
    ],
)
def test_cover_keeps_the_part_asked_for(raw, box, position, seen):  # @req HA-170
    picture = camera_feed._picture(raw, box, "cover", camera_feed.anchor(position))
    assert picture.size == box and middle(picture) == seen


@pytest.mark.parametrize(("raw", "box", "size"), [(PORTRAIT, WIDE, (30, 90)), (PANORAMA, TALL, (90, 30))])
def test_contain_shows_all_of_it_and_fill_stretches_it(raw, box, size):  # @req HA-170
    whole = camera_feed._picture(raw, box, "contain")
    assert whole.size == size
    stretched = camera_feed._picture(raw, box, "fill")
    assert stretched.size == box
    across, down = box[0] // 2, box[1] // 2
    ends = [(across, 2), (across, box[1] - 3)] if raw is PORTRAIT else [(2, down), (box[0] - 3, down)]
    assert [stretched.getpixel(at) for at in ends] == [RED, BLUE]  # both ends of the source are there


@pytest.mark.parametrize(("position", "seen"), [("top", RED), ("center", GREEN), ("bottom", BLUE)])
def test_none_keeps_the_sources_own_size(position, seen):  # @req HA-170
    picture = camera_feed._picture(PORTRAIT, (90, 30), "none", camera_feed.anchor(position))
    assert picture.size == (90, 30) and middle(picture) == seen


@pytest.mark.parametrize(
    ("said", "shares"),
    [
        (None, (0.5, 0.5)),
        ("center", (0.5, 0.5)),
        ("top", (0.5, 0.0)),
        ("left", (0.0, 0.5)),
        ("top left", (0.0, 0.0)),
        ("right bottom", (1.0, 1.0)),
        ("25% 75%", (0.25, 0.75)),
        ("30%", (0.3, 0.5)),
        ("-10% 140%", (0.0, 1.0)),  # held inside the picture
        ("left 10px", (0.5, 0.5)),
        ("top top", (0.5, 0.5)),
        ("a b c", (0.5, 0.5)),
        ("", (0.5, 0.5)),
    ],
)
def test_object_position_reads_keywords_and_percentages(said, shares):
    assert camera_feed.anchor(said) == shares


@pytest.mark.parametrize("params", [["pic", "how"], {"pic": None, "how": "fill"}])
def test_a_drawn_component_says_it_through_its_parameters(params):
    """A document's own component: `params` as names or with defaults, the source and the fit given by the instance."""
    image = {"type": "image", "src": {"param": "pic"}, "fit": {"param": "how"}}
    document = {
        "components": {"frame": {"params": params, "root": {"type": "box", "children": [image]}}},
        "root": {"type": "frame", "id": "a", "pic": "{cam}", "how": "contain"},
    }
    assert camera_feed.picture_styles(document) == {"cam": ("contain", None)}


def _screen(**tile):
    return compile_spec(SPEC_SCHEMA({"tiles": [{"entity": "camera.door", **tile}]}), PANEL, CTX)


@pytest.mark.parametrize("size", ["1x1", "2x1", "2x2"])
def test_a_tile_left_alone_is_drawn_as_before(size):
    screen = _screen(size=size)
    assert screen["bindings"]["t0.pic"]["fit"] == "cover"
    assert "art_fit" not in str(screen["document"])
    assert camera_feed.picture_styles(screen["document"])["t0.pic"] == ("cover", None)


@pytest.mark.parametrize("size", ["1x1", "2x1", "2x2"])
@pytest.mark.parametrize(
    ("chosen", "read"),
    [
        ({"fit": "contain"}, ("contain", "center")),
        ({"fit": "fill"}, ("fill", "center")),
        ({"object-position": "top"}, ("cover", "top")),
    ],
)
def test_the_choice_is_on_the_image_element_and_read_from_there(size, chosen, read):  # @req HA-170
    screen = _screen(size=size, **chosen)
    check_document(screen["document"])
    assert "fit" not in screen["bindings"]["t0.pic"]  # the document says it, nothing beside it
    styles = camera_feed.picture_styles(screen["document"])
    assert styles["t0.pic"] == read
    assert styles["t0.big"][0] == "contain"  # full screen always shows all of it


def test_two_tiles_of_one_kind_keep_their_own_choice():
    tiles = [{"entity": "camera.door", "fit": "contain"}, {"entity": "camera.door"}]
    screen = compile_spec(SPEC_SCHEMA({"tiles": tiles}), PANEL, CTX)
    styles = camera_feed.picture_styles(screen["document"])
    assert styles["t0.pic"] == ("contain", "center") and styles["t1.pic"] == ("cover", "center")


@pytest.mark.parametrize("size", ["1x1", "2x1", "2x2"])
def test_a_players_artwork_takes_the_same_choice(size):
    spec = {"tiles": [{"entity": "media_player.tv", "size": size, "fit": "contain"}]}
    screen = compile_spec(SPEC_SCHEMA(spec), PANEL, CTX)
    styles = camera_feed.picture_styles(screen["document"])
    art = [styles[key] for key, b in screen["bindings"].items() if isinstance(b, dict) and "camera" in b]
    assert art and all(said == ("contain", "center") for said in art)


def test_a_spec_refuses_a_fit_that_is_none_of_the_words():
    with pytest.raises(vol.Invalid):
        SPEC_SCHEMA({"tiles": [{"entity": "camera.door", "fit": "stretch"}]})


async def test_the_link_serves_what_the_element_says(hass, mqtt_mock, panel_entry, hass_client_no_auth):  # @req HA-170
    """The element wins over the binding; a binding with no element keeps its own `fit`."""
    await urls(hass)
    said = {"camera": "camera.door", "width": 160, "height": 90}
    parsed = parse_bindings(hass, {"said": said, "bare": {**said, "fit": "cover"}})
    element = {"type": "image", "src": "{said}", "fit": "cover", "object-position": "top"}
    document = {"lumilang": 1, "id": "d", "root": element}

    async def snapshot(*_args):
        return PORTRAIT

    with patch.object(camera_feed, "_snapshot", snapshot):
        bindings = BindingSet(hass, parsed, lambda _diff: None, document=document)
        links = bindings.async_start()
        client = await hass_client_no_auth()
        seen = {}
        for key, link in links.items():
            response = await client.get("/" + link.split("/", 3)[3], params={"fmt": "jpeg"})
            assert response.status == HTTPStatus.OK
            seen[key] = middle(Image.open(io.BytesIO(await response.read())).convert("RGB"))
        bindings.async_stop()
    assert seen["said"][0] > 200 and seen["bare"][1] > 200  # the top band is red, the middle one green


@pytest.mark.parametrize(
    ("data", "element"),
    [
        ({}, {"fit": "cover"}),
        ({"camera_fit": "contain"}, {"fit": "contain"}),
        ({"camera_fit": "fill"}, {"fit": "fill"}),
        ({"camera_position": "top"}, {"fit": "cover", "object-position": "top"}),
    ],
)
def test_an_alerts_choice_is_on_its_image_element(data, element):  # @req HA-160
    said = alerts.CONTENT_SCHEMA({"title": "Door", "camera": "camera.door", **data})
    layer = alerts.layer(said, PANEL, "OK")
    shown = next(n for n in layer["root"]["children"][0]["children"] if n.get("id") == f"{alerts.LAYER}_pic")
    image = next(n for n in shown["children"] if n["type"] == "image")
    assert {k: image[k] for k in ("fit", "object-position") if k in image} == element
