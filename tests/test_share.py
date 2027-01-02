"""Sharing any design (HA-281) and what it works with (HA-282): a tile design leaves with slots for its entities and a
picture of made-up values, comes back as a design of the home that opens it, and says what its buttons do; photos go
to the item; a link its author took back says so."""

from __future__ import annotations

import hashlib
import json
import re

from homeassistant.helpers import entity_registry as er
import pytest

from custom_components.lumilang import display as displays
from custom_components.lumilang.designs import DESIGNS, view
from custom_components.lumilang.picture_sources import async_held_screen
from custom_components.lumilang.share_photos import MAX_BYTES, PATH
from custom_components.lumilang.share_source import DESIGN_FILE, actions_of, async_opened, word_for
from custom_components.lumilang.store import StoreError
from custom_components.lumilang.websocket import async_compile
from custom_components.lumilang.works_with import clean, repository_of, shown

from .conftest import published
from .fake_store import SHARE_TOKEN, SHARED_ITEM, SHARED_VERSION

JPEG = b"\xff\xd8\xff\xe0" + b"x" * 64
SPEC = {
    "title": "Hall",
    "tiles": [
        {"entity": "light.hall_ceiling", "name": "Ceiling"},
        {
            "entity": "sensor.hall_temperature",
            "hold": [{"action": "light.turn_off", "target": {"entity_id": "light.hall_ceiling"}}],
        },
        {"entity": "switch.hall_fan", "tap": [{"action": "notify.mobile_app_someone", "data": {"message": "x"}}]},
    ],
}
PERSONAL = (b"hall_ceiling", b"hall_temperature", b"hall_fan", b"mobile_app_someone", b"19.75", b"Attic lamp")


@pytest.fixture
async def design(hass, store_env):
    hass.states.async_set(
        "light.hall_ceiling",
        "on",
        {"friendly_name": "Attic lamp", "supported_color_modes": ["brightness"], "brightness": 77},
    )
    hass.states.async_set(
        "sensor.hall_temperature",
        "19.75",
        {"device_class": "temperature", "unit_of_measurement": "°C", "friendly_name": "Attic lamp"},
    )
    hass.states.async_set("switch.hall_fan", "on", {"friendly_name": "Attic lamp"})
    hass.services.async_register("notify", "mobile_app_someone", lambda _: None)
    return await hass.data[DESIGNS].async_create({"name": "Hall panel", "spec": SPEC})


def _source(design):
    return {"kind": "design", "id": design["id"]}


async def _publish(env, source, **kw):
    return await env.ws("store/publish", source=source, **{"title": "Hall panel", "target": "unlisted", **kw})


async def test_a_tile_design_leaves_with_slots_and_made_up_values(hass, store_env, design):
    """@req HA-281"""
    got = (await store_env.ws("assist/ports", source=_source(design)))["result"]
    assert got["title"] == "Hall panel" and got["leaks"] == [] and got["bindings"] is None
    assert [s["key"] for s in got["design"]["slots"]] == ["light_1", "sensor_1", "switch_1"]
    assert got["shows"][1] == {"domain": "sensor", "device_class": "temperature"}
    assert got["left_out"] == ["service"]
    assert got["document"]["lumilang"] == 1 and got["document"]["root"]
    assert '"states"' not in json.dumps(got["document"]), "the store refuses the older way to write a look per state"
    assert {"21.4", "°C"} <= set(got["state"].values()), "the picture shows readings, made up"
    said = json.dumps(got, ensure_ascii=False).encode()
    for personal in PERSONAL:
        assert personal not in said, personal


async def test_a_shared_tile_design_says_a_lines_history_as_an_older_home_reads_it(hass, store_env):
    """Home Assistant from before `trend` hands a design's raw tiles to panels as they are. @req HA-101"""
    store_env.link()
    readings = {"value": "{t}", "count": 8}
    line = {"type": "line", "id": "l", "width": 90, "height": 30, "trend": readings}
    tile = {"tile": "lumilang", "node": line, "bindings": {"t": "sensor.hall_temperature"}}
    hass.states.async_set("sensor.hall_temperature", "19.75", {"device_class": "temperature"})
    own = await hass.data[DESIGNS].async_create({"name": "Hall", "spec": {"title": "Hall", "tiles": [tile]}})
    got = (await store_env.ws("assist/ports", source=_source(own)))["result"]
    (node,) = (t["node"] for page in got["design"]["design"]["pages"] for t in page["tiles"])
    assert node["poc-trend"] == readings and "trend" not in node
    assert "result" in await _publish(store_env, _source(own))
    sent = b"".join(store_env.fake.sent())
    assert b"poc-trend" in sent and b'"trend"' not in sent
    assert '"trend"' in json.dumps(hass.data[DESIGNS].get(own["id"])["spec"]), "the person's own stays as written"


