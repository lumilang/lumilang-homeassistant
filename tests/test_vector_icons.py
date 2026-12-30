"""Any Material Design icon, at any size, as an outline from Home Assistant's own files (HA-280)."""

from __future__ import annotations

from dataclasses import replace
import json
import logging
import os
from pathlib import Path
import re

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.lumilang import display as displays, draft, icons, vector_icons
from custom_components.lumilang.outlines import OUTLINES, Outlines, outline
from custom_components.lumilang.spec import SPEC_SCHEMA, Context, Entity, async_context, compile_spec
from custom_components.lumilang.websocket import async_compile

from .test_draft import KEY, LABEL, allowed, answer, home, tile_of, ws  # noqa: F401
from .test_draft_look import Looker, change, drawn, good, looking  # noqa: F401
from .test_lib_pin import pinned

FILES = Path(__file__).parent / "fixtures" / "mdi"  # cut from Home Assistant 2026.12's: two parts, 14 icons
RAW = {k: v for part in ("first", "second") for k, v in json.loads((FILES / f"{part}.json").read_text()).items()}
DRAWN = {name: outline(d) for name, d in RAW.items()}
SMALL = displays.Display(320, 240, 167, caps=frozenset({"mdi", "tint_state", "while"}))
LARGE = replace(SMALL, w=480, h=480, nodes=200)


@pytest.fixture
def shipped(hass):
    """Home Assistant's icon files, as its frontend package has them."""
    hass.data[OUTLINES] = Outlines(FILES)
    return hass.data[OUTLINES]


def draw(root, outlines=DRAWN, dpi=167, many=True, near=None, **doc):
    return vector_icons.draw({"root": root, **doc}, outlines, dpi, many, near)


def icon(name, **more):
    return {"type": "image", "src": f"mdi:{name}", "alt": name} | more


# --- the outline ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("svg", "want"),
    [
        ("M1,2L3,4H5V6Z", "M1 2L3 4 5 4 5 6Z"),
        ("m1 2 3 4h-1v1z", "M1 2L4 6 3 6 3 7Z"),
        ("M0 0C1 1 2 2 3 3S5 5 6 6", "M0 0C1 1 2 2 3 3 4 4 5 5 6 6"),
        ("M0 0Q3 3 6 0T12 0", "M0 0C2 2 4 2 6 0 8-2 10-2 12 0"),
        ("M2 12A10 10 0 0112 2", "M2 12C2 6.477 6.477 2 12 2"),  # an arc's flags touch what follows
        ("M1 1Zl2 2", "M1 1ZM1 1L3 3"),  # drawing on from a closed shape opens one there
    ],
)
def test_path_data_becomes_an_outline(svg, want):
    assert outline(svg) == want


@pytest.mark.parametrize("svg", ["", "L", "M1", "nonsense", "M0 0" + "L1 1" * 255])
def test_what_no_panel_draws_is_refused(svg):
    with pytest.raises(ValueError):
        outline(svg)


async def test_only_the_parts_asked_for_are_read(hass, shipped, monkeypatch):
    read: list[str] = []
    real = Path.read_text
    monkeypatch.setattr(Path, "read_text", lambda p, *a, **k: read.append(p.name) or real(p, *a, **k))
    assert await shipped.async_get(hass, ["cactus", "no-such-name", "../secrets"]) == {"cactus": DRAWN["cactus"]}
    assert sorted(read) == ["first.json", "iconMetadata.json", "second.json"]
    assert await shipped.async_get(hass, ["cactus", "no-such-name"]) == {"cactus": DRAWN["cactus"]}
    assert len(read) == 3  # held


async def test_without_the_files_the_nearest_built_in_is_drawn(hass, tmp_path, caplog):
    hass.data[OUTLINES] = Outlines(tmp_path)
    hass.states.async_set("light.sofa", "on", {"friendly_name": "Sofa", "icon": "mdi:desk-lamp"})
    spec = SPEC_SCHEMA({"tiles": [{"entity": "light.sofa"}]})
    with caplog.at_level(logging.WARNING):
        ctx = await async_context(hass, spec)
        await async_context(hass, spec)
    assert ctx.outlines == {}
    assert caplog.text.count("icon files cannot be read") == 1
    text = json.dumps(compile_spec(spec, SMALL, ctx)["document"])
    assert "mdi:ceiling-light" in text and '"path"' not in text


