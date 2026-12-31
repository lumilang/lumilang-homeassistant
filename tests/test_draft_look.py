"""The AI looks at its own picture after it draws (HA-257): who is asked for the picture, what the picture and the
answer may be, and that a refused change leaves the screen as it was.  @req HA-257"""

import base64
import copy
import json
import os
from pathlib import Path
import stat
from unittest.mock import patch

from homeassistant.components import media_source
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.setup import async_setup_component
import pytest
import voluptuous as vol

from custom_components.lumilang import draft, draft_look
from custom_components.lumilang.const import DOMAIN

from .test_draft import KEY, LABEL, Ai, allowed, answer, asking, home, tile_of, ws  # noqa: F401

GLASS = {"w": 480, "h": 320, "dpi": 165}
WHO = (1, "user-1")


def png(w=2 * 480, h=2 * 320 + draft_look.STRIP_PX, extra=64):
    """The first bytes of a PNG: all the server reads of it is the signature and the size."""
    return (
        draft_look.PNG_SIGNATURE + b"\x00\x00\x00\x0dIHDR" + w.to_bytes(4, "big") + h.to_bytes(4, "big") + bytes(extra)
    )


def drawn(**more):
    return answer(
        children=[{**LABEL, "text": "Sofa lamp {level} %"}, {**KEY, "children": [{**LABEL, "text": "Toggle"}]}], **more
    )


class Looker:
    """The model's side of the look: draws from a list, then answers each look from a list, keeps what it was asked."""

    def __init__(self, *replies, picture=png):
        self.replies, self.asked, self.attachments, self.picture = list(replies), [], [], picture
        self.seen: list[dict] = []

    async def __call__(
        self, hass, agent, instructions, context, attachments=None, limit=None, wants=("root", "cannot")
    ):
        self.asked.append(instructions)
        if not attachments:
            return draft.answer_of(self.replies.pop(0))
        item = attachments[0]
        self.attachments.append(item)
        resolved = await media_source.async_resolve_media(hass, item["media_content_id"], None)
        self.seen.append({"path": resolved.path, "mode": stat.S_IMODE(os.stat(resolved.path).st_mode)})
        reply = self.replies.pop(0)
        if callable(reply):
            reply = reply(self.code)
        if isinstance(reply, str):  # a text that is no JSON, as a model may write it
            return draft.answer_of(reply, wants)
        return draft.answer_of("Here: " + json.dumps(reply), wants)  # as a model's text comes, with words around it

    code = ""


async def with_media_sources(hass):
    """The set-up returns while the integrations' media sources still load; Home Assistant's start waits for them."""
    assert await async_setup_component(hass, "media_source", {})
    await hass.async_block_till_done()


@pytest.fixture
async def looking(home):  # noqa: F811
    await with_media_sources(home)
    known = {"agents": [{"id": "ai_task.one", "name": "One"}], "preferred": "ai_task.one"}

    async def go(ai, *, picture=png, look=True, glass=GLASS, who=WHO, sees=True, **more):
        said, pending = [], draft_look.looks(home).pending

        def tell(event):
            said.append(event)
            if (asked := event.get("look")) is not None:
                ai.code = asked["code"]
                if picture is not None and (waiting := pending.get(asked["draft"])):
                    waiting.future.set_result((picture(), []))

        msg = {"wish": "lamp by the sofa", "width": 400, "language": "en", "look": look, **more}
        if glass:
            msg["glass"] = glass
        with (
            patch.object(draft, "_ask", ai),
            patch.object(draft, "agents", return_value=known),
            patch.object(draft_look, "can_see", return_value=sees),
        ):
            await draft.async_make(home, msg, None, tell, who)
        return said

    return go


def patch_ops(text="Switch"):
    return [{"op": "replace", "path": "/root/children/1/children/0/text", "value": text}]


def good(code):
    return {"code": code, "good": True}


def change(ops=None, why="the key says what it does"):
    return lambda code: {"code": code, "patch": ops or patch_ops(), "why": why}


async def test_a_good_drawing_is_looked_at_and_left_as_it_is(looking, home):  # noqa: F811
    ai = Looker(drawn(), good)
    said = await looking(ai)
    made = next(e["made"] for e in said if "made" in e)
    assert made["looks"] is True and not any("improved" in e for e in said)
    assert said[-1]["looked"] == {"screen": made["screen"], "rounds": 1, "improved": False}
    assert ai.attachments[0]["media_content_id"].startswith(f"media-source://{DOMAIN}/")
    assert ai.attachments[0]["media_content_type"] == "image/png"
    assert "twice" in ai.asked[1] and "447 x 266" in ai.asked[1] and "Sofa lamp" in ai.asked[1]


