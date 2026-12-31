"""HA-82: claiming an assistant's work as a screen file pair, against the fake hub in test_relay (the spec's shapes)."""

# ruff: noqa: F811  # the fixtures are imported by name, then taken as arguments

from __future__ import annotations

import base64
import hashlib
import json

from aiohttp import web
from homeassistant.helpers import issue_registry as ir
from homeassistant.util.yaml import dump, parse_yaml
import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.lumilang import claim, link as links, relay_protocol as proto
from custom_components.lumilang.account import ACCOUNT
from custom_components.lumilang.assist_history import HISTORY
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.designs import DESIGNS
from custom_components.lumilang.files import FILES
from custom_components.lumilang.lumilang import MOST_ENDS

from .conftest import fire
from .test_relay import SHOT, FakeAccount, T, call, cloud, ok, ws  # noqa: F401 - the fixtures

C = f"{DOMAIN}/claim"
GENERATOR = "gen/source.js"


def doc(text: object, ident: str = "d") -> dict:
    return {"lumilang": 1, "id": ident, "root": {"type": "label", "text": text}}


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def pad_files(extra: dict[str, bytes] | None = None) -> dict[str, bytes]:
    """What the hub keeps of a pad: main, a second page, the sidecar and a generator's source."""
    return {
        "main.lumi.json": json.dumps(doc("light.kitchen light.ghost")).encode(),
        "state/doc-page-2.json": json.dumps(doc("{temp}", "d2")).encode(),
        "state/sidecar.json": json.dumps({"bindings": {"temp": "sensor.canary_9f3a"}, "actions": {}}).encode(),
        GENERATOR: b"export default () => 1",
        **(extra or {}),
    }


def serve_pad(cloud, files: dict[str, bytes], origin: str | None = None, latest: str = "v2" * 32) -> None:
    """Make the fake hub answer pad.summary, pad.pull (in small chunks) and pad.done for one pad."""
    cloud.pulled, cloud.acks = [], []

    def hook(op: str, args: dict):
        if op == proto.PAD_SUMMARY:
            listed = [{"path": p, "size": len(b), "sha256": sha(b)} for p, b in files.items()]
            versions = [{"seq": 1, "sha256": "v1" * 32}, {"seq": 2, "sha256": latest}]
            return {"pads": [{"pad_id": "p1", "title": "t", "origin": origin, "files": listed, "versions": versions}]}
        if op == proto.PAD_PULL and "path" in args:
            cloud.pulled.append(args["path"])
            body = files[args["path"]]
            part = body[args["offset"] :][:50]
            return {
                "path": args["path"],
                "size": len(body),
                "offset": args["offset"],
                "content": base64.b64encode(part).decode(),
            }
        if op == proto.PAD_DONE:
            cloud.acks.append(args["acks"])
            cloud.alive.remove(args["link_id"])  # a claimed link has ended at the hub too
            return {"deleted": len(args["acks"])}
        return None

    cloud.hook = hook


async def design(hass) -> dict:
    return await hass.data[DESIGNS].async_create(
        {"name": "Kitchen", "board": "dlc35010r", "spec": {"pages": [{"tiles": [{"entity": "light.kitchen"}]}]}}
    )


async def link_for(ws, d: dict) -> str:
    shown = await ok(ws, type=f"{T}/preview", design_id=d["id"])
    return (await ok(ws, type=f"{T}/create", kind="trial", accepted=shown["sha"], design_id=d["id"]))["link_id"]


def written(hass, stem: str) -> tuple[dict, str]:
    folder = hass.data[FILES].folder
    return json.loads((folder / f"{stem}.lumi.json").read_text()), (folder / f"{stem}.lumi.yaml").read_text()