# --- which one is drawn --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("node", "kept"),
    [
        (icon("lightbulb"), True),  # no size: the bitmap's own
        (icon("lightbulb", width=24, height=24), True),
        (icon("lightbulb", width=48, height=24), True),  # contained: drawn at 24
        (icon("lightbulb", width=90, height=90, fit="none"), True),
        (icon("lightbulb", width="3.65mm", height="3.65mm"), True),  # 24 px at 167 dpi
        (icon("lightbulb", width=16, height=16), False),
        (icon("lightbulb", width=90, height=90), False),
        (icon("lightbulb", width="fill", height=90), False),
        (icon("cactus"), False),
        (icon("cactus", width=24, height=24), False),
    ],
)
def test_a_bitmap_stays_only_at_its_own_size(node, kept):
    out = draw(node)["root"]
    assert (out == node) is kept
    if not kept:
        path = out["children"][0]
        assert (out["type"], path["type"], path["d"]) == ("shapes", "path", DRAWN[node["src"][4:]])
        assert out["width"] == node.get("width", 24)
        assert "width" not in path or path["width"] != "fill"


def test_a_box_that_is_not_square_contains_the_outline():
    at = draw(icon("cactus", width=90, height=40))["root"]["children"][0]
    assert (at["width"], at["height"]) == (40, 40)
    out = draw(icon("cactus", width="fill", height=40))["root"]
    assert out["binding"] == {"side": "{min(w, h)}"} and out["children"][0]["width"] == "{side}"


def test_colour_opacity_and_state_colours_go_along():
    looks = {"opacity": 50, "while": [{"state": "{lit}", "tint": "warn"}, {"state": "pressed", "scale": 90}]}
    out = draw(icon("cactus", id="c", tint="muted", style=looks))["root"]
    assert out["id"] == "c" and out["style"] == {"while": [{"state": "pressed", "scale": 90}]}
    assert out["children"][0]["style"] == {"opacity": 50}
    assert out["children"][0]["class"] == ["{lit ? 'icon_warn' : 'icon_muted'}"]
    assert draw(icon("cactus"))["root"]["children"][0]["style"] == {"fill-color": "fg"}


def test_a_colour_under_a_finger_stays_the_bitmaps():
    node = icon("lightbulb", width=48, height=48, style={"while": [{"state": "pressed", "tint": "accent"}]})
    assert draw(node)["root"] == node


@pytest.mark.parametrize(
    "more",
    [
        {"hit": "9mm"},
        {"style": {"padding": 4}},
        {"style": {"while": [{"state": "{off}", "opacity": 40}]}},
    ],
)
def test_what_an_outline_cannot_carry_keeps_the_image(more):
    node = icon("lightbulb", width=48, height=48, **more)
    assert draw(node)["root"] == node


def test_an_icon_that_follows_a_value_is_one_path_a_name():
    src = "{sky == 'a' ? 'mdi:weather-sunny' : 'mdi:weather-rainy'}"
    out = draw({"type": "image", "src": src, "alt": "sky", "width": 48, "height": 48})["root"]
    assert "binding" not in out  # it would be unset until the key has a value, and the image reads the key as no text
    assert [(p["d"], p["hidden"]) for p in out["children"]] == [
        (DRAWN["weather-sunny"], "{(sky == 'a' ? 1 : 2) != 1}"),
        (DRAWN["weather-rainy"], "{(sky == 'a' ? 1 : 2) != 2}"),
    ]
    same = {"type": "image", "src": src, "alt": "sky"}
    assert draw(same)["root"] == same  # both are the panel's own at 24 px


def test_colours_an_expression_picks_get_free_class_names():
    classes = {"icon_ok": {"fill-color": "danger"}}
    pick = "{(a == 1) ? 'ok' : (b ? 'a-b' : 'a_b')}"
    out = draw(icon("cactus", tint=pick), classes=classes)
    path = out["root"]["children"][0]
    assert path["class"] == ["{(a == 1) ? 'icon_ok_2' : (b ? 'icon_a_b' : 'icon_a_b_2')}"] and "style" not in path
    colours = {n: c["fill-color"] for n, c in out["classes"].items()}
    assert colours == {"icon_ok": "danger", "icon_ok_2": "ok", "icon_a_b": "a-b", "icon_a_b_2": "a_b"}
    half = draw(icon("cactus", tint="{a ? 'ok' : tone}"))["root"]["children"][0]
    assert half["style"] == {"fill-color": "{a ? 'ok' : tone}"}


