"""The conversation with the person's AI, kept beside a design or a drawn card: whole, private to Home Assistant, gone
with the design, and no reason for an older or a newer release to read anything else differently.  @req HA-321"""

import base64
import json
from pathlib import Path
from unittest.mock import patch

from homeassistant.helpers.storage import Store
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumilang import draft, talks
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.designs import DESIGNS
from custom_components.lumilang.install import INSTALLS
from custom_components.lumilang.talks import TALKS, Talks

from .test_draft import Ai, answer, asking, dashboard, home, ws  # noqa: F401
from .test_photos import jpeg

PAGES = [{"title": "Sofa", "tiles": [{"entity": "light.sofa", "size": "1x1"}]}]


@pytest.fixture
async def say(home, ws):  # noqa: F811
    client = await ws()

    async def send(command, **more):
        await client.send_json_auto_id({"type": f"{DOMAIN}/{command}", **more})
        got = await client.receive_json()
        return got["result"] if got["success"] else got["error"]

    return send


async def _design(hass, name="Hall"):
    return (await hass.data[DESIGNS].async_create({"name": name, "spec": {"pages": PAGES}}))["id"]


async def _asked(say, of, wish, state="made", **more):
    begun = await say("talk/ask", of=of, wish=wish, ai="Claude")
    assert (await say("talk/done", **begun, state=state, **more)) == {"kept": True}
    return begun


async def test_every_turn_is_there_after_a_restart(home, say):  # noqa: F811
    of, small = await _design(home), base64.b64encode(jpeg(200, 150)).decode()
    begun = await say("talk/ask", of=of, wish="a lamp", ai="Claude", photos=[small])
    await say("talk/done", **begun, state="made", said="One lamp.", seen="A sketch.", pages=PAGES, header="title")
    await _asked(say, of, "a camera", "failed", said="Your AI sent no design.")
    await say("talk/ask", of=of, wish="a fan")  # the page was closed before an answer came
    await _asked(say, of, "a blind", pages=PAGES)
    again = Talks(home)
    await home.data[TALKS]._store.async_save({"talks": home.data[TALKS]._index})
    await again.async_load()
    for got in (await say("talk/get", of=of), await again.async_get(of)):
        assert [(t["wish"], t["state"], t.get("n")) for t in got["turns"]] == [
            ("a lamp", "made", 1),
            ("a camera", "failed", None),
            ("a fan", "asked", None),
            ("a blind", "made", 2),
        ]
        first = got["turns"][0]
        assert (first["said"], first["seen"]) == ("One lamp.", "A sketch.")
        assert (first["ai"], first["kind"]) == ("Claude", "page")
        assert first["photos"] == [small] and "version" not in first and got["dropped"] == 0
    opened = await say("talk/open", **begun)
    assert opened == {"pages": PAGES, "header": "title"}
    await say("talk/ask", of=of, back=1)
    last = (await say("talk/get", of=of))["turns"]
    assert last[-1]["state"] == "back" and last[-1]["back"] == 1 and last[3]["kind"] == "page"  # the later one stays


async def test_a_card_keeps_its_conversation_through_every_change(home, asking, say):  # noqa: F811
    begun = await say("talk/ask", wish="lamp")  # a first request: there is no screen it could be about yet
    first = (await asking(Ai(answer(note="A lamp."))))[-1]["made"]["screen"]
    await say("talk/done", **begun, state="made", said="A lamp.", draft=first)
    second = (await asking(Ai(answer(title="Bigger")), "bigger", draft=first))[-1]["made"]["screen"]
    later = await _asked(say, second, "bigger", draft=second)
    assert later["talk"] == begun["talk"]  # the new draft id leads to the same conversation
    back = await say("talk/open", **begun, draft=second)
    assert back["pages"][0]["tiles"][0]["made"]["draft"] == back["draft"]
    steps = home.data[draft.DRAFTS]._drafts[back["draft"]]["steps"]
    assert [s["answer"]["title"] for s in steps] == ["Sofa", "Bigger", "Sofa"]  # one step back is the later one
    got = await say("talk/get", of=back["draft"])
    assert [(t["wish"], t["kind"]) for t in got["turns"]] == [("lamp", "drawn"), ("bigger", "drawn")]


async def test_a_drawing_from_before_begins_with_the_requests_it_remembers(home, asking, say):  # noqa: F811
    first = (await asking(Ai(answer(note="A lamp.")), "lamp"))[-1]["made"]["screen"]
    second = (await asking(Ai(answer(title="Bigger")), "bigger", draft=first))[-1]["made"]["screen"]
    assert home.data[TALKS]._index == {}  # as an older release left it
    got = await say("talk/get", of=second)
    assert [(t["wish"], t["said"], t["n"]) for t in got["turns"]] == [("lamp", "A lamp.", 1), ("bigger", "n", 2)]
    assert "draft" in await say("talk/open", talk=got["talk"], turn=got["turns"][0]["id"])
    plain = await _design(home)
    assert await say("talk/get", of=plain) == {"talk": None, "turns": [], "dropped": 0}