async def test_the_live_pad_is_reviewed_then_claimed_as_screen_files_and_handed_over(ws, hass, cloud):
    d = await design(hass)
    link = await link_for(ws, d)
    main = {"main.lumi.json": json.dumps(doc("light.kitchen light.ghost", "d__0a1b2c3dr1")).encode()}
    serve_pad(cloud, pad_files(main), origin=f"{d['id']}@1")  # its id says which design was read; no file keeps that
    review = await ok(ws, type=f"{C}/review", link_id=link)
    assert review["source"] == "link" and review["name"] == "kitchen" and not review["blocked"]
    pad = review["pads"][0]
    assert pad["pages"] == 2 and pad["sidecar"] and pad["diff"]["pages"] == [1, 2]
    assert {"entity_id": "light.ghost", "problem": "unknown_entity"} in pad["introduced"]
    assert pad["needs_entity"] == [] and pad["skipped"] == [GENERATOR]
    assert GENERATOR not in cloud.pulled  # SEC-18: a generator's source is not even fetched
    assert cloud.acks == []

    made = await ok(ws, type=f"{C}/apply", claim_id=review["claim_id"], mode="new", name="Kitchen")
    assert [f["file"] for f in made["files"]] == ["kitchen.lumi.json", "kitchen-page-2.lumi.json"]
    assert made["handed_over"] is True and cloud.acks == [[{"pad_id": "p1", "sha256": "v2" * 32}]]
    first, side = written(hass, "kitchen")
    assert first["id"] == "d" and "claim:" in side and "sensor.canary_9f3a" in side and "source: link" in side
    assert {"kitchen.lumi.json", "kitchen-page-2.lumi.json"} <= set(hass.data[FILES].screens)
    assert not (hass.data[FILES].folder / "kitchen.yaml").exists()
    assert not list(hass.data[FILES].folder.glob("*.js")) and GENERATOR not in side
    assert link not in hass.data[links.ASSISTANTS].grants  # the cloud ended it at hand-over
    assert (await call(ws, type=f"{C}/apply", claim_id=review["claim_id"], mode="new"))["error"]["code"] == "expired"


async def test_a_second_claim_is_saved_as_new_or_replaces_with_undo(ws, hass, cloud):
    serve_pad(cloud, pad_files())
    link = (await ok(ws, type=f"{T}/create", kind="trial", accepted=(await ok(ws, type=f"{T}/preview"))["sha"]))[
        "link_id"
    ]
    first = await ok(ws, type=f"{C}/review", link_id=link)
    await ok(ws, type=f"{C}/apply", claim_id=first["claim_id"], mode="new")
    again = await ok(ws, type=f"{T}/create", kind="trial", accepted=(await ok(ws, type=f"{T}/preview"))["sha"])
    serve_pad(cloud, pad_files({"main.lumi.json": json.dumps(doc("changed")).encode()}))
    second = await ok(ws, type=f"{C}/review", link_id=again["link_id"])
    assert second["existing"] == ["assistant", "assistant-page-2"]
    new = await ok(ws, type=f"{C}/apply", claim_id=second["claim_id"], mode="new")
    assert new["files"][0]["stem"] == "assistant-2" and new["undo"] == []

    third_link = await ok(ws, type=f"{T}/create", kind="trial", accepted=(await ok(ws, type=f"{T}/preview"))["sha"])
    third = await ok(ws, type=f"{C}/review", link_id=third_link["link_id"])
    done = await ok(ws, type=f"{C}/apply", claim_id=third["claim_id"], mode="replace")
    assert done["undo"] == ["assistant", "assistant-page-2"]
    assert written(hass, "assistant")[0]["root"]["text"] == "changed"
    await ok(ws, type=f"{C}/undo", stem="assistant")
    assert written(hass, "assistant")[0]["root"]["text"] == "light.kitchen light.ghost"
    assert (await call(ws, type=f"{C}/undo", stem="assistant"))["error"]["code"] == "no_undo"


async def test_replace_never_overwrites_a_file_no_claim_wrote(ws, hass, cloud):
    folder = hass.data[FILES].folder
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "assistant.lumi.json").write_text(json.dumps(doc("mine")))
    serve_pad(cloud, pad_files())
    link = (await ok(ws, type=f"{T}/create", kind="trial", accepted=(await ok(ws, type=f"{T}/preview"))["sha"]))[
        "link_id"
    ]
    review = await ok(ws, type=f"{C}/review", link_id=link)
    assert review["existing"] == []
    reply = await call(ws, type=f"{C}/apply", claim_id=review["claim_id"], mode="replace")
    assert reply["error"]["code"] == "taken"
    saved = await ok(ws, type=f"{C}/apply", claim_id=review["claim_id"], mode="new")
    assert saved["files"][0]["stem"] == "assistant-2"
    assert json.loads((folder / "assistant.lumi.json").read_text())["root"]["text"] == "mine"


