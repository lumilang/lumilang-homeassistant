"""The browser panel's renderer: shipped in vendor/, checked, unpacked once, served, never fetched."""

from __future__ import annotations

import gzip
import hashlib
import io
import json
from pathlib import Path
import tarfile

from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumilang import frontend
from custom_components.lumilang.const import (
    CONF_ANNOUNCE,
    CONF_PANEL_ID,
    CONF_TRANSPORT,
    DOMAIN,
    TRANSPORT_VIRTUAL,
    WS_BUNDLE,
)

from .conftest import ANNOUNCE

VID = "v40127395"
TEXT = Path(frontend.HERE / "text.json")


def tarball(fw: str, gpu: tuple[str, ...] = (), **override: bytes) -> bytes:
    """What mkwebsim.py --bundle packs: FILES (and `gpu`, of GPU_FILES), and bundle.json naming each one's sha256."""
    files = {
        "render.wasm": b"\0asm" + fw.encode(),
        "wasi.js": b"w",
        "contexts.js": b"c",
        "pictures.js": b"i",
        "panel.js": b"p",
        "LICENSES": b"l",
    }
    files |= {name: name.encode() for name in gpu}
    meta = {"fw": fw, "files": {n: {"sha256": hashlib.sha256(b).hexdigest()} for n, b in files.items()}}
    files = {**files, "bundle.json": json.dumps(meta).encode(), **override}
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return gzip.compress(out.getvalue())


@pytest.fixture
def ship(tmp_path, monkeypatch):
    """Ship `blob` as vendor/virtual-panel.tgz, pinned by its sha256 unless `sha` says otherwise."""

    def put(blob: bytes, sha: str | None = None) -> None:
        path = tmp_path / "virtual-panel.tgz"
        path.write_bytes(blob)
        monkeypatch.setattr(frontend, "TGZ", path)
        monkeypatch.setattr(frontend, "VIRTUAL_SHA256", sha or hashlib.sha256(blob).hexdigest())

    return put


@pytest.fixture
async def ws(hass, hass_ws_client, mqtt_mock):
    assert await async_setup_component(hass, DOMAIN, {})
    virtual = MockConfigEntry(
        domain=DOMAIN,
        unique_id=VID,
        data={CONF_PANEL_ID: VID, CONF_TRANSPORT: TRANSPORT_VIRTUAL, CONF_ANNOUNCE: {"v": 1, "id": VID}},
    )
    virtual.add_to_hass(hass)
    assert await hass.config_entries.async_setup(virtual.entry_id)
    await hass.async_block_till_done()
    return await hass_ws_client(hass)


async def bundle(ws, panel_id: str = VID) -> dict:
    await ws.send_json_auto_id({"type": WS_BUNDLE, "panel_id": panel_id})
    return await ws.receive_json()


async def test_unpacked_once_checked_and_served(hass, ws, aioclient_mock, hass_client, ship):
    ship(tarball(frontend.VIRTUAL_FW))
    reply = await bundle(ws)
    assert reply["success"], reply
    assert reply["result"]["fw"] == frontend.VIRTUAL_FW
    url = reply["result"]["url"]
    served = await (await hass_client()).get(url + "render.wasm")
    assert served.status == 200 and await served.read() == b"\0asm" + frontend.VIRTUAL_FW.encode()
    # Gzipped to a browser that takes it (the editor's glass waits for this download), the same bytes once inflated.
    zipped = await (await hass_client()).get(url + "render.wasm", headers={"Accept-Encoding": "gzip"})
    assert zipped.headers["Content-Encoding"] == "gzip"
    assert await zipped.read() == b"\0asm" + frontend.VIRTUAL_FW.encode()
    assert (await bundle(ws))["result"]["url"] == url
    assert aioclient_mock.call_count == 0


async def test_the_card_and_its_strings_are_cached_by_the_browser(hass, ws, hass_client):
    for name in ("lumilang.js", "displays.js", "text.json"):
        served = await (await hass_client()).get(f"{frontend.STATIC}/frontend/{name}")
        assert served.status == 200 and "max-age" in served.headers["Cache-Control"], name