async def test_it_goes_with_its_design_and_can_be_cleared_alone(home, say, hass_storage):  # noqa: F811
    one, two = await _design(home), await _design(home, "Attic")
    a, b = await _asked(say, one, "a lamp", pages=PAGES), await _asked(say, two, "a fan", pages=PAGES)
    assert f"{DOMAIN}.ai_talk.{a['talk']}" in hass_storage
    await say("designs/delete", design_id=one)
    assert f"{DOMAIN}.ai_talk.{a['talk']}" not in hass_storage and (await say("talk/get", of=one))["turns"] == []
    await say("talk/clear", talk=b["talk"])
    assert f"{DOMAIN}.ai_talk.{b['talk']}" not in hass_storage and two in home.data[DESIGNS]
    assert (await say("talk/done", **b, state="made")) == {"kept": False}  # an answer that comes after that


async def test_a_cleared_conversation_does_not_come_back_from_the_cards_own_steps(home, asking, say, hass_storage):  # noqa: F811
    first = (await asking(Ai(answer(note="PRIVATE NOTE")), "PRIVATE WORDS"))[-1]["made"]["screen"]
    before = await say("draft/get", draft=first)
    assert before["note"] == "PRIVATE NOTE"
    got = await say("talk/get", of=first)
    await say("talk/clear", talk=got["talk"])
    assert (await say("talk/get", of=first))["turns"] == []
    assert "PRIVATE" not in json.dumps(home.data[draft.DRAFTS]._drafts)
    assert "PRIVATE" not in json.dumps(hass_storage[f"{DOMAIN}.drafts"])
    assert await say("draft/get", draft=first) == before | {"note": ""}  # the card itself is as it was
    again = await _asked(say, first, "bigger")
    assert [t["wish"] for t in (await say("talk/get", of=first))["turns"]] == ["bigger"]
    assert again["talk"] == got["talk"]


async def test_no_word_of_it_is_in_what_leaves_or_in_the_design(home, say, hass_storage):  # noqa: F811
    of = await _design(home)
    await _asked(say, of, "SECRET WISH", said="SECRET ANSWER", pages=PAGES)
    store = home.data[DESIGNS]
    copy = await store.async_duplicate(of)
    assert (await say("talk/get", of=copy["id"]))["turns"] == []
    assert "SECRET" not in store.export_yaml(of) + json.dumps([store.get(of), await say("designs/list")], default=str)
    holds = {k for k, v in hass_storage.items() if "SECRET" in json.dumps(v, default=str)}
    assert len(holds) == 1 and next(iter(holds)).startswith(f"{DOMAIN}.ai_talk.")  # nothing an older release reads


async def test_over_the_limit_the_oldest_versions_go_first_and_it_is_said(home, say):  # noqa: F811
    of = await _design(home)
    with patch.object(talks, "BYTES", 6000):
        for n in range(8):
            await _asked(say, of, f"wish {n}", pages=[{"title": "x" * 1200, "tiles": []}])
        got = await say("talk/get", of=of)
        assert [t["wish"] for t in got["turns"]] == [f"wish {n}" for n in range(8)]  # every word is still there
        assert got["turns"][0]["lost"] is True and "kind" not in got["turns"][0] and got["turns"][-1]["kind"] == "page"
        assert await say("talk/open", talk=got["talk"], turn=got["turns"][0]["id"]) is None
    with patch.object(talks, "TURNS", 3):
        await _asked(say, of, "one more")
        got = await say("talk/get", of=of)
        assert len(got["turns"]) == 3 and got["dropped"] == 6


async def test_a_draft_nobody_kept_takes_its_conversation_along_after_a_week(home, asking, say):  # noqa: F811
    screens = [(await asking(Ai(answer())))[-1]["made"]["screen"] for _ in range(2)]
    for screen in screens:
        await _asked(say, screen, "lamp", draft=screen)
    dashboard(home, screens[0])
    for entry in [*home.data[draft.DRAFTS]._drafts.values(), *home.data[TALKS]._index.values()]:
        entry["at"] = "2020-01-01"
    await home.data[draft.DRAFTS].async_keep()
    assert home.data[TALKS].find(screens[0]) and not home.data[TALKS].find(screens[1])


async def test_a_page_in_an_older_version_can_still_be_changed_with_ai(home, asking, say):  # noqa: F811
    screen = (await asking(Ai(answer())))[-1]["made"]["screen"]
    page = (await say("draft/page", draft=screen))["page"]
    of = await _design(home)
    await _asked(say, of, "a drawing", pages=[page])
    home.data[draft.DRAFTS]._drafts[screen]["at"] = "2020-01-01"
    dashboard(home, "d" + "0" * 16)
    await home.data[draft.DRAFTS].async_keep()
    assert await home.data[draft.DRAFTS].async_get(screen)


