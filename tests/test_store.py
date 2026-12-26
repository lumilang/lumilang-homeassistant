"""The store client (HA-30): a fake store over a real socket: success, 404, timeout, oversize, bad document, ETag."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re

import aiohttp
from aiohttp import web
from homeassistant.setup import async_setup_component
from homeassistant.util.yaml import parse_yaml
import pytest
import voluptuous as vol

from custom_components.lumilang import store
from custom_components.lumilang.ai import SETTINGS
from custom_components.lumilang.const import CONF_STORE, DOMAIN
from custom_components.lumilang.files import FILES, SCREENS_DIR, SIDECAR_SCHEMA
from custom_components.lumilang.spec import SpecError

ITEM = "11111111-1111-4111-8111-111111111111"
VER = "22222222-2222-4222-8222-222222222222"
DOC = {"lumilang": 1, "id": "clock", "root": {"type": "label", "id": "a", "text": "12:00"}}


def _blob(doc=DOC) -> bytes:
    return json.dumps(doc).encode()


def _entry(**over):
    return {
        "id": ITEM,
        "title": "Clock",
        "summary": "A clock.",
        "tags": ["clock"],
        "licensed": True,
        "latest": {"id": VER, "seq": 2, "label": "v1.2", "manifest": {"board_classes": ["240x240"]}},
        **over,
    }


class Fake:
    def __init__(self, blob: bytes = b"", items=None):
        self.blob = blob or _blob()
        self.items = [_entry()] if items is None else items
        self.slow = False
        self.status: int | None = None
        self.hits = []
        self.declared = None
        self.tamper = False
        self.state: bytes | None = None
        self.item = ITEM
        self.yanked = None

    async def handle(self, request: web.Request) -> web.StreamResponse:
        self.hits.append((request.path, request.headers.get("If-None-Match")))
        if self.slow:
            import asyncio

            await asyncio.sleep(1)
        if self.status is not None:
            return web.Response(status=self.status)
        if request.path == "/v1/items":
            body = json.dumps({"items": self.items, "next": None})
            tag = '"v1"'
            if request.headers.get("If-None-Match") == tag:
                return web.Response(status=304)
            return web.Response(text=body, headers={"ETag": tag}, content_type="application/json")
        if request.path == f"/v1/versions/{VER}":
            sha = hashlib.sha256(self.blob).hexdigest()
            size = self.declared if self.declared is not None else len(self.blob)
            files = []
            if self.state is not None:
                files = [{"path": "a.state.json", "role": "state", "sha256": hashlib.sha256(self.state).hexdigest()}]
            return web.json_response(
                {
                    "item": {"id": self.item},
                    "label": "v1.2",
                    "seq": 2,
                    "yanked_at": self.yanked,
                    "files": files,
                    "blob": {"sha256": sha, "size": size, "url": "http://evil.invalid/x"},
                }
            )
        if self.state is not None and request.path == f"/v1/blobs/{hashlib.sha256(self.state).hexdigest()}":
            return web.Response(body=self.state)
        if request.path == f"/v1/blobs/{hashlib.sha256(self.blob).hexdigest()}":
            return web.Response(body=self.blob + (b" " if self.tamper else b""))
        return web.json_response({"error": {"code": "not_found"}}, status=404)


@pytest.fixture
async def fake(socket_enabled, aiohttp_server, monkeypatch):
    f = Fake()
    app = web.Application()
    app.router.add_route("GET", "/{tail:.*}", f.handle)
    server = await aiohttp_server(app)
    async with aiohttp.ClientSession() as session:
        monkeypatch.setattr(store, "async_get_clientsession", lambda _hass: session)
        f.base = f"http://{server.host}:{server.port}"
        yield f


async def test_a_list_and_a_design_come_back_checked(hass, fake):
    s = store.Store(hass, fake.base)
    items = await s.async_items()
    assert items == [
        {
            "id": ITEM,
            "version": VER,
            "title": "Clock",
            "summary": "A clock.",
            "boards": ["240x240"],
            "tags": ["clock"],
            "licensed": True,
            "label": "v1.2",
            "seq": 2,
        }
    ]
    assert (await s.async_document(VER))["id"] == "clock"
    assert all(p != "/x" for p, _ in fake.hits), "the blob's address is built here, not taken from the answer"


async def test_the_list_is_kept_and_then_revalidated_by_its_etag(hass, fake, monkeypatch):
    s = store.Store(hass, fake.base)
    await s.async_items()
    await s.async_items()
    assert len(fake.hits) == 1
    monkeypatch.setattr(store, "TTL", 0)
    assert len(await s.async_items()) == 1
    assert fake.hits[-1] == ("/v1/items", '"v1"')


@pytest.mark.parametrize(("status", "code"), [(404, "wrong_address"), (500, "bad_answer"), (302, "bad_answer")])
async def test_a_list_the_address_does_not_give_is_told_from_silence(hass, fake, status, code):
    fake.status = status
    for ask in (store.Store(hass, fake.base).async_items(), store.Store(hass, fake.base).async_list({})):
        with pytest.raises(store.StoreError) as err:
            await ask
        assert err.value.code == code


async def test_a_list_too_large_is_not_called_a_large_design(hass, fake, monkeypatch):
    monkeypatch.setattr(store, "MAX_LIST", 8)
    with pytest.raises(store.StoreError) as err:
        await store.Store(hass, fake.base).async_items()
    assert err.value.code == "bad_answer"


def test_every_refusal_has_its_sentence():
    """A code without one reads as a reason the page does not know, though this integration raised it."""
    root = Path(__file__).resolve().parents[1]
    raised = {
        code
        for path in (root / "custom_components" / "lumilang").glob("store*.py")
        for code in re.findall(r'(?:Store|Install|Ports)Error\("([a-z_]+)"', path.read_text("utf-8"))
    }
    said = json.loads((root / "frontend" / "src" / "i18n" / "en.json").read_text("utf-8"))
    assert "needs_newer" in raised
    assert not {code for code in raised | {"wrong_address"} if f"store.err.{code}" not in said}


async def test_an_unknown_design_is_not_found(hass, fake):
    with pytest.raises(store.StoreError) as err:
        await store.Store(hass, fake.base).async_document("33333333-3333-4333-8333-333333333333")
    assert err.value.code == "not_found"


async def test_a_slow_store_times_out(hass, fake, monkeypatch):
    monkeypatch.setattr(store, "TIMEOUT", aiohttp.ClientTimeout(total=0.2))
    fake.slow = True
    with pytest.raises(store.StoreError) as err:
        await store.Store(hass, fake.base).async_items()
    assert err.value.code == "unreachable"


async def test_a_design_over_the_cap_is_refused_by_its_size_and_by_its_bytes(hass, fake, monkeypatch):
    fake.declared = store.MAX_DOC + 1
    with pytest.raises(store.StoreError) as err:
        await store.Store(hass, fake.base).async_document(VER)
    assert err.value.code == "too_big"
    fake.declared = None
    monkeypatch.setattr(store, "MAX_DOC", 10)  # declared size 10+ is honest here, so the stream cap answers
    fake.blob = _blob()
    with pytest.raises(store.StoreError) as err:
        await store.Store(hass, fake.base).async_document(VER)
    assert err.value.code == "too_big"


async def test_a_document_no_panel_accepts_is_refused(hass, fake):
    fake.blob = _blob({"lumilang": 2, "id": "x", "root": {}})
    with pytest.raises(store.StoreError) as err:
        await store.Store(hass, fake.base).async_document(VER)
    assert err.value.code == "bad_document"


async def test_a_design_in_an_older_document_format_is_refused_and_the_log_says_why(hass, fake, caplog):
    """A design published before `facet` became `lumilang`: the card names the code, the log the reason."""
    fake.blob = _blob({"facet": 1, "id": "clock", "root": {"type": "label", "id": "a", "text": "12:00"}})
    with pytest.raises(store.StoreError) as err:
        await store.Store(hass, fake.base).async_document(VER)
    assert err.value.code == "bad_document"
    said = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert any("cannot be read" in m and "'lumilang' must be 1" in m and ITEM in m for m in said), said


async def test_bytes_that_do_not_hash_to_their_address_are_refused(hass, fake):
    fake.tamper = True
    with pytest.raises(store.StoreError) as err:
        await store.Store(hass, fake.base).async_document(VER)
    assert err.value.code == "hash"


async def test_entries_over_the_cap_or_malformed_are_dropped(hass, fake):
    fake.items = [_entry(), {"id": "nope"}, *[_entry() for _ in range(store.MAX_ENTRIES + 5)]]
    assert len(await store.Store(hass, fake.base).async_items()) == store.MAX_ENTRIES


@pytest.mark.parametrize("typed", ["", "ftp://x", "not a url", "https://"])
def test_only_an_http_address_is_a_store(typed):
    assert store.base_of(typed) is None


async def test_the_picker_asks_through_the_websocket(hass, fake, hass_ws_client):
    assert await async_setup_component(hass, DOMAIN, {})
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/designs/store"})
    assert (await client.receive_json())["result"] == {"state": "off", "items": []}
    await hass.data[SETTINGS].async_set(**{CONF_STORE: fake.base})
    await client.send_json_auto_id({"type": f"{DOMAIN}/designs/store"})
    got = (await client.receive_json())["result"]
    assert got["state"] == "ok" and got["items"][0]["title"] == "Clock"
    await hass.data[SETTINGS].async_set(**{CONF_STORE: "http://127.0.0.1:9"})
    await client.send_json_auto_id({"type": f"{DOMAIN}/designs/store"})
    assert (await client.receive_json())["result"]["state"] == "offline"


async def test_the_store_address_is_one_setting_for_every_panel(hass, mqtt_mock, panel_entry, hass_storage):
    assert await async_setup_component(hass, DOMAIN, {})
    for answer, want in (({CONF_STORE: "https://store.example"}, "https://store.example"), ({}, None)):
        result = await hass.config_entries.options.async_init(panel_entry.entry_id)
        result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "store"})
        result = await hass.config_entries.options.async_configure(result["flow_id"], answer)
        assert result["type"] == "create_entry" and CONF_STORE not in panel_entry.options
        assert hass_storage[f"{DOMAIN}.settings"]["data"].get(CONF_STORE) == want


# --- a store design on a panel (HA-76) ---------------------------------------------------------------------------

PANEL = "disp-b2"
SAMPLE = {"temp": 21.5}


def _screens(hass) -> Path:
    return Path(hass.config.path(*SCREENS_DIR))


async def _install(hass, client, fake, name="Clock", panel=PANEL, version=VER):
    await hass.data[SETTINGS].async_set(**{CONF_STORE: fake.base})
    await client.send_json_auto_id(
        {
            "type": f"{DOMAIN}/designs/store_install",
            "item": ITEM,
            "version": version,
            "panel_id": panel,
            "name": name,
        }
    )
    return await client.receive_json()


@pytest.fixture
async def ready(hass, mqtt_mock, panel_entry, hass_ws_client):
    assert await async_setup_component(hass, DOMAIN, {})
    return await hass_ws_client(hass)


def _names(hass) -> list[str]:
    folder = _screens(hass)
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


async def test_install_writes_the_pair_pins_it_and_shows_it(hass, fake, ready, panel_entry):
    fake.state = json.dumps(SAMPLE).encode()
    got = await _install(hass, ready, fake)
    result = got["result"]
    assert result["file"] == "clock.lumi.json" and result["sidecar"] == "clock.lumi.yaml"
    assert result["shown"] is True and result["problem"] is None and result["replaced"] is False
    assert result["sample_values"] is True and result["panel_id"] == PANEL
    assert _names(hass) == ["clock.lumi.json", "clock.lumi.yaml"]
    folder = _screens(hass)
    assert (folder / "clock.lumi.json").read_bytes() == fake.blob
    side = parse_yaml((folder / "clock.lumi.yaml").read_text())
    assert side == {
        "store": {
            "item": ITEM,
            "version": VER,
            "sha256": hashlib.sha256(fake.blob).hexdigest(),
            "label": "v1.2",
            "seq": 2,
        },
        "state": SAMPLE,
    }
    assert panel_entry.runtime_data.file == "clock.lumi.json"
    assert hass.data[FILES].screens["clock.lumi.json"].sidecar["store"]["version"] == VER
    await ready.send_json_auto_id({"type": f"{DOMAIN}/designs/store"})
    (entry,) = (await ready.receive_json())["result"]["items"]
    assert entry["installed"]["file"] == "clock.lumi.json" and entry["installed"]["version"] == VER


async def test_an_install_without_sample_values_has_an_empty_state(hass, fake, ready):
    assert (await _install(hass, ready, fake))["result"]["shown"] is True
    assert parse_yaml((_screens(hass) / "clock.lumi.yaml").read_text())["state"] == {}


async def test_the_same_item_installs_again_over_its_own_files(hass, fake, ready):
    await _install(hass, ready, fake)
    assert (await _install(hass, ready, fake))["result"]["replaced"] is True


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"tamper": True}, "hash"),
        ({"declared": store.MAX_DOC + 1}, "too_big"),
        ({"item": "33333333-3333-4333-8333-333333333333"}, "not_found"),
        ({"yanked": "2026-01-01T00:00:00Z"}, "yanked"),
        ({"blob": _blob({"lumilang": 2, "id": "x", "root": {}})}, "bad_document"),
    ],
)
async def test_bytes_the_store_cannot_vouch_for_are_never_written(hass, fake, ready, change, code):
    for k, v in change.items():
        setattr(fake, k, v)
    got = await _install(hass, ready, fake)
    assert got["error"]["code"] == code
    assert _names(hass) == []


async def test_a_hand_made_file_of_that_name_is_never_overwritten(hass, fake, ready):
    folder = _screens(hass)
    folder.mkdir(parents=True)
    mine = '{"lumilang": 1, "id": "mine", "root": {"type": "label", "id": "a", "text": "mine"}}'
    (folder / "clock.lumi.json").write_text(mine)
    assert (await _install(hass, ready, fake))["error"]["code"] == "name_taken"
    assert (folder / "clock.lumi.json").read_text() == mine
    other = {"item": "44444444-4444-4444-8444-444444444444", "version": VER, "sha256": "a" * 64}
    (folder / "clock.lumi.yaml").write_text(json.dumps({"store": other}))
    assert (await _install(hass, ready, fake))["error"]["code"] == "name_taken"
    (folder / "clock.lumi.json").unlink()
    (folder / "clock.lumi.yaml").unlink()
    (folder / "clock.yaml").write_text("title: Clock\ntiles: []\n")
    assert (await _install(hass, ready, fake))["error"]["code"] == "name_taken"
    assert _names(hass) == ["clock.yaml"]


async def test_a_typed_name_cannot_leave_the_folder_or_the_charset(hass, fake, ready):
    assert (await _install(hass, ready, fake, name="../../Évil Name!.x"))["result"]["file"] == "vil-name-x.lumi.json"
    assert (await _install(hass, ready, fake, name="///"))["result"]["file"] == f"store-{ITEM[:8]}.lumi.json"
    assert all(re.fullmatch(r"[a-z0-9-]+\.lumi\.(json|yaml)", n) for n in _names(hass))


async def test_an_unknown_panel_or_no_store_writes_nothing(hass, fake, ready):
    assert (await _install(hass, ready, fake, panel="nope"))["error"]["code"] == "no_panel"
    await hass.data[SETTINGS].async_set(**{CONF_STORE: None})
    await ready.send_json_auto_id(
        {"type": f"{DOMAIN}/designs/store_install", "item": ITEM, "version": VER, "panel_id": PANEL, "name": "x"}
    )
    assert (await ready.receive_json())["error"]["code"] == "no_store"
    assert _names(hass) == []


async def test_install_is_for_admins(hass, fake, mqtt_mock, panel_entry, hass_ws_client, hass_read_only_access_token):
    assert await async_setup_component(hass, DOMAIN, {})
    client = await hass_ws_client(hass, hass_read_only_access_token)
    assert (await _install(hass, client, fake))["error"]["code"] == "unauthorized"
    assert _names(hass) == []


async def test_a_screen_that_cannot_be_shown_stays_written_and_says_why(hass, fake, ready, panel_entry, monkeypatch):
    async def refuse(name, **_):
        raise SpecError("no valid screen file; see Settings → Repairs")

    monkeypatch.setattr(panel_entry.runtime_data, "async_show_file", refuse)
    result = (await _install(hass, ready, fake))["result"]
    assert result["shown"] is False and "Repairs" in result["problem"]
    assert _names(hass) == ["clock.lumi.json", "clock.lumi.yaml"]


async def test_the_list_keeps_what_was_installed_across_a_revalidation(hass, fake, ready, monkeypatch):
    await _install(hass, ready, fake)
    monkeypatch.setattr(store, "TTL", 0)
    for _ in range(2):
        await ready.send_json_auto_id({"type": f"{DOMAIN}/designs/store"})
        (entry,) = (await ready.receive_json())["result"]["items"]
        assert entry["installed"]["version"] == VER
    assert fake.hits[-1][1] == '"v1"'


def test_a_pin_that_is_not_a_hash_is_not_a_sidecar():
    with pytest.raises(vol.Invalid):
        SIDECAR_SCHEMA({"store": {"item": ITEM, "version": VER, "sha256": "abc"}})