async def test_a_change_replaces_the_screen_and_a_step_back_leads_to_before_the_wish(looking, home):  # noqa: F811
    said = await looking(Looker(drawn(), good))
    first = next(e["made"]["screen"] for e in said if "made" in e)
    again = await looking(Looker(drawn(), change(), good), draft=first)  # a wish on a drawing that has a step already
    made = next(e["made"] for e in again if "made" in e)
    improved = next(e["improved"] for e in again if "improved" in e)
    assert improved["screen"] != made["screen"] and improved["why"] == "the key says what it does"
    assert improved["keys"] == ["Switch"]  # the pressed thing that now reads another way is told
    steps = home.data[draft.DRAFTS]._drafts[improved["screen"]]["steps"]
    assert (
        len(steps) == 2 and steps[0] == home.data[draft.DRAFTS]._drafts[first]["steps"][0]
    )  # the machine's first answer is no step
    key = tile_of(draft.build(home, steps[-1]["answer"], allowed(home), glass=GLASS))["node"]["children"][1]
    assert key["children"][0]["text"] == "Switch"
    assert again[-1]["looked"] == {"screen": improved["screen"], "rounds": 2, "improved": True}


async def test_it_is_asked_for_a_look_only_on_the_say_so_and_for_a_page(looking, home):  # noqa: F811
    for kind, more in (("no look asked", {"look": False}), ("a card", {"glass": None}), ("no editor", {"who": None})):
        said = await looking(Looker(drawn()), **more)
        assert not any(e.get("made", {}).get("looks") for e in said), kind
        assert not any(e.get("step") == "looking" for e in said), kind
    said = await looking(Looker(drawn()), sees=False)  # an AI that takes no attachments
    assert not any(e.get("step") == "looking" for e in said)
    assert next(e for e in said if "made" in e)["nolook"] == "no_pictures"  # and the person is told why
    assert "nolook" not in next(e for e in await looking(Looker(drawn()), look=False) if "made" in e)
    assert next(e for e in await looking(Looker(drawn()), glass=None) if "made" in e)["nolook"] == "no_glass"


async def test_a_change_that_points_a_key_at_another_control_is_made_and_named(looking, home):  # noqa: F811
    two = {"go": {"entity": "light.sofa", "do": "toggle"}, "other": {"entity": "light.sofa", "do": "toggle"}}
    rewire = [{"op": "replace", "path": "/root/children/3/on/tap/emit", "value": "go"}]
    key = {**KEY, "id": "k2", "on": {"tap": {"emit": "other"}}, "children": [{**LABEL, "text": "Other"}]}
    both = drawn(controls=two)
    third = {**key, "id": "k3", "on": {"tap": {"emit": "other"}}, "children": [{**LABEL, "text": "Third"}]}
    both["root"]["children"] += [key, third]  # two keys press "other"; one of them is given "go"
    said = await looking(Looker(both, change(rewire), good))
    assert next(e["improved"] for e in said if "improved" in e)["keys"] == ["Third"]


async def test_a_picture_of_what_the_person_did_not_share_is_never_made(looking, home, ws):  # noqa: F811
    first = await looking(Looker(drawn(), good))
    screen = next(e["made"]["screen"] for e in first if "made" in e)
    home.states.async_set(
        "light.safe", "on", {"friendly_name": "Behind the safe", "supported_color_modes": ["brightness"]}
    )
    async_expose_entity(home, "conversation", "light.safe", False)  # connected by hand, not shared with the AI
    client = await ws()
    await client.send_json_auto_id(
        {"type": f"{DOMAIN}/draft/connect", "draft": screen, "old": "light.sofa", "new": "light.safe"}
    )
    assert (await client.receive_json())["success"]
    mine = next(d for d, v in home.data[draft.DRAFTS]._drafts.items() if len(v["steps"]) == 2)
    ai = Looker(json.loads(json.dumps(drawn()).replace("light.sofa", "light.own_device_1")), good)
    said = await looking(ai, draft=mine)
    assert any("made" in e for e in said) and not any(e.get("step") == "looking" for e in said)
    assert ai.attachments == [] and "Behind the safe" not in "".join(ai.asked)