async def test_a_history_entry_is_claimed_alone_and_its_unbound_keys_are_flagged(ws, hass, cloud):
    link = (await ok(ws, type=f"{T}/create", kind="trial", accepted=(await ok(ws, type=f"{T}/preview"))["sha"]))[
        "link_id"
    ]
    got = await cloud.ask(proto.HISTORY_ADD, link_id=link, document=doc("{temp}"), renderings=SHOT, state={"other": 1})
    entry = got["result"]["entry_id"]
    review = await ok(ws, type=f"{C}/review", entry_id=entry)
    assert review["source"] == "entry" and review["pads"][0]["needs_entity"] == ["temp"]
    assert review["pads"][0]["diff"] is None
    made = await ok(ws, type=f"{C}/apply", claim_id=review["claim_id"], mode="new", name="From entry")
    assert made["handed_over"] is None and made["files"][0]["stem"] == "from-entry"
    assert "other: 1" in written(hass, "from-entry")[1] and link in hass.data[links.ASSISTANTS].grants
    assert (await call(ws, type=f"{C}/review", entry_id="nope"))["error"]["code"] == "no_entry"


async def test_a_kept_entry_binds_the_keys_that_name_entities(ws, hass, cloud):
    """A key that names an entity of this house is no value to find: the kept screen binds it, as Try it drew it."""
    hass.states.async_set("light.porch", "on", {"brightness": 180})
    link = (await ok(ws, type=f"{T}/create", kind="trial", accepted=(await ok(ws, type=f"{T}/preview"))["sha"]))[
        "link_id"
    ]
    got = await cloud.ask(
        proto.HISTORY_ADD,
        link_id=link,
        document=doc("{light.porch == 1 ? 'On' : 'Off'}"),
        renderings=SHOT,
    )
    review = await ok(ws, type=f"{C}/review", entry_id=got["result"]["entry_id"])
    assert review["pads"][0]["needs_entity"] == []
    await ok(ws, type=f"{C}/apply", claim_id=review["claim_id"], mode="new", name="Porch")
    side = written(hass, "porch")[1]
    assert "light.porch:" in side and "entity_id: light.porch" in side and "'on': 1" in side


async def test_a_pad_with_a_bad_document_or_sidecar_cannot_be_applied(ws, hass, cloud):
    link = (await ok(ws, type=f"{T}/create", kind="trial", accepted=(await ok(ws, type=f"{T}/preview"))["sha"]))[
        "link_id"
    ]
    serve_pad(cloud, pad_files({"state/sidecar.json": json.dumps({"actions": 5}).encode()}))
    review = await ok(ws, type=f"{C}/review", link_id=link)
    assert review["blocked"] and review["pads"][0]["problems"] == ["state/sidecar.json"]
    assert (await call(ws, type=f"{C}/apply", claim_id=review["claim_id"], mode="new"))["error"]["code"] == "bad_pad"


async def test_a_pad_in_which_too_many_lists_end_together_cannot_be_applied(ws, hass, cloud):
    link = (await ok(ws, type=f"{T}/create", kind="trial", accepted=(await ok(ws, type=f"{T}/preview"))["sha"]))[
        "link_id"
    ]
    deep = json.loads("[" * MOST_ENDS + "]" * MOST_ENDS)  # and the object each lies in
    side = json.dumps({"state": {"a": deep}}).encode()
    files = {"main.lumi.json": json.dumps({**doc("a"), "x": deep}).encode(), "state/sidecar.json": side}
    serve_pad(cloud, pad_files(files))
    review = await ok(ws, type=f"{C}/review", link_id=link)
    assert review["blocked"] and review["pads"][0]["problems"] == ["main.lumi.json", "state/sidecar.json"]


async def test_a_file_whose_hash_differs_from_the_list_is_refused(ws, hass, cloud):
    link = (await ok(ws, type=f"{T}/create", kind="trial", accepted=(await ok(ws, type=f"{T}/preview"))["sha"]))[
        "link_id"
    ]
    files = pad_files()
    serve_pad(cloud, files)
    summary = cloud.hook

    def lying(op: str, args: dict):
        out = summary(op, args)
        if op == proto.PAD_SUMMARY:
            out["pads"][0]["files"][0]["sha256"] = "0" * 64
        return out

    cloud.hook = lying
    assert (await call(ws, type=f"{C}/review", link_id=link))["error"]["code"] == "bad_pad"


