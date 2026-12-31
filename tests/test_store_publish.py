"""Sharing an assistant's version (HA-30, CLD-66, CLD-69) and editing one (assist/save, assist/check): no entity id,
address or secret leaves, a lineage's second share is a version, a link or listing is a submission the person approves
on the website, and the bearer goes only to the account's own service."""

from __future__ import annotations

import json

from homeassistant.helpers import area_registry as ar

from custom_components.lumilang.ai import SETTINGS
from custom_components.lumilang.assist_history import HISTORY
from custom_components.lumilang.const import CONF_CLOUD
from custom_components.lumilang.lumilang import MOST_ENDS

from .fake_store import TOKEN, serve

DOC = {
    "lumilang": 1,
    "id": "anna",
    "root": {
        "type": "col",
        "id": "s",
        "children": [
            {"type": "label", "id": "t", "text": "{sensor.anna_room_temp}"},
            {"type": "label", "id": "b", "text": "{light.kitchen.brightness}"},
        ],
    },
}
STATE = {"sensor.anna_room_temp": 21.5, "light.kitchen.brightness": 128, "title": "Anna's room"}
PORTS = [{"from": "sensor.anna_room_temp"}, {"from": "light.kitchen.brightness"}]


async def _entry(hass, doc=DOC, state=STATE):
    ar.async_get(hass).async_get_or_create("Anna's room")
    hass.states.async_set(
        "sensor.anna_room_temp",
        "21.5",
        {"device_class": "temperature", "unit_of_measurement": "°C", "friendly_name": "Anna room temperature"},
    )
    hass.states.async_set("light.kitchen", "on", {"brightness": 128, "friendly_name": "Kitchen ceiling"})
    return await hass.data[HISTORY].async_add("link1234", doc, [], [], None, state=state)


def _said(leaks):
    return [{"path": x["path"], "why": x["why"]} for x in leaks]


async def _publish(env, entry, **kw):
    return await env.ws("store/publish", entry_id=entry["id"], title="Room climate", ports=kw.pop("ports", PORTS), **kw)


async def test_the_proposal_is_generic_and_shows_exactly_what_leaves(hass, store_env):
    entry = await _entry(hass)
    got = (await store_env.ws("assist/ports", entry_id=entry["id"]))["result"]
    assert [(p["key"], p["name_hint"], p.get("unit")) for p in got["ports"]] == [
        ("temperature", "Temperature sensor", "°C"),
        ("brightness", "Light brightness", None),
    ]
    assert got["document"]["root"]["children"][0]["text"] == "{temperature}"
    assert got["state"] == {"temperature": 21.4, "brightness": 128}, "made up, and nothing the document does not read"
    assert got["bindings"]["ports"][0]["placeholder"] == "{{temperature}}"
    assert got["leaks"] == []


async def test_a_version_no_home_assistant_would_open_is_not_shared(hass, store_env):
    deep = json.loads("[" * MOST_ENDS + "]" * MOST_ENDS)  # and the object each lies in
    store_env.link()
    titled = {**DOC, "root": {"type": "label", "id": "t", "text": "{title}"}}
    noted = {**DOC, "x": {"deep": deep, "_doc": "a note after it"}, "_doc": "and here"}  # dropped by who opens it
    for entry in (
        await _entry(hass, {**DOC, "x": deep}),
        await _entry(hass, noted),
        await _entry(hass, {**DOC, "_doc": deep}),
        await _entry(hass, titled, state={**STATE, "title": deep}),
    ):
        assert (await store_env.ws("assist/ports", entry_id=entry["id"]))["error"]["code"] == "bad_document"
        assert (await _publish(store_env, entry))["error"]["code"] == "bad_document"


async def test_nothing_personal_is_in_any_byte_sent(hass, store_env):
    entry = await _entry(hass)
    store_env.link()
    got = (await _publish(store_env, entry))["result"]
    assert got["seq"] == 1 and got["created"] is True and got["submission"] is None
    sent = b"".join(store_env.fake.sent())
    for personal in (b"anna_room_temp", b"light.kitchen", b"link1234"):
        assert personal not in sent, personal
    (create,) = [r for r in store_env.fake.requests if r["path"] == "/v1/items" and r["method"] == "POST"]
    assert {f["path"] for f in create["body"]["files"]} == {"main.lumi.json", "bindings.json", "state/sample.json"}


