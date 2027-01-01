"""HA-82: keeping a new version of a kept screen replaces that screen and no other."""

# ruff: noqa: F811  # the fixtures are imported by name, then taken as arguments

from __future__ import annotations

import json

import pytest

from custom_components.lumilang import relay_protocol as proto, screen_edit
from custom_components.lumilang.claim import CLAIMS
from custom_components.lumilang.designs import DESIGNS
from custom_components.lumilang.files import FILES

from .conftest import published
from .test_claim import C, doc, written
from .test_relay import SHOT, call, cloud, ok, ws  # noqa: F401 - the fixtures
from .test_screen_read import connect, files, read


async def review_of(ws, cloud, link: str, text: str, of: str | None = None, **more) -> dict:
    """The review of a version the assistant drew; `of`: the screen it read and changed, whose id it kept."""
    document = doc(text)
    if of:
        document["id"] = (await read(cloud, link, name=of))["documents"][0]["id"]
    got = await cloud.ask(proto.HISTORY_ADD, link_id=link, document=document, renderings=SHOT, **more)
    return await ok(ws, type=f"{C}/review", entry_id=got["result"]["entry_id"])


async def keep(ws, cloud, link: str, text: str, **how) -> dict:
    review = await review_of(ws, cloud, link, text)
    return await ok(ws, type=f"{C}/apply", claim_id=review["claim_id"], **how)


@pytest.fixture
async def link(ws, cloud) -> str:
    """Two kept screens, `assistant` and `abend`."""
    link = await connect(ws)
    await keep(ws, cloud, link, "another screen", mode="new")
    await keep(ws, cloud, link, "abend old", mode="new", name="Abend")
    return link


def text_of(hass, stem: str) -> str:
    return written(hass, stem)[0]["root"]["text"]


@pytest.mark.parametrize("sent", [{}, {"name": "abend"}])  # without a name, as the page sent it before
async def test_the_screen_the_review_named_is_replaced_and_no_other(
    hass, ws, cloud, link, panel_entry, mqtt_mock, sent
):  # @req HA-82
    review = await review_of(ws, cloud, link, "abend new", of="abend")
    assert review["existing"] == ["abend"] and review["named"] is True
    await panel_entry.runtime_data.async_show_file("abend.lumi.json")
    done = await ok(ws, type=f"{C}/apply", claim_id=review["claim_id"], mode="replace", **sent)
    assert [f["stem"] for f in done["files"]] == done["undo"] == ["abend"]
    assert text_of(hass, "assistant") == "another screen" and text_of(hass, "abend") == "abend new"
    await hass.async_block_till_done()
    assert json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0])["root"]["text"] == "abend new"  # its panel
    assert review["same"] is True
    earlier = await ok(ws, type="lumilang/screens/edit", file="abend.lumi.json")
    assert len(earlier["versions"]) == 1
    await ok(ws, type="lumilang/screens/edit_restore", file="abend.lumi.json", version=earlier["versions"][0]["id"])
    assert text_of(hass, "abend") == "abend old"


@pytest.mark.parametrize("what", ["changed", "devices", "removed", "another name"])
async def test_a_screen_that_is_not_as_it_was_shown_is_not_replaced(hass, ws, cloud, link, what):  # @req HA-82
    review = await review_of(ws, cloud, link, "abend new", of="abend")
    folder = hass.data[FILES].folder
    path, side = folder / "abend.lumi.json", folder / "abend.lumi.yaml"
    if what == "changed":
        path.write_text(path.read_text().replace("abend old", "by hand"))
    elif what == "devices":
        side.write_text(side.read_text() + "\n# by hand\n")
    elif what == "removed":
        path.unlink()
        side.unlink()
    before = files(hass)
    name = "assistant" if what == "another name" else "abend"
    reply = await call(ws, type=f"{C}/apply", claim_id=review["claim_id"], mode="replace", name=name)
    assert reply["error"]["code"] == "changed" and files(hass) == before
    assert not screen_edit.versions(folder, "abend.lumi.json")


async def test_a_name_in_use_is_no_reason_to_replace(ws, cloud, link):  # @req HA-82
    other = await connect(ws)
    review = await review_of(ws, cloud, other, "a new idea")
    assert review["existing"] == ["assistant"] and review["same"] is False
    assert review["named"] is False  # the person names it


async def test_a_long_name_is_replaced_as_it_is(hass, ws, cloud, link):  # @req HA-82
    long = "a-kept-screen-whose-name-is-longer-than-30"
    folder = hass.data[FILES].folder
    for end in (".lumi.json", ".lumi.yaml"):
        (folder / f"abend{end}").rename(folder / f"{long}{end}")
    await hass.data[FILES].async_poll()
    review = await review_of(ws, cloud, link, "new", of=long)
    assert review["name"] == long and review["existing"] == [long]
    await ok(ws, type=f"{C}/apply", claim_id=review["claim_id"], mode="replace", name=long)
    assert text_of(hass, long) == "new"