async def test_one_misread_code_is_a_slip_and_two_in_a_row_say_the_ai_does_not_see(looking, home):  # noqa: F811
    wrong = lambda code: {"code": "ZZZZ", "good": True}  # noqa: E731
    state = draft_look.looks(home)
    said = await looking(Looker(drawn(), wrong))
    assert said[-1]["looked"]["ended"] == "wrong_code" and "ai_task.one" not in state.blind
    right = await looking(Looker(drawn(), good))  # it read the next picture: the slip is forgotten
    assert "ended" not in right[-1]["looked"] and state.misses["ai_task.one"] == 0
    await looking(Looker(drawn(), wrong))
    await looking(Looker(drawn(), wrong))
    assert "ai_task.one" in state.blind
    again = await looking(Looker(drawn()))
    assert not any(e.get("step") == "looking" for e in again)  # no picture goes to an AI that did not read two


def paged(count=3, **more):
    """A drawing of `count` pages that opens on page 1, with a key to each."""
    pages = [
        {"type": "col", "at": [50, 50], "hidden": f"{{page != {n}}}", "children": [{**LABEL, "text": f"Job {n}"}]}
        for n in range(count)
    ]
    keys = [{**KEY, "id": f"to{n}", "on": {"tap": {"set": {"page": n}}}} for n in range(count)]
    box = {"type": "box", "width": "fill", "height": 60, "children": pages}
    return answer(children=[box, KEY, {"type": "row", "children": keys}], state={"page": 1}, **more)


def test_the_picture_of_the_most_pages_on_the_largest_panel_has_a_limit():
    side = max(m.max for m in draft.GLASS["w"].validators if isinstance(m, vol.Range))
    pages = draft_look.pages_of(paged(30))
    assert len(pages["values"]) == draft_look.PAGES_MOST == 4 and pages["total"] == 30
    for glass in ({**GLASS, "w": side, "h": side}, {**GLASS, "w": side, "h": 120}, {**GLASS, "w": 120, "h": side}, GLASS):
        wide, high = draft_look.picture_size(glass, 1)
        for n in range(2, draft_look.PAGES_MOST + 1):  # as wide as of one page, and higher by the names alone
            size = draft_look.picture_size(glass, n)
            assert size[0] == wide and size[1] <= high + 2 * draft_look.NAME_PX
        full = png(*size)
        assert draft_look.png_checked(full + bytes(draft_look.PAGES_PNG_MOST - len(full)), glass, 4)
        assert not draft_look.png_checked(full + bytes(draft_look.PAGES_PNG_MOST - len(full) + 1), glass, 4)


async def test_every_page_is_looked_at_in_one_picture_about_as_large(looking, home):  # noqa: F811
    size = draft_look.picture_size(GLASS, 3)
    assert size == (960, 2 * (320 + draft_look.NAME_PX) + draft_look.STRIP_PX) and size[1] < 1.1 * (2 * 320 + 40)
    ai = Looker(paged(), good)
    said = await looking(ai, picture=lambda: png(*size))
    asked = next(e["look"] for e in said if e.get("step") == "looking")
    assert asked["pages"] == {"key": "page", "values": [1, 0, 2], "total": 3}  # the page it opens on first
    assert len(ai.attachments) == 1 and "ended" not in said[-1]["looked"]
    assert draft_look.EVERY_PAGE in ai.asked[1] and "twice its size" not in ai.asked[1]
    ai = Looker(paged(), good)  # an editor from before an update sends the first page alone, and is told so
    assert "ended" not in (await looking(ai))[-1]["looked"]
    assert draft_look.ONE_PAGE in ai.asked[1] and "every page" not in ai.asked[1]
    said = await looking(Looker(paged(), good), picture=lambda: png(10, 10))
    assert said[-1]["looked"]["ended"] == "picture_bad"