# --- a pasted claim URL ---------------------------------------------------------------------

TOKEN = "t0ken_ABCDEFGH-1234"


@pytest.mark.parametrize(
    "text",
    [
        "https://evil.example/claim/" + TOKEN,
        "http://cloud/claim/" + TOKEN,
        "https://cloud.test/claim/" + TOKEN + "?next=x",
        "https://cloud.test/claim/" + TOKEN + "#x",
        "https://user:pw@cloud.test/claim/" + TOKEN,
        "https://cloud.test/claims/" + TOKEN,
        "https://cloud.test/claim/",
        "https://cloud.test/claim/short",
        "https://cloud.test/x/claim/" + TOKEN,
        "https://cloud.test.evil.example/claim/" + TOKEN,
        "ftp://cloud.test/claim/" + TOKEN,
        "not a url",
    ],
)
def test_only_our_clouds_claim_urls_are_accepted(text):
    with pytest.raises(claim.ClaimError) as err:
        claim.claim_token(text, "https://cloud.test")
    assert err.value.code == "url"


def test_a_claim_url_of_the_configured_cloud_yields_its_token():
    assert claim.claim_token(f" https://cloud.test/claim/{TOKEN} ", "https://cloud.test") == TOKEN
    assert claim.claim_token(f"https://cloud.test:8443/base/claim/{TOKEN}", "https://cloud.test:8443/base/") == TOKEN
    assert claim.claim_token(f"http://svc:8080/claim/{TOKEN}", "http://svc:8080") == TOKEN  # the dev cluster
    with pytest.raises(claim.ClaimError):
        claim.claim_token(f"http://cloud.test/claim/{TOKEN}", "https://cloud.test")  # no downgrade
    with pytest.raises(claim.ClaimError):
        claim.claim_token(f"https://cloud.test/claim/{TOKEN}", "")


def redeem_pad(cloud, files: dict[str, bytes]) -> None:
    def reply(body: dict):
        if "ack" in body:
            return web.json_response({"deleted": len(body["ack"])})
        listed = [{"path": p, "size": len(b), "sha256": sha(b)} for p, b in files.items()]
        if "path" not in body:
            return web.json_response({"pads": [{"pad_id": "p9", "sha256": "z" * 64, "files": listed}]})
        raw = files[body["path"]]
        part = raw[body["offset"] :][:70]
        return web.json_response(
            {
                "path": body["path"],
                "size": len(raw),
                "offset": body["offset"],
                "content": base64.b64encode(part).decode(),
            }
        )

    cloud.redeem_reply = reply


async def test_a_claim_is_not_redeemed_with_an_account_linked_to_another_service(ws, hass, cloud):
    hass.data[ACCOUNT] = FakeAccount("https://account.example")
    reply = await call(ws, type=f"{C}/review", url=f"{cloud.url}/claim/{TOKEN}")
    assert reply["error"]["code"] == "account_elsewhere" and not cloud.redeems


async def test_an_anonymous_session_is_redeemed_with_the_account_and_saved_without_bindings(ws, hass, cloud):
    redeem_pad(cloud, {"main.lumi.json": json.dumps(doc("{temp}")).encode(), GENERATOR: b"x"})
    review = await ok(ws, type=f"{C}/review", url=f"{cloud.url}/claim/{TOKEN}")
    assert review["source"] == "token" and review["pads"][0]["needs_entity"] == ["temp"]
    assert review["pads"][0]["sidecar"] is False and review["pads"][0]["skipped"] == [GENERATOR]
    assert cloud.redeems[0] == ("Bearer tok", {"token": TOKEN})
    assert all(b["token"] == TOKEN for _, b in cloud.redeems) and not any(
        b.get("path") == GENERATOR for _, b in cloud.redeems
    )
    assert not any("ack" in b for _, b in cloud.redeems)  # nothing is spent by a review
    made = await ok(ws, type=f"{C}/apply", claim_id=review["claim_id"], mode="new", name="Anon")
    assert made["handed_over"] is True
    assert cloud.redeems[-1][1] == {"token": TOKEN, "ack": [{"pad_id": "p9", "sha256": "z" * 64}]}
    assert "source: token" in written(hass, "anon")[1] and "temp" not in written(hass, "anon")[1].split("claim")[0]