async def test_nothing_is_sent_while_sharing_is_not_open(hass, store_env):
    entry = await _entry(hass)
    store_env.link()
    for status, sharing in ((404, "closed"), (503, "unknown"), (200, "unknown"), (302, "unknown")):
        store_env.fake.sharing = status
        assert (await store_env.ws("store/sharing"))["result"] == {"sharing": sharing}, status
        assert (await _publish(store_env, entry))["error"]["code"] == f"sharing_{sharing}"
    asked = store_env.fake.requests
    assert {(r["method"], r["path"]) for r in asked} == {("GET", "/store/share/wait")}, "nothing else leaves"
    assert not any(r["auth"] or r["query"] or r["body"] for r in asked), "and the question names nobody"
    store_env.fake.sharing = 400
    assert (await store_env.ws("store/sharing"))["result"] == {"sharing": "open"}
    assert (await _publish(store_env, entry))["result"]["seq"] == 1


async def test_with_no_account_nothing_is_asked_before_the_press(hass, store_env):
    """Opening Designs, a panel page or the editor asks this without a press."""  # @req HA-163
    assert (await store_env.ws("store/sharing"))["result"] == {"sharing": None}
    assert store_env.fake.requests == []
    store_env.fake.sharing = 404
    await hass.data[SETTINGS].async_set(**{CONF_CLOUD: store_env.base})  # where its sign-in goes too
    assert (await store_env.ws("store/sharing", pressed=True))["result"] == {"sharing": "closed"}
    assert [r["path"] for r in store_env.fake.requests] == ["/store/share/wait"]


async def test_no_answer_is_not_an_open_one(hass, store_env):
    store_env.link("http://127.0.0.1:1")
    assert (await store_env.ws("store/sharing"))["result"] == {"sharing": "unknown"}
    assert (await _publish(store_env, await _entry(hass)))["error"]["code"] == "sharing_unknown"


async def test_a_leak_blocks_the_publish_with_its_path(hass, store_env):
    doc = {
        **DOC,
        "root": {
            **DOC["root"],
            "children": [*DOC["root"]["children"], {"type": "label", "id": "u", "text": "http://192.168.1.4:8123"}],
        },
    }
    entry = await _entry(hass, doc=doc)
    store_env.link()
    preview = (await store_env.ws("assist/ports", entry_id=entry["id"]))["result"]
    assert _said(preview["leaks"]) == [{"path": "main.lumi.json#/root/children/2/text", "why": "host"}]
    got = await _publish(store_env, entry)
    assert got["error"]["code"] == "leak" and got["error"]["message"] == "main.lumi.json#/root/children/2/text"
    renamed = await _publish(
        store_env, await _entry(hass), ports=[{**PORTS[0], "name_hint": "light.kitchen"}, PORTS[1]]
    )
    assert renamed["error"]["code"] == "leak" and "name_hint" in renamed["error"]["message"]
    assert not any(r["method"] == "POST" for r in store_env.fake.requests)


async def test_an_entity_id_in_free_text_or_a_key_is_a_leak_in_any_case(hass, store_env):
    """The key rule above does not open a gap: an entity id is found in a value or a key, lower or mixed case."""
    for n, (text, key) in enumerate(
        (
            ("Lamp: light.kitchen", None),
            ("Lamp: Light.Kitchen", None),
            ("tap LIGHT.KITCHEN to toggle", None),
            ("Lamp", "Sensor.Anna_Room_Temp"),
        )
    ):
        label = {"type": "label", "id": "x", "text": text, **({key: 1} if key else {})}
        entry = await _entry(hass, doc={**DOC, "root": {**DOC["root"], "children": [*DOC["root"]["children"], label]}})
        leaks = (await store_env.ws("assist/ports", entry_id=entry["id"]))["result"]["leaks"]
        path = f"main.lumi.json#/root/children/2/{key or 'text'}"
        assert _said(leaks) == [{"path": path, "why": "entity_id"}], (n, leaks)
    plain = {"type": "label", "id": "x", "text": "Version 2.0 is out. Done.Next time"}
    entry = await _entry(hass, doc={**DOC, "root": {**DOC["root"], "children": [*DOC["root"]["children"], plain]}})
    assert (await store_env.ws("assist/ports", entry_id=entry["id"]))["result"]["leaks"] == [], "no domain, no leak"