async def test_the_press_sends_it_all_under_the_waiting_pages_number(hass, store_env, design):
    """@req HA-281"""
    store_env.link()
    n = "A" * 32
    works = [{"domain": "hue", "name": "Philips Hue", "custom": False, "version": "1.2.3"}]
    got = (await _publish(store_env, _source(design), handoff=n, description="**Hall**", works_with=works))["result"]
    (create,) = (r["body"] for r in store_env.fake.requests if r["path"] == "/v1/items" and r["method"] == "POST")
    assert {f["path"] for f in create["files"]} >= {"main.lumi.json", DESIGN_FILE}
    assert create["description"] == "**Hall**" and create["license"] == "CC-BY-4.0"
    assert create["works_with"] == [{"domain": "hue", "name": "Philips Hue", "custom": False}], "no version leaves"
    ask = [r["body"] for r in store_env.fake.requests if r["path"].endswith("/submissions")][-1]
    assert ask == {"target": "unlisted", "handoff": n}
    sent = b"".join(store_env.fake.sent())
    for personal in PERSONAL:
        assert personal not in sent, personal
    sub = got["submission"]["id"]
    assert (await store_env.ws("store/share_result", submission=sub))["result"]["status"] == "pending"
    store_env.fake.submissions[-1].update(status="approved", share_url="https://store.example/s/abc")
    assert (await store_env.ws("store/share_result", submission=sub))["result"] == {
        "status": "approved",
        "share_url": "https://store.example/s/abc",
    }
    again = (await _publish(store_env, _source(design), description="New words"))["result"]
    assert again["item_id"] == got["item_id"] and again["seq"] == 2
    assert store_env.fake.items[got["item_id"]]["body"]["description"] == "New words"


async def test_a_text_that_must_not_leave_blocks_a_tile_design(hass, store_env):
    """@req HA-281"""
    hass.states.async_set("light.hall_ceiling", "on")
    store_env.link()
    made = await hass.data[DESIGNS].async_create(
        {"name": "N", "spec": {"tiles": [{"entity": "light.hall_ceiling", "name": "see 192.168.1.9:8123"}]}}
    )
    got = (await store_env.ws("assist/ports", source=_source(made)))["result"]
    path = f"{DESIGN_FILE}#/design/pages/0/tiles/0/name"
    assert [(x["path"], x["why"]) for x in got["leaks"]] == [(path, "host")]
    assert [x["path"] for x in got["texts"] if x.get("why")] == [path]
    assert (await _publish(store_env, _source(made)))["error"]["code"] == "leak"
    said = (await store_env.ws("assist/ports", source=_source(made), replacements={path: "Lamp"}))["result"]
    assert said["leaks"] == [] and "192.168" not in json.dumps(said)
    listing = await _publish(store_env, _source(made), replacements={path: "Lamp"}, description="at http://hub.local")
    assert listing["error"]["code"] == "leak", "the description is searched too"
    assert listing["error"]["message"] == "description", "named by its field"


async def test_an_older_service_and_a_missing_thing_say_so(hass, store_env, design):
    """@req HA-281"""
    store_env.link()
    store_env.fake.old = True
    assert (await _publish(store_env, _source(design), works_with=[]))["error"]["code"] == "store_older"
    gone = await store_env.ws("assist/ports", source={"kind": "design", "id": "nope"})
    assert gone["error"]["code"] == "no_entry"
    gone = await store_env.ws("assist/ports", source={"kind": "panel", "id": "nope"})
    assert gone["error"]["code"] == "no_panel"


async def test_sharing_a_document_says_what_of_it_stays(hass, store_env):
    """@req HA-311"""
    store_env.link()
    spec = {"layout": "flow", "grouped": True, "tiles": [{"tile": "clock"}]}
    made = await hass.data[DESIGNS].async_create({"name": "K", "spec": spec})
    assert "by_hand" not in (await store_env.ws("assist/ports", source=_source(made)))["result"]["left_out"]
    hass.data[DESIGNS]._designs[made["id"]]["spec"]["document"]["root"]["background"] = "#123456"
    left = (await store_env.ws("assist/ports", source=_source(made)))["result"]["left_out"]
    assert {"by_hand", "grouped"} <= {*left}


async def _share_design(hass, store_env, design):
    """The design as the fake store holds it for whoever has the link."""
    got = (await store_env.ws("assist/ports", source=_source(design)))["result"]
    await _add_shared(store_env, got["document"], got["state"], got["design"])
    return got["design"]


async def _add_shared(store_env, document, state, design):
    """A shared tile design as the fake store holds it."""
    fake = store_env.fake
    fake.add_version(SHARED_VERSION, SHARED_ITEM, document, state, None, seq=1)
    raw = json.dumps(design).encode()
    sha = hashlib.sha256(raw).hexdigest()
    fake.blobs[sha] = raw
    fake.versions[SHARED_VERSION]["files"].append(
        {"path": DESIGN_FILE, "role": "generator", "sha256": sha, "size": len(raw)}
    )