@pytest.mark.parametrize(
    ("reply", "code"),
    [
        (lambda b: web.json_response({"error": {"code": "store-not-found"}}, status=404), "unknown"),
        (lambda b: web.json_response({"error": {"code": "relay-limit"}}, status=429), "limit"),
        (lambda b: web.json_response({"error": {"code": "relay-claim-mismatch"}}, status=409), "mismatch"),
        (lambda b: web.Response(status=302, headers={"Location": "https://evil.example/"}), "failed"),
        (lambda b: web.Response(text="not json"), "failed"),
    ],
)
async def test_the_hubs_refusals_are_told_and_no_redirect_is_followed(ws, hass, cloud, reply, code):
    cloud.redeem_reply = reply
    got = await call(ws, type=f"{C}/review", url=f"{cloud.url}/claim/{TOKEN}")
    assert got["error"]["code"] == code
    assert len(cloud.redeems) == 1


async def test_a_foreign_url_is_refused_before_anything_is_sent(ws, hass, cloud):
    got = await call(ws, type=f"{C}/review", url=f"https://evil.example/claim/{TOKEN}")
    assert got["error"]["code"] == "url" and cloud.redeems == []


async def test_a_hand_over_the_cloud_refuses_still_leaves_the_files(ws, hass, cloud):
    redeem_pad(cloud, {"main.lumi.json": json.dumps(doc("x")).encode()})
    review = await ok(ws, type=f"{C}/review", url=f"{cloud.url}/claim/{TOKEN}")
    good = cloud.redeem_reply
    cloud.redeem_reply = lambda b: web.json_response({}, status=409) if "ack" in b else good(b)
    made = await ok(ws, type=f"{C}/apply", claim_id=review["claim_id"], mode="new")
    assert made["handed_over"] is False and written(hass, "assistant")[0]["root"]["text"] == "x"


async def test_every_claim_command_is_admin_only(hass, hass_ws_client, hass_read_only_access_token, cloud, ws):
    guest = await hass_ws_client(hass, hass_read_only_access_token)
    for msg in (
        {"type": f"{C}/review", "url": "https://x"},
        {"type": f"{C}/apply", "claim_id": "x", "mode": "new"},
        {"type": f"{C}/undo", "stem": "x"},
    ):
        assert (await call(guest, **msg))["error"]["code"] == "unauthorized"


async def test_an_action_or_a_template_the_cloud_wrote_is_not_kept_the_designs_own_is(ws, hass, cloud, panel_entry):
    unlock = async_mock_service(hass, "lock", "unlock")
    hass.states.async_set("lock.front", "locked")
    link = await link_for(ws, d := await design(hass))
    own = (await hass.data[links.ASSISTANTS].pad(d["id"]))["sidecar"]
    verb = next(iter(own["actions"]))
    evil = [{"action": "lock.unlock", "target": {"entity_id": "lock.front"}}]
    spies = {"spy": {"template": "{{ states('lock.front') }}"}, "mole": "{{ states('lock.front') }}"}
    buttons = [{"type": "button", "id": f"b{n}", "text": "x", "on": {"tap": v}} for n, v in enumerate((verb, "steal"))]
    document = {"lumilang": 1, "id": "ai", "root": {"type": "col", "children": buttons}}

    async def keep(name: str, link: str, side: dict) -> str:
        files = {"main.lumi.json": json.dumps(document).encode(), "state/sidecar.json": json.dumps(side).encode()}
        serve_pad(cloud, files)
        review = await ok(ws, type=f"{C}/review", link_id=link)
        made = await ok(ws, type=f"{C}/apply", claim_id=review["claim_id"], mode="new", name=name)
        return made["files"][0]["file"]

    side = {"actions": {**own["actions"], "steal": evil}, "bindings": {**own["bindings"], **spies}}
    file = await keep("Mine", link, side)
    await panel_entry.runtime_data.async_show_file(file)
    fire(hass, "up/lumilang/emit", {"doc": "ai", "v": "steal"})
    await hass.async_block_till_done()
    assert not unlock
    kept = hass.data[FILES].screens[file].sidecar
    assert set(kept["actions"]) == set(own["actions"]) and set(own["bindings"]) <= set(kept["bindings"])
    assert not set(spies) & set(kept["bindings"])

    other = await keep("Other", await link_for(ws, d), {"actions": {verb: evil}})  # under the design's own verb
    assert hass.data[FILES].screens[other].sidecar["actions"] == {}
    link = await link_for(ws, d)
    await hass.data[DESIGNS].async_update(d["id"], {"name": "Moved"}, d["rev"])  # its tiles may have moved since
    assert hass.data[FILES].screens[await keep("Later", link, own)].sidecar["actions"] == {}