def test_what_counts_as_the_pages_of_a_drawing():
    assert draft_look.pages_of(paged(6)) == {"key": "page", "values": [1, 0, 2, 3], "total": 6}
    text = (Path(draft_look.__file__).parent / "draft_look_guide.md").read_text()
    assert "shows 4 of the 6 pages of" in draft_look.guide(text, GLASS, "en", draft_look.pages_of(paged(6)))
    assert draft_look.pages_of(drawn()) is None and draft_look.pages_of(paged(1)) is None
    assert draft_look.pages_of({**paged(), "inputs": {"page": {"entity": "sensor.x"}}}) is None  # a device's value
    assert draft_look.pages_of({**paged(), "state": {}}) is None
    symbols = paged()  # a symbol for each state, which no press changes
    del symbols["root"]["children"][2]
    assert draft_look.pages_of(symbols) is None
    for broken in ({}, {"root": None}, {"root": {"children": [None, {"hidden": 3}, []]}, "state": []}):
        assert draft_look.pages_of(broken) is None


async def test_the_letters_may_be_written_as_the_strip_shows_them(looking, home):  # noqa: F811
    spaced = lambda code: {"code": " ".join(code.lower()), "good": True}  # noqa: E731
    assert "ended" not in (await looking(Looker(drawn(), spaced)))[-1]["looked"]


async def test_a_look_that_adds_no_device_and_no_control_the_first_drawing_lacked(looking, home):  # noqa: F811
    home.states.async_set("light.bath", "on", {"friendly_name": "Bath", "supported_color_modes": ["brightness"]})
    async_expose_entity(home, "conversation", "light.bath", True)
    device = {"type": "device", "entity": "light.bath", "size": "half"}
    more = [{"op": "add", "path": "/root/children/-", "value": device}]
    said = await looking(Looker(drawn(), change(more), change(more)))
    assert not any("improved" in e for e in said)  # enforced on the result: the prompt is not what holds it
    assert said[-1]["looked"]["ended"] == "refused"
    new_key = {**KEY, "id": "k9", "on": {"tap": {"emit": "second"}}, "children": [{**LABEL, "text": "More"}]}
    extra = [
        {"op": "add", "path": "/root/children/-", "value": new_key},
        {"op": "add", "path": "/controls/second", "value": {"entity": "light.sofa", "do": "turn_off"}},
    ]
    said = await looking(Looker(drawn(), change(extra), change(extra)))
    assert not any("improved" in e for e in said)  # a verb the first drawing never pressed is a new control


async def test_a_look_never_turns_a_key_that_closes_into_one_that_opens(looking, home):  # noqa: F811
    garage = {"friendly_name": "Garage", "device_class": "garage", "supported_features": 15}
    home.states.async_set("cover.garage", "closed", garage)
    async_expose_entity(home, "conversation", "cover.garage", True)
    opens = change([{"op": "replace", "path": "/controls/go/do", "value": "open"}])
    first = drawn(controls={"go": {"entity": "cover.garage", "do": "close"}})
    said = await looking(Looker(first, opens, opens))
    assert said[-1]["looked"]["ended"] == "refused" and not any("improved" in e for e in said)


async def test_a_change_the_check_refuses_is_dropped_and_not_told_back(looking, home):  # noqa: F811
    no_control = [{"op": "replace", "path": "/root/children/1/on/tap/emit", "value": "zzz_nowhere"}]
    outside = [{"op": "replace", "path": "/controls/go/do", "value": "turn_off"}]
    ai = Looker(drawn(), change(no_control), change(outside))
    said = await looking(ai)
    made = next(e["made"] for e in said if "made" in e)
    assert not any("improved" in e for e in said)
    assert said[-1]["looked"] == {"screen": made["screen"], "rounds": 2, "improved": False, "ended": "refused"}
    assert "zzz_nowhere" not in ai.asked[2] and "turn_off" not in ai.asked[2]  # no reason is sent back to teach a retry


async def test_a_picture_that_is_not_the_size_asked_for_or_is_no_png_ends_the_look(looking, home):  # noqa: F811
    for picture in (lambda: png(10, 10), lambda: b"GIF89a" + bytes(80), lambda: png(extra=draft_look.PNG_MOST)):
        ai = Looker(drawn(), good)
        said = await looking(ai, picture=picture)
        assert said[-1]["looked"]["rounds"] == 0 and not ai.attachments


async def test_no_picture_in_time_keeps_the_screen(looking, home):  # noqa: F811
    with patch.object(draft_look, "PNG_S", 0.05):
        said = await looking(Looker(drawn()), picture=None)
    assert said[-1]["looked"]["rounds"] == 0 and any("made" in e for e in said)
    assert draft_look.looks(home).pending == {}