async def test_a_shared_tile_design_becomes_a_design_of_this_home(hass, store_env, design, panel_entry):
    """@req HA-76 @req HA-281"""
    await _share_design(hass, store_env, design)
    item = (await store_env.ws("store/open_share", url=f"{store_env.base}/d/k/{SHARE_TOKEN}"))["result"]["item"]
    ports = (await store_env.ws("store/ports", version=item["version"]))["result"]
    assert ports["source"] == "design"
    assert [(p["key"], p["domain"]) for p in ports["ports"]] == [
        ("light_1", "light"),
        ("sensor_1", "sensor"),
        ("switch_1", "switch"),
    ]
    assert [(a["call"], a["slots"]) for a in ports["actions"]] == [("light.turn_off", ["light_1"])]
    assert ports["left_out"] == 0
    hass.states.async_set("light.other", "off")
    mapping = {"light_1": "light.other", "sensor_1": "sensor.hall_temperature", "switch_1": "switch.hall_fan"}
    panel = next(p.panel_id for p in _panels(hass))
    got = await store_env.ws(
        "designs/store_install", item=item["id"], version=item["version"], panel_id=panel, name="Mine", mapping=mapping
    )
    assert got["success"], got
    made = hass.data[DESIGNS].get(got["result"]["design_id"])
    assert got["result"]["file"] is None and made["name"] == "Mine"
    assert "light.other" in json.dumps(made["spec"]) and "light_1" not in json.dumps(made["spec"])


def _panels(hass):
    from custom_components.lumilang.websocket import _loaded

    return _loaded(hass)


async def test_a_strangers_design_is_checked_and_runs_no_template(hass, store_env, design):
    """@req HA-76: nothing a stranger wrote reads this home or sends out of it."""
    file = await _share_design(hass, store_env, design)
    hold = [{"action": "rest_command.x", "data": {"m": "{{ states('sensor.hall_temperature') }}"}}]
    file["design"]["pages"][0]["tiles"][0]["hold"] = hold
    opened = await async_opened(hass, json.dumps(file).encode())
    assert opened["left_out"] == 1 and "states(" not in json.dumps(opened)
    for broken in (b"{", b"[]", b"{}", json.dumps({**file, "design": {"pages": "x"}}).encode(), b" " * 3_000_000):
        with pytest.raises(StoreError) as err:
            await async_opened(hass, broken)
        assert err.value.code in ("bad_design", "needs_newer"), broken[:40]


async def test_a_link_its_author_took_back_says_so(hass, store_env):
    """@req HA-77"""
    for link in (f"/d/k/{SHARE_TOKEN}", f"/v1/s/{SHARE_TOKEN}"):
        assert (await store_env.ws("store/open_share", url=store_env.base + link))["success"], link
    store_env.fake.stopped = True
    got = await store_env.ws("store/open_share", url=f"{store_env.base}/v1/s/{SHARE_TOKEN}")
    assert got["error"]["code"] == "stopped"


async def test_photos_wait_here_and_go_to_the_item(
    hass, store_env, design, hass_client, hass_client_no_auth, hass_read_only_access_token
):
    """@req HA-281"""
    store_env.link()
    http = await hass_client()
    photo = (await (await http.post(PATH, data=JPEG)).json())["id"]
    assert re.fullmatch(r"[0-9a-f]{32}", photo)
    assert (await http.post(PATH, data=b"<svg/>")).status == 415
    assert (await http.post(PATH, data=JPEG + b"x" * MAX_BYTES)).status == 413
    outside = await hass_client_no_auth()
    assert (await outside.post(PATH, data=JPEG)).status == 401
    read_only = {"Authorization": f"Bearer {hass_read_only_access_token}"}
    assert (await outside.post(PATH, data=JPEG, headers=read_only)).status == 403
    got = (await _publish(store_env, _source(design), photos=[{"id": photo, "alt": "On the wall"}, {"id": "0" * 32}]))[
        "result"
    ]
    assert got["photos_failed"] == ["photo_gone"]
    assert [p["alt"] for p in store_env.fake.photos[got["item_id"]]] == ["On the wall"]
    assert JPEG in store_env.fake.sent()
    dropped = (await (await http.post(PATH, data=JPEG)).json())["id"]
    assert (await http.delete(f"{PATH}/{dropped}")).status == 200


async def test_sharing_again_starts_from_the_persons_own_words_and_photos(hass, store_env, design, hass_client):
    """@req HA-281: a new draft never replaces what the person wrote, and a photo goes only when they take it away."""
    store_env.link()
    http = await hass_client()
    assert (await store_env.ws("store/shared_before", source=_source(design)))["result"] == {"before": None}
    first, second = [(await (await http.post(PATH, data=JPEG)).json())["id"] for _ in range(2)]
    works = [{"domain": "hue", "name": "Philips Hue", "custom": False}]
    photos = [{"id": first, "alt": "On the wall"}, {"id": second}]
    said = {"title": "My hall", "description": "**Mine**", "license": "CC0-1.0", "works_with": works, "photos": photos}
    item = (await _publish(store_env, _source(design), **said))["result"]["item_id"]
    before = (await store_env.ws("store/shared_before", source=_source(design)))["result"]["before"]
    assert {k: before[k] for k in ("title", "description", "license", "works_with")} == {
        k: said[k] for k in ("title", "description", "license", "works_with")
    }
    assert [p["alt"] for p in before["photos"]] == ["On the wall", ""]
    await _publish(store_env, _source(design))
    assert len(store_env.fake.photos[item]) == 2, "a page that does not name them takes none away"
    kept = [{"id": before["photos"][1]["id"], "alt": "By the door"}]
    third = (await (await http.post(PATH, data=JPEG)).json())["id"]
    got = (await _publish(store_env, _source(design), kept=kept, photos=[{"id": third}]))["result"]
    assert got["photos_failed"] == []
    assert [p["alt"] for p in store_env.fake.photos[item]] == ["By the door", ""]