@pytest.mark.parametrize(
    "text", ["{" + " " * 90_000, "{" + "(" * 90_000 + "'mdi:lock'", "{" + "'mdi:a' ? " * 9_000 + "}"]
)
def test_a_hostile_value_is_left_alone(text):
    node = icon("lightbulb", width=60, height=60)
    assert draw({**node, "src": text})["root"]["src"] == text
    assert draw({**node, "tint": text})["root"]["type"] == "image"


def test_a_component_without_a_root_is_left_to_the_checker():
    node = icon("lightbulb", width=60, height=60)
    assert draw(node, components={"tile": {"type": "box"}})["root"] == node


def test_a_background_goes_to_the_group_and_dims_with_it():
    node = icon("cactus", style={"background-color": "surface-1", "opacity": 40})
    out = draw(node)["root"]
    assert out["style"] == {"background-color": "surface-1", "opacity": 40}
    assert out["children"][0]["style"] == {"fill-color": "fg", "opacity": 40}


def test_names_are_read_in_any_case():
    for src in ("{on ? 'mdi:Cactus' : 'mdi:Lock'}", "mdi:Cactus"):
        out = draw({**icon("lock", width=60, height=60), "src": src})["root"]
        assert out["children"][0]["d"] == DRAWN["cactus"]


def test_a_box_of_two_percentages_is_not_a_square():
    out = draw(icon("cactus", width="100%", height="100%"))["root"]
    assert out["binding"] == {"side": "{min(w, h)}"} and out["children"][0]["width"] == "{side}"


def test_a_size_a_class_states_is_the_icons():
    classes = {"big": {"tint": "ok", "width": 60, "height": 60}}
    node = {k: v for k, v in icon("lightbulb").items() if k not in ("width", "height")} | {"class": "big"}
    out = draw(node, classes=classes)["root"]
    assert (out["type"], out["width"], out["height"]) == ("shapes", 60, 60)
    assert draw({**node, "width": 24, "height": 24}, classes=classes)["root"]["type"] == "image"  # its own size wins


def test_an_icon_in_a_list_or_a_drawing_stays_an_image():
    node = icon("lightbulb", width=60, height=60)
    for root in ({"type": "col", "each": "{rows}", "children": [node]}, {"type": "shapes", "children": [node]}):
        assert draw(root)["root"] == root


@pytest.mark.parametrize(
    ("expression", "want"),
    [
        ("on ? 'mdi:lock' : ''", (["lock"], "on ? 1 : 99")),
        (
            "s == 'mdi:x' ? 'mdi:lock' : ('b' == s ? 'mdi:cactus' : 'mdi:lock')",
            (["lock", "cactus"], "s == 'mdi:x' ? 1 : ('b' == s ? 2 : 1)"),
        ),
        ("on ? 'mdi:lock' : 'mdi:{name}'", None),  # any name at all
        ("on ? 'mdi:lock' : 'https://a.b/c.png'", None),
        ("on", None),
    ],
)
def test_the_names_an_expression_picks_between(expression, want):
    assert vector_icons.picks(expression) == want


def test_a_repeats_rows_read_their_own_value():
    src = "{i == 1 ? 'mdi:cactus' : 'mdi:lock'}"
    rows = {"type": "repeat", "count": 3, "children": [{"type": "image", "src": src, "alt": "x"}]}
    group = draw(rows)["root"]["children"][0]
    assert "binding" not in group
    assert [p["hidden"] for p in group["children"]] == ["{(i == 1 ? 1 : 2) != 1}", "{(i == 1 ? 1 : 2) != 2}"]
    long = "{" + "i == 1 ? 'mdi:cactus' : " * 20 + "'mdi:lock'}"
    kept = draw({**rows, "children": [{"type": "image", "src": long, "alt": "x"}]}, near={"cactus": "power-socket"})
    assert kept["root"]["children"][0]["src"] == long.replace("cactus", "power-socket")


