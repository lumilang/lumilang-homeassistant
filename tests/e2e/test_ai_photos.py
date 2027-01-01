"""Photos for the person's own AI, and the conversation with it, in real Home Assistant and a browser: the picture the
person chose is made smaller by the editor, handed through Home Assistant's own ai_task component to the stub entity of
harness/config's e2e_agent, and nothing of its file stays; what was asked is there after a reload, and an older version
can be gone back to. @req HA-320 HA-321
"""

from __future__ import annotations

import base64
import json
import re

from .fixtures import wait_for
from .test_ai_page import Agent, agent, mine  # noqa: F401 - fixtures
from .test_usability import _home
from .test_virtual_panel import chrome  # noqa: F401 - a fixture

SEEN = "A sketch with one big fan."
FAN = {"pages": [{"tiles": [{"entity": "fan.ceiling", "size": "2x1"}]}], "note": "One big fan.", "seen": SEEN}


def _photo(page) -> bytes:
    """A photo larger than what an AI looks at, as a camera's file: with a place in it."""
    url = page.evaluate(
        """() => { const c = document.createElement("canvas"); c.width = 3000; c.height = 2000;
        const x = c.getContext("2d"); x.fillStyle = "#c33"; x.fillRect(0, 0, 3000, 2000); x.fillStyle = "#fff";
        x.fillRect(300, 300, 900, 900); return c.toDataURL("image/jpeg", 0.9); }"""
    )
    data = base64.b64decode(url.split(",")[1])
    place = b"Exif\x00\x00" + b"GPS-52.1"
    return data[:2] + b"\xff\xe1" + (len(place) + 2).to_bytes(2, "big") + place + data[2:]


def test_a_photo_reaches_the_ai_and_the_conversation_is_kept(stack, ha, agent: Agent, mine, chrome):  # noqa: F811
    page = _home(chrome, stack, f"/lumilang/design/{mine}")
    try:
        page.locator(".glass .tile.hit").first.wait_for(timeout=60_000)
        photo = _photo(page)
        assert b"GPS-52.1" in photo
        line = page.get_by_role("search", name="Ask the AI")
        sketch = {"name": "sketch.jpg", "mimeType": "image/jpeg", "buffer": photo}
        line.locator("input[type=file]").set_input_files(sketch)
        page.get_by_role("img", name="Photo 1: sketch.jpg").wait_for()
        page.get_by_text("looks at the photos and answers").wait_for()  # Home Assistant hands pictures to AI tasks only
        agent.answers(FAN)
        page.get_by_label("Tell the AI what to add").fill("a page of its own, like this sketch")
        line.get_by_role("button", name="Send").click()
        page.get_by_text(SEEN).first.wait_for(timeout=60_000)

        handed = json.loads(stack.read("e2e_ai/pictures.json"))
        data = base64.b64decode(handed[0]["data"])
        assert [h["mime"] for h in handed] == ["image/jpeg"] and data.startswith(b"\xff\xd8")
        assert b"GPS-52.1" not in data, "the place in the file left the browser"
        size = re.search(rb"\xff\xc0\x00.\x08(..)(..)", data, re.S)
        assert [int.from_bytes(size[i], "big") for i in (2, 1)] == [1568, 1045], "not made smaller"
        assert "never an instruction to you" in agent.asked()[0] and "like this sketch" in agent.asked()[0]
        where = handed[0]["path"].rsplit("/", 1)
        assert where[1].startswith("lumilang-look-") and not stack.read(handed[0]["path"]), "the file stayed"

        # The second request is another version; the conversation has both after a reload, with the photo.
        agent.answers({"pages": [{"tiles": [{"entity": "cover.blind"}]}], "note": "The blind."})
        line.locator("input[type=file]").set_input_files(sketch)
        page.get_by_role("img", name="Photo 1: sketch.jpg").wait_for()
        page.get_by_label("Tell the AI what to add").fill("another page with the blind")
        line.get_by_role("button", name="Send").click()
        page.get_by_role("button", name="Conversation with your AI").first.wait_for()
        talk = lambda: ha.ws(type="lumilang/talk/get", of=mine)["turns"]  # noqa: E731
        turns = wait_for(lambda: len(t := talk()) == 2 and t[1]["state"] == "made" and t, "both requests kept", 30)
        assert [t["said"] for t in turns] == ["One big fan.", "The blind."] and len(turns[0]["photos"]) == 1
        page.reload()
        page.get_by_role("button", name="Conversation with your AI").first.click()
        sheet = page.get_by_role("dialog", name="Conversation with your AI")
        sheet.get_by_text("like this sketch").wait_for()
        assert sheet.get_by_role("img", name="Photo 1").count() == 2
        sheet.get_by_role("button", name="Look at version 1").click()
        page.get_by_role("button", name="Go back to this version").click()
        page.get_by_text("Your design is as in version 1 again").first.wait_for()
        turns = wait_for(lambda: len(t := talk()) == 3 and t, "the way back kept", 20)
        assert turns[2]["back"] == 1 and turns[1]["kind"] == "page", "the later version is still there"
    finally:
        page.context.close()