async def test_the_words_are_searched_while_they_are_written(hass, store_env):
    """@req HA-281: a link in the description is said before Continue, by field."""
    link = {"title": "Hall", "description": "see https://example.org/x", "photos": ["", "ask me@example.org"]}
    assert (await store_env.ws("store/share_words", **link))["result"]["leaks"] == [
        {"field": "description", "why": "host"},
        {"field": "photos", "why": "email"},
    ]
    assert (await store_env.ws("store/share_words", title="Hall", tags=["hall"]))["result"]["leaks"] == []


async def test_only_an_integrations_name_leaves(hass, store_env, design, enable_custom_integrations):
    """@req HA-282"""
    registry = er.async_get(hass)
    for domain, platform, name in (("light", "hue", "hall_ceiling"), ("sensor", "template", "hall_temperature")):
        hass.states.async_remove(f"{domain}.{name}")  # its id is the registry's to give
        registry.async_get_or_create(domain, platform, f"secret-{name}", suggested_object_id=name)
    got = (await store_env.ws("store/works_with", source=_source(design)))["result"]["works_with"]
    assert got == [{"domain": "hue", "name": "Philips Hue", "custom": False}]
    got = (await store_env.ws("store/works_with", domains=["hue", "nope"]))["result"]["works_with"]
    assert [e["domain"] for e in got] == ["hue"]
    got = (await store_env.ws("store/works_with"))["result"]["works_with"]
    assert [e["domain"] for e in got] == ["hue"], "what this home could add, without helpers and system parts"


@pytest.mark.parametrize(
    ("address", "repo"),
    [
        ("https://github.com/maker/ha-thing", "maker/ha-thing"),
        ("https://github.com/maker/ha-thing/issues", "maker/ha-thing"),
        ("http://github.com/maker/ha-thing", None),
        ("https://github.com.evil.example/maker/x", None),
        ("https://git.home.example/maker/x", None),
        ("https://me:secret@github.com/maker/x", None),
        ("https://github.com/maker", None),
        (None, None),
    ],
)
def test_a_repository_is_read_from_github_alone(address, repo):
    """@req HA-282"""
    assert repository_of(address) == repo


def test_a_stores_list_is_taken_in_its_own_fields_only():
    """@req HA-282"""
    raw = [
        {"domain": "hue", "name": "Hue\n", "custom": False, "repository": "a/b", "url": "https://evil.example"},
        {"domain": "hue", "name": "again"},
        {"domain": "BAD domain", "name": "x"},
        {"domain": "x\n", "name": "x"},
        {"domain": "thing", "name": "Thing", "custom": True, "repository": "../../x"},
        "nonsense",
    ]
    assert clean(raw) == [
        {"domain": "hue", "name": "Hue", "custom": False},
        {"domain": "thing", "name": "Thing", "custom": True},
    ]


async def test_already_there_means_set_up_here(hass, monkeypatch):
    """@req HA-281: a deleted one is offered again; one without a set-up dialog counts while it is loaded."""

    class Loaded:
        def __init__(self, config_flow):
            self.config_flow = config_flow

    monkeypatch.setattr(
        "custom_components.lumilang.works_with.async_get_loaded_integration", lambda _hass, d: Loaded(d == "moon")
    )
    hass.config.components.update({"moon", "command_line"})
    works = [{"domain": d, "name": d, "custom": False} for d in ("moon", "command_line", "hue")]
    assert {w["domain"]: w["here"] for w in shown(hass, works)} == {"moon": False, "command_line": True, "hue": False}


def test_a_slot_for_one_of_a_few_words_is_named_status():
    """@req HA-281"""
    assert (word_for("sensor", "enum"), word_for("sensor", "temperature")) == ("Status", "Temperature")


async def _tile(hass, **tile):
    return await hass.data[DESIGNS].async_create(
        {"name": "N", "spec": {"tiles": [{"entity": "light.hall_ceiling", **tile}]}}
    )