def test_a_key_is_drawn_as_what_its_binding_maps_to():
    node = {"type": "image", "src": {"$": "sky"}, "alt": "sky", "width": 48, "height": 48}
    sky = {"entity_id": "weather.home", "map": {"sunny": "mdi:weather-sunny"}, "default": "mdi:cactus"}
    out = vector_icons.draw({"root": node}, DRAWN, 167, True, bindings={"sky": sky, "on": "light.sofa"})["root"]
    assert [p["hidden"] for p in out["children"]] == ["{sky != 'mdi:cactus'}", "{sky != 'mdi:weather-sunny'}"]
    assert draw(node)["root"] == node  # nothing says what it can be


def test_a_name_without_an_outline_is_the_nearest_or_an_empty_place():
    assert draw(icon("lightbulb", width=90, height=90), {})["root"]["src"] == "mdi:lightbulb"
    assert draw(icon("desk-lamp"), {})["root"]["src"] == "mdi:ceiling-light"
    assert draw(icon("cactus"), {}, near={"cactus": "power-socket"})["root"]["src"] == "mdi:power-socket"
    assert draw(icon("no-such", id="x", width=30, height=30), {})["root"] == {
        "type": "box",
        "id": "x",
        "width": 30,
        "height": 30,
    }


@pytest.mark.parametrize("many", [False, True])
def test_a_page_that_would_not_fit_keeps_bitmaps(many):
    row = {"type": "row", "children": [icon("weather-partly-cloudy", width=48, height=48) for _ in range(120)]}
    kinds = [k["type"] for k in draw(row, many=many)["root"]["children"]]
    drawn = kinds.index("image")
    assert kinds == ["shapes"] * drawn + ["image"] * (120 - drawn)
    spent = drawn * vector_icons.cost(DRAWN["weather-partly-cloudy"])
    assert spent <= vector_icons.HEAP_MOST[many] < spent + vector_icons.cost(DRAWN["weather-partly-cloudy"])
    rows = {"type": "repeat", "count": 120, "children": [icon("weather-partly-cloudy", width=48, height=48)]}
    assert draw(rows, many=many)["root"]["children"][0]["type"] == "image"  # each row holds its own


# --- a whole screen ------------------------------------------------------------------------------


def screen(library, glass=LARGE, outlines=DRAWN, icon_="mdi:sofa-outline", **tile):
    lamp = Entity("light.sofa", "Sofa", icon_, None, {"supported_color_modes": ["onoff"]})
    ctx = Context({"light.sofa": lamp}, library=library, outlines=outlines)
    return json.dumps(compile_spec({"tiles": [{"entity": "light.sofa", **tile}]}, glass, ctx)["document"])


@pytest.mark.parametrize("library", [None, pinned()], ids=["own tiles", "library tiles"])
def test_a_tile_wears_the_icon_set_in_home_assistant(library):
    assert DRAWN["sofa-outline"] in screen(library)
    assert DRAWN["sofa-outline"] in screen(library, icon_="hass:sofa-outline")
    assert DRAWN["cactus"] in screen(library, icon="mdi:cactus")  # the tile's own goes first
    assert "mdi:lightbulb" in screen(library, icon_="phu:sofa-outline")  # another set's: its domain's
    assert "mdi:lightbulb" in screen(library, icon_="mdi:lightbulb")
    assert '"path"' not in screen(library, icon_="mdi:lightbulb")
    assert '"path"' not in screen(library, replace(LARGE, caps=frozenset()))  # a panel that draws no `mdi:`


def test_a_long_component_name_keeps_the_panels_24_characters():
    name = "thermostat_more_round_xy"
    part = {"params": {"icon": "mdi:lock"}, "root": {"type": "row", "children": [icon("x", src={"param": "icon"})]}}
    placed = [{"type": name, "id": n, "icon": f"mdi:{n}"} for n in ("cactus", "lock")]
    out = draw({"type": "row", "children": placed}, components={name: part})
    assert all(re.fullmatch("[a-z][a-z0-9_]{0,23}", n) for n in out["components"])
    kinds = {k["id"]: k["type"] for k in out["root"]["children"]}
    assert kinds["lock"] == name and out["components"].keys() == set(kinds.values())
    assert out["root"]["children"][0]["icon"] == DRAWN["cactus"]


