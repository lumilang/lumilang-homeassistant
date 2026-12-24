"""The ha library: the pinned bytes or nothing, and exactly what a document reaches, renamed ha_."""

import hashlib
import json

import pytest

from custom_components.lumilang.library import Library, LibraryError

LIB = {
    "lumilang": 1,
    "lib": "ha",
    "version": "2.0.0",
    "export": ["tile", "info", "tile"],
    "classes": {"tile": {"padding": "1mm"}, "ico": {"width": "7mm"}, "lit": {"color": "accent"}, "unused": {}},
    "components": {
        "tile": {
            "params": {"name": None},
            "root": {
                "type": "row",
                "class": ["tile", "{on == 1 ? 'lit' : 'plain'}"],
                "children": [{"type": "box", "class": "ico"}, {"type": "label", "text": {"param": "name"}}],
            },
        },
        "info": {"params": {}, "root": {"type": "label", "class": "tile", "text": "{state}"}},
    },
}


def blob(lib: dict) -> bytes:
    return (json.dumps(lib, indent=2) + "\n").encode()


def parsed(lib: dict = LIB) -> Library:
    b = blob(lib)
    return Library.parse(b, lib["version"], hashlib.sha256(b).hexdigest())


def test_the_pinned_bytes_parse() -> None:
    lib = parsed()
    assert lib.version == "2.0.0" and set(lib.components) == {"tile", "info"}


def test_other_bytes_are_refused() -> None:
    with pytest.raises(LibraryError, match="sha256"):
        Library.parse(blob(LIB), "2.0.0", "0" * 64)


def test_a_file_naming_another_version_is_refused() -> None:
    b = blob(LIB)
    with pytest.raises(LibraryError, match=r"names ha@2\.0\.0"):
        Library.parse(b, "1.9.0", hashlib.sha256(b).hexdigest())


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"use": {"x": "other@1"}}, "use"),
        ({"looks": {"soft": {}}}, "looks"),
        ({"components": {**LIB["components"], "info": {"params": {}, "root": {"type": "tile"}}}}, "inside"),
    ],
)
def test_shapes_the_renaming_cannot_carry_are_refused(change: dict, why: str) -> None:
    with pytest.raises(LibraryError, match=why):
        parsed({**LIB, **change})


def test_inline_carries_what_is_reached_renamed() -> None:
    components, classes = parsed().inline({"ha_tile", "tile", "button"})
    assert set(components) == {"ha_tile"}
    root = components["ha_tile"]["root"]
    assert root["class"][0] == "ha_tile"
    assert root["class"][1] == "{on == 1 ? 'ha_lit' : 'plain'}"  # `plain` is not a library class
    assert root["children"][0]["class"] == "ha_ico"
    assert set(classes) == {"ha_tile", "ha_lit", "ha_ico"}  # not `unused`, not the non-library `plain`


def test_inline_nothing_reached_is_empty() -> None:
    assert parsed().inline({"tile", "dimmer"}) == ({}, {})