async def test_a_second_share_is_a_new_version_and_a_link_is_a_submission(hass, store_env):
    entry = await _entry(hass)
    store_env.link()
    first = (await _publish(store_env, entry))["result"]
    edited = await hass.data[HISTORY].async_add(
        "link1234", {**DOC, "id": "anna2"}, [], [], entry["version"], state=STATE
    )
    second = (await _publish(store_env, edited, target="unlisted", changelog="Bigger"))["result"]
    assert second["item_id"] == first["item_id"] and second["seq"] == 2
    assert second["submission"]["approve_url"].startswith("https://store.example/store/submissions/")
    sub = [r for r in store_env.fake.requests if r["path"].endswith("/submissions")][-1]
    assert sub["body"] == {"target": "unlisted"}
    store_env.fake.gate_fails = True
    third = (await _publish(store_env, entry, target="unlisted"))["result"]
    assert third["seq"] == 3 and third["submission"] is None, "the draft is saved; only the link was refused"
    assert third["gate"]["target"] == "unlisted"
    assert [x["id"] for x in third["gate"]["failed"]] == ["manifest", "store-open"], "a public-only line is not shown"
    assert third["gate"]["failed"][0]["what"].endswith("declared but not used: lamp"), "the store's own words"
    public = (await _publish(store_env, entry, target="public"))["result"]
    assert [x["id"] for x in public["gate"]["failed"]] == ["manifest", "previews", "store-open"]
    assert third["gate"]["failed"][1]["fix"].startswith("keep it private")
    store_env.fake.gate_lines = []
    bare = (await _publish(store_env, entry, target="unlisted"))["result"]
    assert bare["gate"]["failed"] == [{"id": "original", "status": "fail", "what": "", "fix": ""}], "the ids alone"


async def test_publishing_needs_an_account(hass, store_env):
    entry = await _entry(hass)
    assert (await _publish(store_env, entry))["error"]["code"] == "no_account"


async def test_the_bearer_goes_only_to_the_account_service(hass, store_env, aiohttp_server):
    """The typed store address is another host: reads go there without a token, signed-in calls to the account."""
    account_fake, account_base = await serve(aiohttp_server)
    store_env.link(account_base)
    entry = await _entry(hass)
    await store_env.ws("store/list")
    await store_env.ws("store/item", item="0b6f2a4e-6d0a-4c4e-9f43-2b1d7f0c9a11")
    assert (await _publish(store_env, entry))["success"]
    assert store_env.fake.requests and all(r["auth"] is None for r in store_env.fake.requests)
    signed = [r for r in account_fake.requests if r["path"] != "/store/share/wait"]  # asked by nobody (HA-281)
    assert signed and all(r["auth"] == f"Bearer {TOKEN}" for r in signed)


# --- editing a version (assist/check, assist/save) ------------------------------------------------------------------


async def test_check_names_where_a_typed_document_breaks(hass, store_env):
    got = (await store_env.ws("assist/check", document='{"lumilang": 1,\n "root": }'))["result"]
    assert got["errors"][0]["path"] == "line 2, column 10"
    got = (await store_env.ws("assist/check", document={"lumilang": 2, "root": {}}))["result"]
    assert got["errors"] and got["findings"] == []
    got = (await store_env.ws("assist/check", document=DOC, state="[1]"))["result"]
    assert got["errors"] == [{"path": "state", "message": "sample values are an object"}]