async def test_the_circled_weather_icon_is_sharp(hass, shipped):
    """A drawing's large built-in, through the compile every panel and preview goes through."""
    async_mock_service(hass, "light", "toggle")
    big = {"type": "col", "children": [icon("weather-partly-cloudy", width=90, height=90, tint="accent")]}
    spec = SPEC_SCHEMA({"tiles": [{"tile": "lumilang", "node": big}]})
    board = {"w": 480, "h": 480, "dpi": 170, "caps": ["mdi", "tint_state"]}
    text = json.dumps((await async_compile(hass, spec, board))["document"])
    assert DRAWN["weather-partly-cloudy"] in text and "mdi:" not in text
    told = json.dumps((await async_compile(hass, spec, board, named=True))["document"])
    assert "mdi:weather-partly-cloudy" in told  # an assistant reads a name


async def test_an_answers_symbol_is_kept_if_it_exists(hass, home, shipped):  # noqa: F811
    given = answer(children=[icon("cactus"), icon("no-such-symbol"), LABEL, KEY])
    await draft._async_symbols(hass, given)
    node = tile_of(draft.build(hass, given, allowed(hass)))["node"]
    assert [k["src"] for k in node["children"] if k["type"] == "image"] == ["mdi:cactus"]


async def test_what_the_ai_is_told_of_icons_is_what_is_drawn(hass, home, shipped):  # noqa: F811
    """Any name, at any size; one of several a value picks, also after its prefix; one that does not exist is none."""

    async def sources(src):
        given = answer(children=[icon("cactus") | {"src": src}, LABEL, KEY])
        await draft._async_symbols(hass, given)
        node = tile_of(draft.build(hass, given, allowed(hass), glass={"w": 800, "h": 480, "dpi": 133}))["node"]
        return [k["src"] for k in node["children"] if k["type"] == "image"]

    assert await sources("{level>0?'mdi:cactus':'mdi:no-such-symbol'}") == ["{level>0?'mdi:cactus':''}"]
    assert await sources("mdi:{level>0?'cactus':'washing-machine'}") == ["{level>0?'mdi:cactus':'mdi:washing-machine'}"]
    assert await sources("{level>0?'mdi:no-such-symbol':'mdi:nor-this'}") == []
    drawn_ = draw(icon("cactus") | {"src": "{level>0?'mdi:cactus':''}"})["root"]
    assert drawn_["type"] == "shapes" and [k["d"] for k in drawn_["children"]] == [DRAWN["cactus"]]


async def test_a_symbol_the_ais_second_look_adds_is_kept(looking, home, shipped):  # noqa: F811
    node = {"type": "image", "src": "mdi:cactus", "alt": "cactus", "width": 40, "height": 40}
    said = await looking(Looker(drawn(), change([{"op": "add", "path": "/root/children/-", "value": node}]), good))
    improved = next(e["improved"] for e in said if "improved" in e)
    spec = home.data[draft.DRAFTS]._drafts[improved["screen"]]["steps"][-1]["spec"]
    assert "mdi:cactus" in json.dumps(spec)


async def test_the_editor_is_sent_the_outlines_it_draws_with(hass, ws, hass_ws_client, shipped):  # noqa: F811
    hass.states.async_set("light.sofa", "on", {"icon": "mdi:sofa-outline"})
    client = await hass_ws_client()
    await client.send_json_auto_id({"type": "lumilang/designs/compiler"})
    sent = (await client.receive_json())["result"]["outlines"]
    assert sent == {n: DRAWN[n] for n in ("arrow-down", "arrow-up", "sofa-outline")}
    await client.send_json_auto_id({"type": "lumilang/designs/outlines", "names": ["cactus", "no-such-name"]})
    assert (await client.receive_json())["result"] == {"cactus": DRAWN["cactus"]}


def test_every_fixture_is_an_icon_the_panel_lacks_or_resizes():
    assert set(DRAWN) - icons.MDI_SUBSET >= {"cactus", "sofa-outline", "washing-machine"}
    assert all(re.fullmatch(r"[MLCZ0-9 .-]+", d) for d in DRAWN.values())


# --- the rule every surface shares ---------------------------------------------------------------

# lumilang-tools packages/lumilang-icons/vector_cases.json at ec55d926: one rule with the MCP server's and website's.
SHARED = json.loads((FILES.parent / "vector_cases.json").read_text())["cases"]
# Where Home Assistant draws otherwise, and why.
OTHERWISE = {
    "a side of 0 stays an image": "nothing shows either way, and the panel refuses the image",
    "fit fill stays an image": "a path fills its box",
    "fit cover stays an image": "a square box is covered as it is contained",
}