async def test_the_picture_file_is_private_and_gone_after_the_call(looking, home):  # noqa: F811
    ai = Looker(drawn(), good)
    await looking(ai)
    (seen,) = ai.seen
    assert seen["mode"] == 0o600 and not seen["path"].exists() and draft_look.looks(home).files == {}


def test_a_patch_reaches_the_drawing_the_title_and_the_note_only():
    given = drawn()
    out = draft_look.apply_patch(given, [{"op": "replace", "path": "/title", "value": "Lamp"}, *patch_ops("Go")])
    assert out["title"] == "Lamp" and out["root"]["children"][1]["children"][0]["text"] == "Go"
    assert given["title"] == "Sofa" and given["root"]["children"][1]["children"][0]["text"] == "Toggle"  # a copy
    out = draft_look.apply_patch(given, [{"op": "add", "path": "/root/children/-", "value": copy.deepcopy(LABEL)}])
    assert len(out["root"]["children"]) == 3
    out = draft_look.apply_patch(given, [{"op": "remove", "path": "/root/children/0"}])
    assert len(out["root"]["children"]) == 1
    for path in (
        "/inputs/level",
        "/controls/go/do",
        "/state",
        "/by_hand",
        "/root/../inputs",
        "/root/children/9/x",
        "title",
        "",
    ):
        with pytest.raises(ValueError):
            draft_look.apply_patch(given, [{"op": "replace", "path": path, "value": 1}])
    for ops in ([], "x", [{"op": "move", "path": "/title"}], [{"op": "replace", "path": "/title"}], patch_ops() * 25):
        with pytest.raises(ValueError):
            draft_look.apply_patch(given, ops)


def test_a_picture_is_a_png_of_twice_the_glass_and_its_strip_and_nothing_more():
    assert draft_look.png_checked(png(), GLASS)
    for bad in (png(960, 640), png(959, 680), b"", png()[:20], bytes(33), png(extra=draft_look.PNG_MOST)):
        assert not draft_look.png_checked(bad, GLASS)


async def test_only_the_connection_that_asked_for_a_picture_can_answer_and_only_once(home, ws):  # noqa: F811
    await with_media_sources(home)
    one, other = await ws(), await ws()
    known = {"agents": [{"id": "ai_task.one", "name": "One"}], "preferred": "ai_task.one"}
    ai = Looker(drawn(), good)
    body = {"type": f"{DOMAIN}/draft/make", "wish": "lamp", "width": 400, "glass": GLASS, "look": True}

    events, sent = [], {one: 1, other: 0}  # each client numbers its own messages from 1; `one` sent the drawing first

    async def answer_with(client, draft_id, **more):
        sent[client] += 1
        mid = sent[client]
        await client.send_json_auto_id(
            {
                "type": f"{DOMAIN}/draft/look",
                "draft": draft_id,
                "round": 1,
                "png": base64.b64encode(png()).decode(),
                **more,
            }
        )
        while (got := await client.receive_json())["id"] != mid or got["type"] != "result":
            events.append(got)  # the events of the drawing come between
        return got["error"]["code"] if "error" in got else got["success"]

    answers = []
    with (
        patch.object(draft, "_ask", ai),
        patch.object(draft, "agents", return_value=known),
        patch.object(draft_look, "can_see", return_value=True),
    ):
        await one.send_json_auto_id(body)
        while True:
            event = events.pop(0) if events else await one.receive_json()
            if event["type"] != "event":
                continue
            inner = event["event"]
            if inner.get("step") == "looking":
                look = inner["look"]
                ai.code = look["code"]
                answers.append(await answer_with(other, look["draft"]))  # another connection of the same administrator
                answers.append(await answer_with(one, look["draft"], findings=[{"say": "a text is cut"}]))
                answers.append(await answer_with(one, look["draft"]))  # a second answer to the one question
            if "looked" in inner:
                break
    assert answers == ["not_asked", True, "not_asked"] and ai.attachments
    assert "a text is cut" in ai.asked[1]


async def test_a_picture_from_a_read_only_user_is_refused(home, ws, hass_read_only_access_token):  # noqa: F811
    client = await ws(access_token=hass_read_only_access_token)
    await client.send_json_auto_id({"type": f"{DOMAIN}/draft/look", "draft": "d" + "1" * 16, "round": 1, "png": ""})
    assert (await client.receive_json())["error"]["code"] == "unauthorized"


