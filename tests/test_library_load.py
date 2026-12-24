"""The shipped library's loading: read from vendor/, refused when it is not the pinned bytes, no network."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from custom_components.lumilang import library
from custom_components.lumilang.library import (
    LIB_HA_SHA256,
    LIB_HA_VERSION,
    LIBRARY,
    LibraryError,
    async_load,
    async_start,
)
from custom_components.lumilang.lumilang import emit_verbs

BLOB = (Path(__file__).parent / "fixtures" / "ha_lib_tile.json").read_bytes()
SHA = hashlib.sha256(BLOB).hexdigest()


async def test_the_shipped_library_loads_without_the_network(hass, aioclient_mock) -> None:
    lib = await async_load(hass)
    assert lib.version == LIB_HA_VERSION and lib.sha256 == LIB_HA_SHA256 and "tile" in lib.components
    assert not aioclient_mock.mock_calls


def _kept(hass) -> Path:
    return Path(hass.config.path(".storage", "lumilang", "lib", "ha-2.0.0.lib.json"))


async def test_a_file_that_is_not_the_pin_is_not_loaded(hass, tmp_path, monkeypatch) -> None:
    (tmp_path / "ha-2.0.0.lib.json").write_bytes(BLOB + b" ")
    monkeypatch.setattr(library, "VENDOR", tmp_path)
    with pytest.raises(LibraryError, match="neither shipped nor kept"):
        await async_load(hass, "2.0.0", SHA)


async def test_a_shipped_library_is_kept_for_designs_after_an_update(hass, tmp_path, monkeypatch) -> None:
    """HA-10: a design saved with 2.0.0 still opens with it once a newer install ships another version."""
    (tmp_path / "ha-2.0.0.lib.json").write_bytes(BLOB)
    monkeypatch.setattr(library, "VENDOR", tmp_path)
    await async_load(hass, "2.0.0", SHA)
    monkeypatch.setattr(library, "VENDOR", tmp_path / "newer")
    assert _kept(hass).read_bytes() == BLOB
    assert (await async_load(hass, "2.0.0", SHA)).sha256 == SHA


async def test_a_missing_file_is_a_library_error(hass, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(library, "VENDOR", tmp_path)
    with pytest.raises(LibraryError):
        await async_load(hass, "2.0.0", SHA)


async def test_start_puts_the_shipped_library_in_use(hass) -> None:
    await async_start(hass)
    assert hass.data[LIBRARY].sha256 == LIB_HA_SHA256


def test_a_set_of_key_on_is_state_and_a_layer_still_emits() -> None:
    doc = {
        "lumilang": 1,
        "id": "d",
        "root": {"type": "box", "id": "b", "on": {"tap": {"set": {"on": "{1 - on}"}, "emit": "toggle"}}},
        "layers": [{"id": "alert", "on": {"dismiss": {"emit": "alert.dismiss"}}, "root": {"type": "col"}}],
    }
    assert emit_verbs(doc) == {"toggle", "alert.dismiss"}