class Unset(int):
    """A key with no value yet, as the panel reads it: 0, or no text."""

    __hash__ = int.__hash__

    def __eq__(self, other):
        return other in ("", 0)

    def __ne__(self, other):
        return other not in ("", 0)


class Keys(dict):
    """Every key of a document with one value."""

    def __init__(self, value):
        self.value = value

    def __missing__(self, _):
        return self.value


WORDS = ("home", "away")
VALUES = (Unset(0), 0, 1, 7, *WORDS)


def _python(text):
    """A condition of a document as Python: `a ? b : c`, `!`, `&&`, `||`, no brackets inside texts."""
    while m := re.search(r"\(([^()]*)\)", text):  # innermost first, kept out of the way by square ones
        text = text[: m.start()] + "[" + _python(m[1]) + "][0]" + text[m.end() :]
    if m := re.search(r"(.*?)\?(.*?):(.*)", text):
        return f"({_python(m[2])} if {_python(m[1])} else {_python(m[3])})".replace("(", "[").replace(")", "][0]")
    return re.sub(r"!(?!=)", " not ", text).replace("&&", " and ").replace("||", " or ").strip()


def _drawn(node, dpi, classes):
    """What a panel draws of an icon: None for an image or its stand-in, else its box and each path's looks."""
    if node["type"] != "shapes":
        return None
    w, h = (vector_icons._side(node[k], dpi) for k in ("width", "height"))

    def worn(named):
        return {("fill-color" if k == "tint" else k): v for k, v in classes.get(named, {}).items()}

    paths = []
    text = "'" in json.dumps([p.get("hidden") for p in node["children"]])  # a condition on words
    for p in node["children"]:
        view = p["view"]  # theirs is as wide as the box, for a square of 24 units in its middle; ours a smaller path
        side = (
            (p["width"] if p["width"] == "{side}" else vector_icons._side(p["width"], dpi))
            if "width" in p
            else w and h and round(min(w * 24 / view[2], h * 24 / view[3]))
        )
        named = p.get("class")
        pick = " ".join("'" + n + "'}" if "{" not in n else n for n in named) if isinstance(named, list) else None
        look = worn(named) if isinstance(named, str) else {}
        look |= {k: p[k] for k in ("fill-color", "opacity") if k in p} | p.get("style", {})
        if pick:  # the classes it picks between, by what they paint
            pick = re.sub(
                r"'([^']*)'(?= *(?::|\)|\}))",
                lambda m: repr([worn(m[1]).get(k) for k in ("fill-color", "opacity")]),
                pick,
            )
        shown = [not eval(_python(p.get("hidden", "{0}")[1:-1]), {}, Keys(v)) for v in VALUES if text or v not in WORDS]
        paths.append((p["d"], side, {k: look[k] for k in ("fill-color", "opacity") if k in look}, pick, shown))
    margin = [node.get(k, node.get("style", {}).get(k)) for k in ("margin", "background-color")]
    return node["width"], node["height"], node.get("id"), node.get("binding"), margin, paths


@pytest.mark.parametrize("case", SHARED, ids=[c["title"] for c in SHARED])
def test_the_shared_cases(case):
    doc = case["doc"]
    want = doc if case.get("keep") else case.get("doc_out")
    known = json.loads((FILES.parent / "vector_outlines.json").read_text())
    got = vector_icons.draw(json.loads(json.dumps(doc)), known, case.get("dpi", 170), True)
    ours, theirs = got, want or doc
    if "components" in doc:
        ours, theirs = (d["components"]["tile"] for d in (ours, theirs))
    a, b = (d["root"][0] if isinstance(d["root"], list) else d["root"] for d in (ours, theirs))
    if a["type"] == "col" or (a["type"] == "shapes" and a["children"][0]["type"] != "path"):
        a, b = a["children"][0], b["children"][0]
    same = _drawn(a, 170, ours.get("classes", {})) == _drawn(b, 170, theirs.get("classes", {}))
    assert same is (case["title"] not in OTHERWISE)
    # What frontend/test/vector.test.ts holds the browser's port to: rewritten with GOLDEN=1.
    golden = FILES.parent / "vector_golden.json"
    if os.environ.get("GOLDEN"):
        kept = json.loads(golden.read_text()) if golden.exists() else {}
        golden.write_text(json.dumps(kept | {case["title"]: got}, ensure_ascii=False))
    assert json.loads(golden.read_text())[case["title"]] == got
