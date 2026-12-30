"""`<key>.secondsSinceUpdate` is the panel's age of the picture `<key>` links: a design that reads it needs `<key>`."""

from custom_components.lumilang.lumilang import state_keys


def test_reading_a_pictures_age_reads_its_key() -> None:
    text = "{door.secondsSinceUpdate > 30 ? 'No picture for {door.secondsSinceUpdate} s' : ''}"
    doc = {"lumilang": 1, "id": "d", "root": {"type": "col", "children": [{"type": "label", "text": text}]}}
    assert state_keys(doc) == {"door"}