async def test_the_media_source_hands_over_only_a_picture_made_for_a_call_and_browses_empty(home):  # noqa: F811
    await with_media_sources(home)
    state = draft_look.looks(home)
    with pytest.raises(media_source.Unresolvable):
        await media_source.async_resolve_media(home, f"media-source://{DOMAIN}/nope", None)
    async with draft_look.Picture(home, png()) as item:
        got = await media_source.async_resolve_media(home, item["media_content_id"], None)
        assert got.mime_type == "image/png" and got.path.read_bytes() == png() and got.url.startswith("/")
    with pytest.raises(media_source.Unresolvable):
        await media_source.async_resolve_media(home, item["media_content_id"], None)
    root = await media_source.async_browse_media(home, f"media-source://{DOMAIN}")
    assert root.children == [] and state.files == {}


async def test_what_a_camera_holds_never_goes_beside_the_picture(looking, home):  # noqa: F811
    home.states.async_set(
        "camera.door",
        "idle",
        {
            "friendly_name": "Door camera",
            "entity_picture": "/api/camera_proxy/camera.door?token=SECRETTOKEN",
            "access_token": "SECRETTOKEN",
        },
    )
    async_expose_entity(home, "conversation", "camera.door", True)
    ai = Looker(
        drawn(
            inputs={"level": {"entity": "light.sofa", "attribute": "brightness_pct"}, "cam": {"entity": "camera.door"}}
        ),
        good,
    )
    await looking(ai)
    assert ai.attachments and "SECRETTOKEN" not in "".join(ai.asked) and "camera_proxy" not in "".join(ai.asked)
    for attribute in ("entity_picture", "access_token"):  # and a drawing cannot read them in the first place
        with pytest.raises(draft.Faults, match="cannot be shown"):
            draft.build(
                home,
                drawn(inputs={"level": {"entity": "camera.door", "attribute": attribute}}),
                allowed(home),
                glass=GLASS,
            )


async def test_a_page_that_scrolls_is_told_so_and_a_change_may_not_make_it_taller(looking, home):  # noqa: F811
    from .test_draft_page import tall

    grow = [{"op": "add", "path": "/root/children/-", "value": {**KEY, "id": "more", "children": [LABEL]}}]
    shrink = [{"op": "replace", "path": f"/root/children/{i}/height", "value": 20} for i in range(1, 9)]
    ai = Looker(tall(), tall(), change(grow), change(shrink))
    said = await looking(ai)  # told to fit once, still too tall: it stands, and the look is told of it
    assert "nothing scrolls. Make it fit" in ai.asked[1] and "px taller than the glass" in ai.asked[2]
    assert [e["improved"]["why"] for e in said if "improved" in e] == ["the key says what it does"]  # only the shrink
    kept = home.data[draft.DRAFTS]._drafts[said[-1]["looked"]["screen"]]["steps"][-1]["answer"]
    assert kept["root"]["children"][1]["height"] == 20 and len(kept["root"]["children"]) == 9


async def test_a_look_never_ends_without_its_own_reason(looking, home):  # noqa: F811
    def boom(code):
        raise draft.Failed("ai_failed")

    def cut(code):
        raise draft.Failed("ai_cut_off")

    def slow(code):
        raise draft.Failed("ai_slow")

    state = draft_look.looks(home)

    async def ended(ai, **more):
        state.blind.clear()  # two misread codes in a row would end the next look before it began
        state.misses.clear()
        return (await looking(ai, **more))[-1]["looked"].get("ended")

    with patch.object(draft_look, "PNG_S", 0.05):
        assert await ended(Looker(drawn()), picture=None) == "picture"
    assert await ended(Looker(drawn()), picture=lambda: png(extra=draft_look.PNG_MOST)) == "picture_bad"
    assert await ended(Looker(drawn()), picture=lambda: png(10, 10)) == "picture_bad"
    assert await ended(Looker(drawn(), boom)) == "failed"
    assert await ended(Looker(drawn(), cut)) == "cut_off"
    assert await ended(Looker(drawn(), slow)) == "slow"
    assert await ended(Looker(drawn(), good)) is None  # a look that went well
    # an answer that is no JSON, empty or cut off, and one JSON without its letters, or with its own "cannot"
    for text in ("I looked and it is fine.", "", '{"code": "AB', "None"):
        assert await ended(Looker(drawn(), text)) == "not_json", text
    assert await ended(Looker(drawn(), {"good": True})) == "no_code"
    assert await ended(Looker(drawn(), {"patch": patch_ops()})) == "no_code"
    assert await ended(Looker(drawn(), {"cannot": "no pictures"})) == "cannot"
    assert await ended(Looker(drawn(), lambda code: {"code": "ZZZZ", "good": True})) == "wrong_code"
    refused = [{"op": "replace", "path": "/root/children/1/on/tap/emit", "value": "zzz_nowhere"}]
    assert await ended(Looker(drawn(), change(refused), change(refused))) == "refused"
    assert await ended(Looker(drawn(), change(refused), good)) is None  # a refusal, then it was found good
    assert await ended(Looker(drawn(), change(refused), change())) is None  # or improved by the second