async def test_only_an_administrator_reads_it(home, say, hass_admin_user):  # noqa: F811
    of = await _design(home)
    begun = await _asked(say, of, "a lamp", pages=PAGES)
    hass_admin_user.groups = []
    talk = {"talk": begun["talk"]}
    for command, more in (("get", {"of": of}), ("open", begun), ("clear", talk), ("ask", {"of": of})):
        assert (await say(f"talk/{command}", **more))["code"] == "unauthorized"


async def test_the_file_is_private(home, say):  # noqa: F811
    with patch.object(Store, "__init__", autospec=True, side_effect=Store.__init__) as made:
        home.data[TALKS]._file("0" * 16)
    assert made.call_args.kwargs["private"] is True


@pytest.mark.parametrize("running", [True, False])
async def test_removing_lumilang_deletes_every_conversation(home, asking, say, hass_storage, running):  # noqa: F811
    of = await _design(home)
    await _asked(say, of, "a secret wish", pages=PAGES)
    made = (await asking(Ai(answer()), wish="a secret card"))[-1]["made"]["screen"]
    assert (await say("talk/get", of=made))["turns"]
    await home.data[TALKS]._store.async_save({"talks": home.data[TALKS]._index})
    await home.data[draft.DRAFTS]._store.async_save(home.data[draft.DRAFTS]._drafts)
    await Store(home, 1, f"{DOMAIN}.ai_talk.{'a' * 16}").async_save({"turns": []})  # one the index lost
    for key in hass_storage:  # the tests keep storage in memory: the names as they are on the disk
        await home.async_add_executor_job(Path(home.config.path(".storage", key)).touch)
    MockConfigEntry(domain=DOMAIN, data={"kind": "hub"}, title="Another").add_to_hass(home)
    other, last = home.config_entries.async_entries(DOMAIN)

    def kept():
        return [k for k, v in hass_storage.items() if k.startswith(f"{DOMAIN}.ai_talk") or "secret" in json.dumps(v)]

    await home.config_entries.async_remove(other.entry_id)
    assert len(kept()) == 5  # the index, three conversations, the drawings: LumiLang is still there
    if not running:
        for key in (TALKS, draft.DRAFTS):
            home.data.pop(key)
    await home.config_entries.async_remove(last.entry_id)
    await home.async_block_till_done()
    assert not kept()
    if running:
        assert (await say("talk/get", of=of))["turns"] == [] == (await say("talk/get", of=made))["turns"]


@pytest.mark.parametrize("fails", ["the deletion", "one file", "the login"])
async def test_an_error_while_removing_stops_neither_the_login_nor_the_deletion(home, say, hass_storage, caplog, fails):  # noqa: F811
    of = await _design(home)
    await _asked(say, of, "a wish", pages=PAGES)
    talk_id = home.data[TALKS].find(of)
    await home.data[TALKS]._store.async_save({"talks": home.data[TALKS]._index})
    for entry in home.config_entries.async_entries(DOMAIN):
        home.config_entries._entries.pop(entry.entry_id)  # only the panel is left
    panel = MockConfigEntry(domain=DOMAIN, unique_id="dfp_1", data={"panel_id": "dfp_1", "transport": "ha"})
    panel.add_to_hass(home)
    done, remove, wipe = [], Store.async_remove, Talks.async_wipe

    async def revoke(*_):
        done.append("login")
        if fails == "the login":
            raise OSError("no broker")

    async def delete(self):
        done.append("talks")
        if fails == "the deletion":
            raise OSError("disk")
        await wipe(self)

    async def file(self):
        if fails == "one file" and self.key.endswith(talk_id):
            raise OSError("disk")
        await remove(self)

    with (
        patch.object(home.data[INSTALLS], "async_revoke", revoke),
        patch.object(Talks, "async_wipe", delete),
        patch.object(Store, "async_remove", file),
    ):
        await home.config_entries.async_remove(panel.entry_id)
    assert done == ["login", "talks"]  # what can still be used from outside goes first
    left = {k for k in hass_storage if k.startswith(f"{DOMAIN}.ai_talk")}
    assert (f"{DOMAIN}.ai_talks" in left) == (fails == "the deletion")
    assert (f"{DOMAIN}.ai_talk.{talk_id}" in left) == (fails != "the login")
    expected = {
        "the deletion": "were not all deleted",
        "one file": "please delete it yourself",
        "the login": "no broker",
    }
    assert expected[fails] in caplog.text


async def test_clearing_before_the_drawings_are_read_loses_none(home, asking):  # noqa: F811
    made = (await asking(Ai(answer()), wish="a lamp"))[-1]["made"]["screen"]
    old = home.data[draft.DRAFTS]
    await old._store.async_save(old._drafts)
    again = draft.Drafts(home)
    await again.async_forget({made})
    assert made in again._drafts and again._drafts[made]["steps"][-1]["wish"] == ""