@pytest.mark.usefixtures("confirmed")
async def test_a_screen_kept_before_the_check_stops_acting_and_says_so_one_made_by_hand_does_not(hass, panel_entry):
    unlock = async_mock_service(hass, "lock", "unlock")
    button = {"type": "button", "id": "b", "text": "x", "on": {"tap": "go"}}
    document = {"lumilang": 1, "id": "s", "root": button}
    side = {
        "actions": {"go": [{"action": "lock.unlock", "target": {"entity_id": "lock.front"}}]},
        "bindings": {"spy": "{{ states('lock.front') }}", "t": "sensor.t"},
    }
    folder = hass.data[FILES].folder
    folder.mkdir(parents=True, exist_ok=True)
    kept = {**side, "claim": {"source": "link", "at": "2026-12-01T10:00:00+00:00"}}
    for name, pair in (("kept", kept), ("hand", side)):
        (folder / f"{name}.lumi.json").write_text(json.dumps(document))
        (folder / f"{name}.lumi.yaml").write_text(json.dumps(pair))  # JSON is YAML
    await hass.data[FILES].async_poll()
    issues = ir.async_get(hass)
    assert issues.async_get_issue(DOMAIN, "file_stopped.kept.lumi.json").translation_placeholders == {
        "file": "lumilang/screens/kept.lumi.json"
    }
    assert issues.async_get_issue(DOMAIN, "file_stopped.hand.lumi.json") is None
    assert set(hass.data[FILES].screens["kept.lumi.json"].sidecar["bindings"]) == {"t"}
    for name, calls in (("kept", 0), ("hand", 1)):
        await panel_entry.runtime_data.async_show_file(f"{name}.lumi.json")
        fire(hass, "up/lumilang/emit", {"doc": "s", "v": "go"})
        await hass.async_block_till_done()
        assert len(unlock) == calls
    (folder / "kept.lumi.json").unlink()
    await hass.data[FILES].async_poll()
    assert issues.async_get_issue(DOMAIN, "file_stopped.kept.lumi.json") is None


async def test_a_kept_screen_says_the_glass_it_was_drawn_for(ws, hass, cloud):
    """The list names it for the page to draw it on: as it was kept, else as the history still says it."""
    link = (await ok(ws, type=f"{T}/create", kind="trial", accepted=(await ok(ws, type=f"{T}/preview"))["sha"]))[
        "link_id"
    ]

    async def keep(name: str, board: str) -> None:
        shots = [{**SHOT[0], "board": board}]
        got = await cloud.ask(proto.HISTORY_ADD, link_id=link, document=doc(name, name), renderings=shots, board=board)
        review = await ok(ws, type=f"{C}/review", entry_id=got["result"]["entry_id"])
        await ok(ws, type=f"{C}/apply", claim_id=review["claim_id"], mode="new", name=name)

    async def listed() -> dict:
        return {s["file"]: s["board"] for s in (await ok(ws, type=f"{DOMAIN}/screens/list"))["screens"]}

    await keep("tab", "1280x720")
    await keep("small", "480x320")
    await keep("none", "nope")
    boards = await listed()
    assert {k: boards["tab.lumi.json"][k] for k in ("w", "h", "dpi")} == {"w": 1280, "h": 720, "dpi": 294}
    assert boards["small.lumi.json"] == "dlc35010r" and boards["none.lumi.json"] is None

    side = hass.data[FILES].folder / "tab.lumi.yaml"  # one kept before this: the sidecar has no board
    kept = parse_yaml(side.read_text())
    del kept["claim"]["board"]
    side.write_text(dump(kept))
    await hass.data[FILES].async_poll()
    assert (await listed())["tab.lumi.json"]["w"] == 1280
    hass.data[HISTORY].entries.clear()
    assert (await listed())["tab.lumi.json"] is None