async def test_a_look_that_ends_late_in_the_total_time_says_so(looking, home):  # noqa: F811
    with patch.object(draft_look, "TOTAL_S", -1):
        assert (await looking(Looker(drawn())))[-1]["looked"]["ended"] == "slow"


async def test_the_look_says_when_the_screen_it_leaves_still_scrolls(looking, home):  # noqa: F811
    from .test_draft_page import tall

    said = await looking(Looker(tall(), tall(), good))
    assert said[-1]["looked"]["scrolls"] > 0 and next(e for e in said if "made" in e)["made"]["scrolls"] > 0


async def test_a_look_adds_no_second_key_for_an_action_already_on_the_screen(looking, home):  # noqa: F811
    more = [
        {
            "op": "add",
            "path": "/root/children/-",
            "value": {**KEY, "id": "again", "children": [{**LABEL, "text": "Off"}]},
        }
    ]
    more[0]["value"]["on"] = {"tap": {"emit": "go"}}  # the action the first key already does, under other words
    first = drawn(controls={"go": {"entity": "light.sofa", "do": "toggle"}})
    first["root"]["children"][1]["on"] = {"tap": {"emit": "go"}}
    said = await looking(Looker(first, change(more), change(more)))
    assert not any("improved" in e for e in said) and said[-1]["looked"]["ended"] == "refused"


async def test_a_look_that_sets_a_part_to_null_or_a_type_to_nonsense_is_refused_and_the_drawing_stays(looking, home):  # noqa: F811
    for op in (
        {"op": "replace", "path": "/root/children/1", "value": None},
        {"op": "replace", "path": "/root/children/1/type", "value": 5},
    ):
        ai = Looker(drawn(), change([op]), change([op]))
        said = await looking(ai)
        assert not any("improved" in e for e in said) and said[-1]["looked"]["ended"] == "refused"
        assert len(ai.attachments) == 2  # each round was asked with its own picture of the drawing that stands


async def test_a_second_look_that_fails_after_a_first_change_still_says_so(looking, home):  # noqa: F811
    refused = [{"op": "replace", "path": "/root/children/1/on/tap/emit", "value": "zzz_nowhere"}]
    for second in ("not json", change(refused)):
        said = await looking(Looker(drawn(), change(), second))
        looked = said[-1]["looked"]
        assert looked["improved"] is True and looked["ended"] in ("not_json", "refused")


async def test_the_look_is_held_to_what_the_person_had_and_a_key_they_kept_stays(looking, home):  # noqa: F811
    home.states.async_set("cover.side", "closed", {"friendly_name": "Side door", "supported_features": 15})
    async_expose_entity(home, "conversation", "cover.side", True)
    drafts = home.data[draft.DRAFTS]
    mine = drawn(controls={"go": {"entity": "cover.side", "do": "open"}})
    mine["root"]["children"][1]["on"] = {"tap": {"emit": "go"}}
    kept = await drafts.async_put(None, "mine", mine)
    drafts._drafts[kept]["kept"] = True
    drafts.pointed = lambda: {kept}
    said = await looking(Looker(mine, change(), good), draft=kept)
    assert any("improved" in e for e in said)  # the key they kept is drawn again, and the look may reword it


async def test_a_look_adds_no_whole_device_for_an_entity_the_drawing_already_names(looking, home):  # noqa: F811
    more = [
        {"op": "add", "path": "/root/children/-", "value": {"type": "device", "entity": "light.sofa", "size": "half"}}
    ]
    ai = Looker(drawn(), change(more), change(more))
    said = await looking(ai)
    assert not any("improved" in e for e in said) and said[-1]["looked"]["ended"] == "refused"