async def test_umlauts_are_written_out_and_a_screen_kept_before_stays_its_own(hass, ws, cloud, link):  # @req HA-82
    done = await keep(ws, cloud, link, "x", mode="new", name="Gr\u00f6\u00dfe K\u00fcche")
    assert done["files"][0]["stem"] == "groesse-kueche"
    spec = {"pages": [{"tiles": [{"entity": "light.kitchen"}]}]}
    design = await hass.data[DESIGNS].async_create({"name": "K\u00fcche", "board": "dlc35010r", "spec": spec})
    await read(cloud, link, name="K\u00fcche")
    review = await review_of(ws, cloud, link, "first", screen="K\u00fcche")
    assert review["name"] == "kueche" and review["existing"] == [] and review["title"] == "K\u00fcche"
    await ok(ws, type=f"{C}/apply", claim_id=review["claim_id"], mode="new", name="K che")  # as it was named before
    review = await review_of(ws, cloud, link, "second", screen="K\u00fcche")
    assert design["id"] and review["name"] == "k-che" and review["existing"] == ["k-che"] and review["same"] is True
    assert review["title"] == "K\u00fcche"
    review = await review_of(ws, cloud, link, "third", of="k-che")  # the kept screen itself, by its design's name
    assert review["name"] == "k-che" and review["title"] == "K\u00fcche"
    review = await review_of(ws, cloud, link, "abend new", of="abend")
    assert review["name"] == "abend" and review["title"] is None  # no design behind it: the page writes it as words


async def test_a_copy_saved_before_is_an_earlier_version_after_a_start(hass, ws, cloud, link):  # @req HA-82
    file, folder = "assistant.lumi.json", hass.data[FILES].folder
    side = (folder / "assistant.lumi.yaml").read_text()
    lost = {"doc": json.dumps(doc("overwritten")), "sidecar": side, "at": "2026-12-30T17:42:00+00:00"}
    claims = hass.data[CLAIMS]
    broken = {"doc": "{}", "at": "never"}  # one that cannot be read does not stop the others, nor the start
    await claims._undo.async_save({"items": {"abend": broken, "assistant": lost}})
    before = written(hass, "assistant")
    for _ in range(2):  # each start: once
        await claims.async_load()
        opened = await ok(ws, type="lumilang/screens/edit", file=file)
        assert [v["at"] for v in opened["versions"]] == [lost["at"]]
    assert written(hass, "assistant") == before  # nothing replaced
    assert claims._items["assistant"] == lost  # nothing deleted
    await ok(ws, type="lumilang/screens/edit_restore", file=file, version=opened["versions"][0]["id"])
    assert text_of(hass, "assistant") == "overwritten"
    assert len(screen_edit.versions(folder, file)) == 2  # the one it was put back over is kept as well


async def test_a_second_screen_of_a_design_is_suggested_by_the_design_s_name(hass, ws, cloud, link):  # @req HA-82
    spec = {"pages": [{"tiles": [{"entity": "light.kitchen"}]}]}
    await hass.data[DESIGNS].async_create({"name": "K\u00fcche", "board": "dlc35010r", "spec": spec})
    await read(cloud, link, name="K\u00fcche")
    for stem in ("kueche", "kueche-2"):
        review = await review_of(ws, cloud, link, f"for {stem}", screen="K\u00fcche")
        done = await ok(ws, type=f"{C}/apply", claim_id=review["claim_id"], mode="new", name="K\u00fcche")
        assert done["files"][0]["stem"] == stem
    review = await review_of(ws, cloud, link, "changed", of="kueche-2")
    assert review["name"] == "kueche-2" and review["title"] == "K\u00fcche"


async def test_a_screen_that_is_gone_gives_no_title(hass, ws, cloud, link):  # @req HA-82
    document = doc("new") | {"id": (await read(cloud, link, name="abend"))["documents"][0]["id"]}
    got = await cloud.ask(proto.HISTORY_ADD, link_id=link, document=document, renderings=SHOT)
    for end in (".lumi.json", ".lumi.yaml"):
        (hass.data[FILES].folder / f"abend{end}").unlink()
    await hass.data[FILES].async_poll()
    review = await ok(ws, type=f"{C}/review", entry_id=got["result"]["entry_id"])
    assert review["name"] == "abend" and review["title"] is None  # the page writes it as words