async def test_save_makes_a_new_version_and_leaves_the_edited_one(hass, store_env):
    entry = await _entry(hass)
    changed = {**DOC, "id": "anna-edited"}
    got = (await store_env.ws("assist/save", entry_id=entry["id"], document=changed))["result"]
    new = hass.data[HISTORY].get(got["entry_id"])
    assert new["id"] != entry["id"] and new["edited"] is True and new["base_version"] == entry["version"]
    assert new["link"] == entry["link"] and new["state"] == STATE and new["renderings"] == []
    assert hass.data[HISTORY].get(entry["id"])["document"] == DOC
    bad = await store_env.ws("assist/save", entry_id=entry["id"], document="{nope")
    assert bad["error"]["code"] == "invalid_document" and "double quotes" in bad["error"]["message"]
    gone = await store_env.ws("assist/save", entry_id="nope", document=DOC)
    assert gone["error"]["code"] == "not_found"


async def test_names_are_the_persons_to_judge(hass, store_env):
    """@req HA-30: a device's, area's or person's name is no leak (owner 2026-12-28); it is listed to be looked over."""
    named = {
        "lumilang": 1,
        "id": "anna",
        "root": {
            "type": "col",
            "id": "c",
            "children": [
                {"type": "label", "id": "t", "text": "Kitchen ceiling"},
                {"type": "label", "id": "u", "text": "{title}"},
            ],
        },
    }
    entry = await _entry(hass, doc=named, state={"title": "Anna's room"})
    got = (await store_env.ws("assist/ports", entry_id=entry["id"]))["result"]
    assert got["leaks"] == []
    assert got["state"] == {"title": "Anna's room"}
    assert [x["value"] for x in got["texts"]] == ["anna", "Kitchen ceiling", "Anna's room"]


async def test_every_text_is_listed_and_replaced(hass, store_env):
    """@req HA-30: what a person types is what leaves, and it is searched like the rest."""
    screen = {
        "lumilang": 1,
        "id": "hall",
        "root": {
            "type": "col",
            "id": "s",
            "bg": "#FF0000",
            "children": [
                {"type": "label", "id": "w", "text": "See http://hub.local"},
                {"type": "label", "id": "n", "text": "Anna"},
                {"type": "label", "id": "v", "text": "{level}"},
            ],
        },
    }
    entry = await _entry(hass, doc=screen, state={"level": 21.5})
    got = (await store_env.ws("assist/ports", entry_id=entry["id"]))["result"]
    address = "main.lumi.json#/root/children/0/text"
    assert [(x["path"], x.get("why")) for x in got["texts"]] == [
        ("main.lumi.json#/id", None),
        (address, "host"),
        ("main.lumi.json#/root/children/1/text", None),
        ("state/sample.json#/level", None),
    ]
    said = {address: "See the hub", "main.lumi.json#/root/children/1/text": "", "state/sample.json#/level": "20"}
    got = (await store_env.ws("assist/ports", entry_id=entry["id"], replacements=said))["result"]
    assert got["leaks"] == [] and got["state"] == {"level": 20}
    assert [c["text"] for c in got["document"]["root"]["children"]] == ["See the hub", "", "{level}"]
    said["main.lumi.json#/root/children/1/text"] = "mail anna@example.org"
    got = (await store_env.ws("assist/ports", entry_id=entry["id"], replacements=said))["result"]
    assert [x["why"] for x in got["leaks"]] == ["email"]


async def test_an_expressions_text_is_listed_and_the_listing_words_are_searched(hass, store_env):
    said = "{mode == 'heat' ? 'Anna bedroom' : 'Off'}"
    doc = {**DOC, "root": {**DOC["root"], "children": [{"type": "label", "id": "x", "text": said}]}}
    entry = await _entry(hass, doc)
    store_env.link()
    got = (await store_env.ws("assist/ports", entry_id=entry["id"]))["result"]
    assert said in [t["value"] for t in got["texts"]]
    for words in ({"summary": "from light.kitchen"}, {"tags": ["anna@example.org"]}, {"changelog": "http://nas"}):
        assert (await _publish(store_env, entry, **words))["error"]["code"] == "leak"
