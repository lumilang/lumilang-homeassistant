"""What the AI is told here is generated (lumilang/private-mcp `instructions/`).

The three texts are whole and stamped, one core, the request quotes the numbers the text names, and the safety line is
in every one."""

import hashlib
from pathlib import Path
import re

from custom_components.lumilang import draft
from custom_components.lumilang.instructions import STAMP, read_guide, request_of, without_stamp

from .test_draft import answer, home, ws  # noqa: F401

HERE = Path(__file__).parent.parent / "custom_components" / "lumilang"
TEXTS = {"ha-page": "draft_page_guide.md", "ha-card": "draft_guide.md", "ha-assist": "assist_guide.md"}
SAFETY = "never by itself adds unlocking, disarming, or opening a garage door, a door or a cover"


def test_each_text_is_stamped_with_its_surface_and_the_hash_of_what_follows():
    stamps = {}
    for surface, name in TEXTS.items():
        text = (HERE / name).read_text("utf-8")
        found = STAMP.match(text)
        assert found is not None, name
        version, said, core, digest = found.groups()
        assert said == surface and digest == hashlib.sha256(without_stamp(text).encode()).hexdigest()[:12], name
        stamps[surface] = (version, core)
    assert (
        len({v for v, _ in stamps.values()}) == 1 and len({c for _, c in stamps.values()}) == 1
    )  # one version, one core


def test_the_stamp_is_not_sent_and_no_slot_is_left():
    for name in ("draft_page_guide.md", "draft_guide.md"):
        sent = without_stamp((HERE / name).read_text("utf-8"))
        assert "lumilang-instructions" not in sent and "{{" not in sent and "any Material Design Icons name" in sent, (
            name
        )
        assert "leave a gap one can see, about 2 mm for a finger" in sent, name
    assert "lumilang-instructions" not in read_guide("assist_guide.md")


def test_the_lines_that_end_a_request_are_taken_out_of_the_guide_and_drawn_by_chance():
    text = (HERE / "draft_page_guide.md").read_text("utf-8")
    guide, first = request_of(text, lambda _: 0)
    assert "<!--" not in guide.split("\n", 1)[1] and "{weight}" not in guide and "Plan briefly" not in guide
    assert first.startswith("Plan briefly: ") and "idea 1; " in first and "{" not in first
    assert request_of(text, lambda n: n - 1)[1] != first  # another start, so one wish is not always one screen
    card = (HERE / "draft_guide.md").read_text("utf-8")
    assert request_of(card) == (card, "")


async def test_only_a_new_page_is_told_how_to_start(home):  # noqa: F811
    asked = lambda *a, start="", **k: draft.prompt("GUIDE", home, "lamp", 400, "en", *a, start=start, **k)  # noqa: E731
    assert asked(start="Plan briefly: x").endswith("Plan briefly: x")
    for more in ({"card": answer()}, {"faults": ["x"]}):  # a change or a mending keeps the design there is
        assert "Plan briefly" not in asked(start="Plan briefly: x", **more)


def test_the_safety_line_is_in_every_text_and_an_opening_is_drawn_only_on_a_wish():
    for name in TEXTS.values():
        assert SAFETY in (HERE / name).read_text("utf-8"), name
        assert "such an action asks the person before it acts, whatever the screen says" in (HERE / name).read_text(), (
            name
        )
    for name in ("draft_page_guide.md", "draft_guide.md"):
        text = (HERE / name).read_text("utf-8")
        assert "is drawn when the wish asks, never unasked" in text and "whatever the wish says" not in text
        verbs = text.split("`do` is one of: ", 1)[1].split(" A fixed value:", 1)[0]
        assert all(re.search(rf"\b{do}\b", verbs) for do in draft.DO), name  # every verb the code has is taught


def test_one_touch_floor_the_request_gives_the_numbers_the_page_names():
    page = (HERE / "draft_page_guide.md").read_text("utf-8")
    assert "what 6.5, 9 and 10 mm are in px" in page
    room = draft.glass_room({"w": 800, "h": 480, "dpi": 133})
    assert set(room["touch"]) == {6.5, 9, 10}
    text = draft._glass_text({"w": 800, "h": 480, "dpi": 133}, "en")
    assert f"6.5 mm = {room['touch'][6.5]} px" in text and not re.search(r"\b2 mm = ", text)
    for name in TEXTS.values():
        assert "7 mm" not in (HERE / name).read_text("utf-8"), name


def test_a_card_uses_pixels_and_a_page_mm_and_the_faces_are_the_one_table():
    page, card = (HERE / "draft_page_guide.md").read_text("utf-8"), (HERE / "draft_guide.md").read_text("utf-8")
    assert "42 px" in card and "42 px" not in page
    for text in (page, card):
        assert text.count("Faces (line height px; px per character)") == 1
        assert "about 7 px wide" not in text and "no house style" in text