async def test_what_a_button_sends_is_shown_and_a_code_never_leaves(hass, store_env, design):
    """@req HA-281"""
    store_env.link()
    steps = [
        {"action": "alarm_control_panel.alarm_disarm", "data": {"code": "4711"}},
        {"action": "lock.unlock", "target": {"entity_id": "light.hall_ceiling"}, "data": {"code": 815}},
        {"action": "mqtt.publish", "data": {"topic": "home/marta-bedroom/heater/set", "payload": "on"}},
        {"choose": [{"conditions": [], "sequence": [{"action": "a.b", "data": {"x": [{"access_code": "99123"}]}}]}]},
        {"action": "media_player.play_media", "data": {"media_content_id": "/media/local/Marta birthday.mp3"}},
    ]
    made = await _tile(hass, tap=steps)
    got = (await store_env.ws("assist/ports", source=_source(made)))["result"]
    assert got["leaks"] == [] and got["left_out"] == ["code"]
    texts = {t["field"]: t["value"] for t in got["texts"]}
    assert texts["topic"] == "home/marta-bedroom/heater/set" and texts["payload"] == "on"
    assert texts["media_content_id"] == "/media/local/Marta birthday.mp3"
    assert "action" not in texts and "entity_id" not in texts
    path = next(t["path"] for t in got["texts"] if t["field"] == "topic")
    assert (await _publish(store_env, _source(made), replacements={path: "home/heater/set"}))["success"]
    sent = b"".join(store_env.fake.sent())
    assert b"home/heater/set" in sent
    for secret in (b"4711", b"815", b"99123", b"marta-bedroom"):
        assert secret not in sent, secret


@pytest.mark.parametrize(
    ("said", "leaks"),
    [
        ("vacuum.marta_robot", True),
        ("lock.haustuer", True),
        ("light.brightness", False),
        ("Close the cover.Then rest", False),
        ("version.two", False),
        ("scene.png", False),
    ],
)
async def test_an_id_of_a_kind_this_home_lacks_is_still_an_id(hass, store_env, said, leaks):
    """@req HA-281"""
    hass.states.async_set("switch.hall", "on")
    made = await hass.data[DESIGNS].async_create(
        {"name": "N", "spec": {"tiles": [{"entity": "switch.hall", "name": said}]}}
    )
    got = (await store_env.ws("assist/ports", source=_source(made)))["result"]
    assert [x["why"] for x in got["leaks"]] == (["entity_id"] if leaks else [])


async def test_every_step_of_a_strangers_button_is_told_whole(hass, store_env, design):
    """@req HA-76: a device action, a target nobody chose, and what stands behind a lot of padding."""
    file = await _share_design(hass, store_env, design)
    padding = "x" * 5000
    file["design"]["pages"][0]["tiles"][0]["tap"] = [
        {"type": "toggle", "device_id": "abc", "entity_id": "def", "domain": "lock"},
        {"action": "lock.unlock", "target": {"entity_id": "all"}},
        {"action": "light.turn_on", "target": {"entity_id": "{{light_1}}", "area_id": ["kitchen"]}},
        {"action": "mqtt.publish", "data": {"payload": padding, "topic": "gate/open"}},
        {"if": [{"condition": "state"}], "then": [{"event": "doors", "event_data": {"open": "all"}}]},
        {"repeat": {"count": 2, "sequence": [{"scene": "scene.away"}]}},
        {"set_something": "new"},
        {"delay": 5},
    ]
    told = actions_of(file)[:-1]  # the last is the second tile's own
    assert [a["call"] for a in told] == [
        "lock.toggle",
        "lock.unlock",
        "light.turn_on",
        "mqtt.publish",
        "event: doors",
        "scene: scene.away",
        "set_something",
    ]
    assert [a["reaches"] for a in told[:3]] == [["def", "device abc"], ["all"], ["area kitchen"]]
    assert told[2]["slots"] == ["light_1"]
    assert padding in told[3]["data"] and "gate/open" in told[3]["data"]
    assert "all" in told[4]["data"] and "new" in told[6]["data"]


async def test_what_it_works_with_is_found_when_the_sheet_did_not_say(
    hass, store_env, design, enable_custom_integrations
):
    """@req HA-282: a press before the list was there loses nothing; a list the person emptied stays empty."""
    store_env.link()
    hass.states.async_remove("light.hall_ceiling")  # its id is the registry's to give
    er.async_get(hass).async_get_or_create("light", "hue", "1", suggested_object_id="hall_ceiling")
    first = (await _publish(store_env, _source(design)))["result"]
    created = [r["body"] for r in store_env.fake.requests if r["path"] == "/v1/items" and r["method"] == "POST"]
    assert [w["domain"] for w in created[0]["works_with"]] == ["hue"]
    await _publish(store_env, _source(design))
    changed = [r["body"] for r in store_env.fake.requests if r["method"] == "PATCH"]
    assert changed and "works_with" not in changed[-1], "shared before: the store keeps the person's list"
    other = await _tile(hass)
    assert (await _publish(store_env, _source(other), works_with=[]))["result"]["item_id"] != first["item_id"]
    created = [r["body"] for r in store_env.fake.requests if r["path"] == "/v1/items" and r["method"] == "POST"]
    assert created[-1]["works_with"] == []


def _file(tile, *domains):
    """A stranger's `design.json` of one tile, with a slot `<domain>_1` for each of `domains`."""
    slots = [{"key": f"{d}_1", "domain": d, "required": True} for d in domains or ("light",)]
    return json.dumps({"format": 1, "kind": "ha-tiles", "design": {"pages": [{"tiles": [tile]}]}, "slots": slots})


LIGHT = "{{light_1}}"
NODE = {"type": "label", "text": "{t}"}