async def test_the_cache_needs_no_network_after_a_restart(hass, ws, aioclient_mock, ship):
    ship(tarball(frontend.VIRTUAL_FW))
    assert (await bundle(ws))["success"]
    hass.data[frontend.BUNDLES] = frontend.Bundles(hass)  # a restarted HA's
    aioclient_mock.clear_requests()
    assert (await bundle(ws))["success"]
    assert aioclient_mock.call_count == 0


async def test_a_folder_unpacked_before_gzip_gets_its_gz(hass, ws, aioclient_mock, ship):
    ship(tarball(frontend.VIRTUAL_FW))
    assert (await bundle(ws))["success"]
    folder = hass.data[frontend.BUNDLES].root / frontend.VIRTUAL_FW.replace("+", "_")
    (folder / "render.wasm.gz").unlink()  # as an older copy of the integration left it
    hass.data[frontend.BUNDLES] = frontend.Bundles(hass)
    assert (await bundle(ws))["success"]
    assert gzip.decompress((folder / "render.wasm.gz").read_bytes()) == (folder / "render.wasm").read_bytes()


async def test_the_editors_bundle_says_it_has_no_2x_renderer_so_none_is_asked_for(hass, ws, ship):
    ship(tarball(frontend.VIRTUAL_FW))
    await ws.send_json_auto_id({"type": f"{DOMAIN}/designs/preview_bundle"})
    reply = await ws.receive_json()
    assert reply["success"], reply
    assert reply["result"]["x2"] is False and reply["result"]["url"].endswith("/")


async def test_a_bundle_with_the_gpu_modes_is_served_whole(hass, ws, aioclient_mock, hass_client, ship):
    ship(tarball(frontend.VIRTUAL_FW, frontend.GPU_FILES))
    reply = await bundle(ws)
    assert reply["success"], reply
    for name in frontend.GPU_FILES:
        served = await (await hass_client()).get(reply["result"]["url"] + name)
        assert served.status == 200 and await served.read() == name.encode(), name
    zipped = await (await hass_client()).get(
        reply["result"]["url"] + "render.list.wasm", headers={"Accept-Encoding": "gzip"}
    )
    assert zipped.headers["Content-Encoding"] == "gzip"


@pytest.mark.parametrize(
    ("blob", "why"),
    [
        (lambda fw: tarball(fw, **{"panel.js": b"changed"}), "differs from its bundle.json"),
        (lambda fw: tarball(fw, **{"../escape": b"x"}), "does not hold exactly"),
        (lambda fw: tarball(fw, ("render.list.wasm", "draw_mode.js")), "does not hold exactly"),
        (lambda fw: tarball("0.0.1"), "differs from its bundle.json"),
        (lambda fw: tarball(fw, **{"bundle.json": b"{}"}), "differs from its bundle.json"),
        (lambda fw: b"not a tarball", "virtual panel"),
    ],
    ids=["file_not_bundle_json", "extra_member", "part_of_the_gpu_files", "other_fw", "empty_bundle_json", "not_gzip"],
)
async def test_a_tarball_that_is_not_what_it_says_is_refused(hass, ws, aioclient_mock, blob, why, ship):
    ship(blob(frontend.VIRTUAL_FW))
    reply = await bundle(ws)
    assert not reply["success"] and why in reply["error"]["message"]
    root = hass.data[frontend.BUNDLES].root
    assert not await hass.async_add_executor_job(lambda: any(root.glob("*/panel.js")))


async def test_a_tarball_not_the_pinned_sha_is_refused(hass, ws, ship):
    ship(tarball(frontend.VIRTUAL_FW), sha="0" * 64)
    reply = await bundle(ws)
    assert not reply["success"] and "not the pinned one" in reply["error"]["message"]