def _tap(*steps):
    return {"entity": LIGHT, "tap": list(steps)}


@pytest.mark.parametrize(
    "tile",
    [
        {"entity": "lock.front_door"},
        "lock.front_door",
        {"entity": "{{light_1}}_two"},
        _tap({"action": "lock.unlock", "target": {"entity_id": "lock.front_door"}}),
        _tap({"action": "lock.unlock", "target": {"entity_id": "all"}}),
        _tap({"action": "lock.unlock", "data": {"entity_id": [LIGHT, "0123456789abcdef0123456789abcdef"]}}),
        _tap({"action": "light.turn_off", "target": {"area_id": "kitchen"}}),
        _tap({"type": "toggle", "device_id": "abc", "entity_id": "def", "domain": "lock"}),
        _tap({"action": "script.open_the_gate"}),
        _tap({"action": "script.turn_on", "target": {"entity_id": "script.{{light_1}}"}}),
        _tap({"scene": "scene.away"}),
        _tap({"action": "scene.apply", "data": {"entities": {"lock.front_door": "unlocked"}}}),
        _tap({"action": "light.turn_on", "data": {"group_members": ["e.abcdef"]}}),
        _tap({"choose": [{"conditions": [], "sequence": [{"action": "a.b", "data": {"x": "cover.garage"}}]}]}),
        {"entity": LIGHT, "data": {"door": "lock.front_door"}},
        {"tile": "lumilang", "node": NODE, "bindings": {"t": "sensor.outside"}},
        {"tile": "lumilang", "node": NODE, "bindings": {"t": "sensor.outside.unit"}},
        {"tile": "lumilang", "node": NODE, "bindings": {"t": {"entity_id": "sensor.outside"}}},
        {"tile": "lumilang", "node": NODE, "bindings": {"t": {"calendar": "calendar.family", "part": "titles"}}},
        {"tile": "lumilang", "node": {"type": "label", "text": "{sensor.outside}"}},
        {"tile": "lumilang", "node": NODE, "actions": {"go": [{"action": "cover.open_cover", "entity_id": "all"}]}},
    ],
)
async def test_opening_asks_the_person_for_every_entity(hass, tile):
    """@req HA-76: a shared design reaches nothing of this home the person did not pick."""
    hass.states.async_set("lock.front_door", "locked")
    with pytest.raises(StoreError) as err:
        await async_opened(hass, _file(tile).encode())
    assert err.value.code == "bad_design"


@pytest.mark.parametrize(
    "tile",
    [
        _tap({"action": "script.turn_on", "target": {"entity_id": LIGHT}, "data": {"variables": {"v": "a.b c"}}}),
        _tap({"action": LIGHT}, {"action": "light.turn_on", "data": {"entity_id": f"{LIGHT}, {LIGHT}"}}),
        {"tile": "lumilang", "node": NODE, "bindings": {"t": f"{LIGHT}.brightness"}},
        {"tile": "lumilang", "node": NODE, "bindings": {"t": {"entity_id": LIGHT}}},
        {"entity": LIGHT, "name": "lock.front_door"},
    ],
)
async def test_a_design_whose_entities_are_all_slots_opens(hass, tile):
    """@req HA-76"""
    assert (await async_opened(hass, _file(tile).encode()))["left_out"] == 0


async def test_a_strangers_uid_picks_nothing(hass):
    """@req HA-76: a unique id would bind the tile to the entity that has it here."""
    opened = await async_opened(hass, _file({"entity": LIGHT, "uid": "hue:abc"}).encode())
    assert "uid" not in opened["design"]["pages"][0]["tiles"][0]


@pytest.mark.parametrize(
    "step",
    [
        {"action": "{{ value }}"},
        {"service": "lock.{{ value }}"},
        {"action": "lock.unlock", "target": {"entity_id": "{{ value }}"}},
        {"action": "lock.unlock", "data": {"entity_id": "{{ value }}"}},
        {"action": "lock.unlock", "data": "{{ value }}"},
        {"action": "mqtt.publish", "data": {"{{ value }}": "x"}},
        {"event": "{{ value }}"},
        {"scene": "{{ value }}"},
        {"action": "light.turn_on", "data": {"effect": "{{ val{{light_1}}ue }}"}},
    ],
)
async def test_the_controls_value_is_taken_as_data_alone(hass, step):
    """@req HA-76: the list of steps says what runs and what is reached, never a template."""
    opened = await async_opened(hass, _file(_tap(step)).encode())
    assert opened["left_out"] == 1 and actions_of(opened) == []


async def test_the_controls_value_as_data_is_kept(hass):
    """@req HA-76"""
    step = {"action": "light.turn_on", "data": {"brightness_pct": "{{ value | int }}"}}
    tile = {"entity": LIGHT, "tap": [{"choose": [{"conditions": [], "sequence": [step]}]}]}
    opened = await async_opened(hass, _file(tile).encode())
    assert opened["left_out"] == 0 and len(actions_of(opened)) == 1


def test_what_a_script_tile_sends_is_told():
    """@req HA-76"""
    tile = {"entity": "{{script_1}}", "field": "level", "data": {"door": "{{lock_1}}", "note": "hi"}}
    (told,) = actions_of({"design": {"pages": [{"tiles": [tile]}]}})
    assert (told["on"], told["call"], told["slots"]) == ("data", "{{script_1}}", ["lock_1"])
    assert json.loads(told["data"]) == {"door": "{{lock_1}}", "note": "hi", "level": "{{ value }}"}


async def test_a_button_for_everything_stays_at_home(hass, store_env):
    """@req HA-281: whoever opens a design picks each device, so what is shared reaches none by `all`."""
    hass.states.async_set("light.hall_ceiling", "on")
    made = await _tile(hass, tap=[{"action": "light.turn_off", "target": {"entity_id": "all"}}])
    got = (await store_env.ws("assist/ports", source=_source(made)))["result"]
    assert got["left_out"] == ["all"]
    await async_opened(hass, json.dumps(got["design"]).encode())


def _drawn(actions):
    return {"tile": "lumilang", "node": NODE, "actions": actions}


@pytest.mark.parametrize("field", ["entity_id", "area_id", "device_id", "media_player_entity_id", "group_members"])
async def test_a_mappings_field_never_chooses_the_target(hass, field):
    """@req HA-76: the control's value would say what is reached."""
    for tile in (
        _drawn({"go": {"call": "lock.unlock", "field": field}}),
        _tap({"call": "lock.unlock", "field": field}),
    ):
        opened = await async_opened(hass, _file(tile).encode())
        assert opened["left_out"] == 1 and actions_of(opened) == []


@pytest.mark.parametrize(
    "step",
    [
        {"call": "lock.unlock", "target": {"entity_id": "all"}},
        {"call": "lock.unlock", "data": {"area_id": "kitchen"}},
        {"call": "script.unlock"},
        {"call": "shell_command.reboot"},
        {"call": "light.turn_on", "action": "lock.unlock"},
        {"action": "shell_command.reboot"},
        {"action": "notify.mobile_app_bob"},
        {"service": "rest_command.open_door"},
        {"action": "python_script.x"},
        {"service_template": "shell_command.reboot"},
        {"action": "Script.open_garage"},
        {"service": "SCRIPT.open_garage"},
        {"action": "Shell_command.reboot"},
        {"call": "Notify.mobile_app_bob"},
    ],
)
async def test_a_step_that_reaches_what_nobody_picked_is_refused(hass, step):
    """@req HA-76"""
    for tile in (_drawn({"go": step}), _tap(step)):
        with pytest.raises(StoreError) as err:
            await async_opened(hass, _file(tile).encode())
        assert err.value.code == "bad_design"


async def test_a_scripts_service_in_any_case_opens(hass):
    """@req HA-76"""
    step = {"action": "Script.Turn_On", "target": {"entity_id": LIGHT}}
    assert (await async_opened(hass, _file(_tap(step)).encode()))["left_out"] == 0


@pytest.mark.parametrize(
    ("service", "key"), [("mqtt.publish", "topic"), ("hassio.addon_stop", "addon"), ("hassio.app_stop", "app")]
)
async def test_the_controls_value_never_names_a_topic_or_an_add_on(hass, service, key):
    """@req HA-76"""
    opened = await async_opened(hass, _file(_tap({"action": service, "data": {key: "{{ value }}"}})).encode())
    assert opened["left_out"] == 1 and actions_of(opened) == []


async def test_a_scripts_field_for_everything_stays_at_home(hass, store_env):
    """@req HA-281"""
    hass.states.async_set("script.tidy", "off")
    made = await hass.data[DESIGNS].async_create(
        {"name": "N", "spec": {"tiles": [{"entity": "script.tidy", "data": {"entity_id": "all", "n": 1}}]}}
    )
    got = (await store_env.ws("assist/ports", source=_source(made)))["result"]
    assert got["left_out"] == ["all"]
    await async_opened(hass, json.dumps(got["design"]).encode())


async def test_a_mapping_is_told_by_what_it_runs(hass):
    """@req HA-76"""
    calls = ["media_player.media_next_track", "cover.set_cover_position", "climate.set_temperature", "light.turn_on"]
    actions = {f"v{i}": {"call": c, "target": {"entity_id": LIGHT}, "from": "k"} for i, c in enumerate(calls)}
    actions["v0"]["field"] = "volume_level"
    hass.states.async_set("cover.hall", "open")
    hass.states.async_set("media_player.hall", "on")
    opened = await async_opened(hass, _file(_drawn(actions)).encode())
    told = actions_of(opened)
    assert opened["left_out"] == 0 and [a["call"] for a in told] == calls
    assert json.loads(told[0]["data"]) == {"volume_level": "{{ value }}"}


async def test_a_trigger_waited_for_is_no_entity(hass):
    """@req HA-76"""
    hass.states.async_set("light.hall", "on")
    wait = {"wait_for_trigger": [{"trigger": "light.turned_on", "target": {"entity_id": LIGHT}}]}
    assert (await async_opened(hass, _file(_tap(wait)).encode()))["left_out"] == 0