async def test_the_shipped_renderer_is_the_pinned_one(hass, ws, aioclient_mock, hass_client):
    """vendor/virtual-panel.tgz as installed: it unpacks, names VIRTUAL_FW and is served, with no network."""
    reply = await bundle(ws)
    assert reply["success"], reply
    client = await hass_client()
    meta = json.loads(await (await client.get(reply["result"]["url"] + "bundle.json")).read())
    assert meta["fw"] == frontend.VIRTUAL_FW
    served = await client.get(reply["result"]["url"] + "draw_mode.js")
    assert reply["result"]["drawing_modes"] is (served.status == 200), "the page asks for draw_mode.js by this answer"
    assert aioclient_mock.call_count == 0


@pytest.mark.parametrize("fw", ["..", ".", "../../x", "0.9.9"])
async def test_a_board_is_drawn_with_the_shipped_renderer(hass, ws, aioclient_mock, mqtt_mock, fw, ship):
    """A board's fw is what it announced: never a folder HA serves; the live view names it when it differs."""
    root = hass.data[frontend.BUNDLES].root
    await hass.async_add_executor_job(lambda: root.mkdir(parents=True, exist_ok=True))  # and .storage above it
    board = MockConfigEntry(
        domain=DOMAIN,
        unique_id=ANNOUNCE["id"],
        data={CONF_PANEL_ID: ANNOUNCE["id"], CONF_TRANSPORT: "ha_mqtt", CONF_ANNOUNCE: {**ANNOUNCE, "fw": fw}},
    )
    board.add_to_hass(hass)
    assert await hass.config_entries.async_setup(board.entry_id)
    ship(tarball(frontend.VIRTUAL_FW))
    result = (await bundle(ws, ANNOUNCE["id"]))["result"]
    assert result["fw"] == frontend.VIRTUAL_FW
    assert result["board_fw"] == (fw if fw == "0.9.9" else None)
    assert result["display"]["w"] == ANNOUNCE["display"]["w"]


async def test_an_unknown_panel_gets_nothing(hass, ws, aioclient_mock):
    reply = await bundle(ws, "v00000000")
    assert reply["error"]["code"] == "not_added"
    assert aioclient_mock.call_count == 0


def test_the_page_speaks_german():
    text = json.loads(TEXT.read_text())
    assert set(text) == {"en", "de"} and set(text["de"]) == set(text["en"])


async def test_the_editor_s_glass_gets_the_shipped_renderer(hass, ws, aioclient_mock):
    """The editor, the wizard's previews and Try it ask designs/preview_bundle: the shipped renderer, offline."""
    await ws.send_json_auto_id({"type": f"{DOMAIN}/designs/preview_bundle"})
    reply = await ws.receive_json()
    assert reply["success"], reply
    assert reply["result"]["fw"] == frontend.VIRTUAL_FW and reply["result"]["url"].endswith("/")
    assert aioclient_mock.call_count == 0


async def test_a_copy_without_the_page_says_so_in_repairs_and_the_issue_closes_itself(hass, monkeypatch):
    from homeassistant.helpers import issue_registry as ir

    from custom_components.lumilang.const import PAGE_BUILT

    monkeypatch.setattr(frontend, "_read_page", lambda: None)
    assert await async_setup_component(hass, DOMAIN, {})
    issue = ir.async_get(hass).async_get_issue(DOMAIN, frontend.PAGE_ISSUE)
    assert issue and issue.severity is ir.IssueSeverity.ERROR and not issue.is_fixable
    assert issue.translation_key == "page_not_built" and hass.data[PAGE_BUILT] is False
    assert issue.translation_placeholders == {"releases_url": frontend.RELEASES_URL}
    monkeypatch.setattr(frontend, "_read_page", lambda: b"page")  # the release installed, Home Assistant restarted
    await frontend.async_setup(hass)
    assert ir.async_get(hass).async_get_issue(DOMAIN, frontend.PAGE_ISSUE) is None and hass.data[PAGE_BUILT] is True