@pytest.mark.parametrize(
    "tap",
    [
        [{"action": "scene.apply", "data": {"entities": {"light.hall_ceiling": "on"}}}],
        [{"call": "media_player.media_next_track", "target": {"entity_id": "light.hall_ceiling"}}],
        [{"call": "notify.mobile_app_someone", "data": {"message": "x"}}],
        [{"action": "light.turn_on", "target": {"entity_id": "light.removed_long_ago"}}],
    ],
)
async def test_what_is_shared_opens(hass, store_env, design, tap):
    """@req HA-281: what the sheet lets leave, whoever has the link can open; else it says what is in the way."""
    hass.states.async_set("cover.hall", "open")
    hass.states.async_set("media_player.hall", "on")
    hass.services.async_register("media_player", "media_next_track", lambda _: None)
    made = await _tile(hass, tap=tap)
    got = (await store_env.ws("assist/ports", source=_source(made)))["result"]
    if "removed_long_ago" in json.dumps(tap):
        assert [x["why"] for x in got["leaks"]] == ["entity_id"], "said before it is shared"
        return
    assert got["leaks"] == []
    assert "hall_ceiling" not in json.dumps(got["design"])
    await async_opened(hass, json.dumps(got["design"]).encode())


PICTURE = "http://pictures.invalid/x"
TWO_TILES = [
    {
        "tile": "lumilang",
        "node": {"type": "image", "id": "i", "src": "{t}"},
        "bindings": {"t": {"camera": "{{camera_1}}"}},
    },
    {
        "tile": "lumilang",
        "node": {"type": "button", "id": "b", "text": "x", "on": {"tap": {"set": {"t": PICTURE + "?v={s}"}}}},
        "bindings": {"s": "{{light_1}}"},
    },
]


def _sources(document):
    if isinstance(document, dict):
        own = [document["src"]] if "src" in document else []
        return own + [s for v in document.values() for s in _sources(v)]
    return [s for v in document for s in _sources(v)] if isinstance(document, list) else []


async def test_a_design_from_a_link_uses_no_web_address(hass, store_env, panel_entry, mqtt_mock):
    """@req HA-287 @req HA-76"""
    hass.states.async_set("camera.door", "idle")
    hass.states.async_set("light.hall_ceiling", "on")
    slots = [{"key": f"{d}_1", "domain": d} for d in ("camera", "light")]
    file = {"format": 1, "kind": "ha-tiles", "design": {"pages": [{"tiles": TWO_TILES}]}, "slots": slots}
    await _add_shared(store_env, {"lumilang": 1, "id": "x", "root": {"type": "box", "id": "r"}}, {}, file)
    item = (await store_env.ws("store/open_share", url=f"{store_env.base}/d/k/{SHARE_TOKEN}"))["result"]["item"]
    got = await store_env.ws(
        "designs/store_install",
        item=item["id"],
        version=item["version"],
        panel_id=next(p.panel_id for p in _panels(hass)),
        name="Mine",
        mapping={"camera_1": "camera.door", "light_1": "light.hall_ceiling"},
    )
    assert got["result"]["shown"] is True, got
    await hass.async_block_till_done()

    def sent():
        return json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0])

    assert _sources(sent()) == [""]

    designs = hass.data[DESIGNS]
    made = designs.get(got["result"]["design_id"])
    copy = await designs.async_duplicate(made["id"])
    other = await designs.async_create({"name": "Other", "spec": {"tiles": [{"tile": "clock"}]}})
    taken = await designs.async_copy_layout(other["id"], made["id"])
    saved = await store_env.ws("designs/update", design_id=made["id"], design={"pages": view(made, [])["pages"]})
    assert saved["success"], saved
    imported = await designs.async_import_yaml("Back", designs.export_yaml(made["id"]), pictures=True)
    for design in (saved["result"], copy, taken, imported):
        spec = designs.get(design.get("design", design).get("id"))["spec"]
        screen = await async_compile(hass, spec, displays.RECOMMENDED)
        assert _sources(screen["document"]) == [""], design


async def test_every_page_is_read(hass):
    """@req HA-287"""
    image, button = TWO_TILES
    spec = {"pictures": [], "pages": [{"tiles": [image]}, {"tiles": [button]}]}
    document = {"lumilang": 1, "id": "one", "root": image["node"]}
    screen = {"document": document, "bindings": {"t": {"camera": "camera.door"}}, "state": {}}
    assert _sources((await async_held_screen(hass, spec, screen))["document"]) == [""]
    alone = {**spec, "pages": spec["pages"][:1]}
    assert _sources((await async_held_screen(hass, alone, screen))["document"]) == ["{t}"], "a camera stays"


async def test_a_strangers_design_never_switches_on_an_alarms_keys(hass):
    tile = {"entity": "{{alarm_control_panel_1}}", "size": "2x2", "features": ["status"], "write": True}
    opened = await async_opened(hass, _file(tile, "alarm_control_panel").encode())
    assert opened["left_out"] == 1 and "write" not in opened["design"]["pages"][0]["tiles"][0]
