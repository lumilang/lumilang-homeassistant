"""The example screens in docs/screens compile for the panel they are made for, and every tile on them is fed.
@req HA-156

`LUMILANG_SCREENS_OUT=DIR pytest tests/test_example_screens.py` also writes each screen's pages as documents with
their state, for scripts/render_screens.mjs to draw.
"""

from __future__ import annotations

from dataclasses import replace
import json
import os
from pathlib import Path

import pytest
import yaml

from custom_components.lumilang import display as displays, energy, history as histories
from custom_components.lumilang.bindings import (
    async_forecast_values,
    async_history_values,
    async_source_values,
    async_values,
    parse_bindings,
)
from custom_components.lumilang.library import CAPS, async_load
from custom_components.lumilang.spec import async_context, async_texts, compile_spec

from .example_home import MEANS, TODAY, energy_setup, setup_home

SCREENS = sorted((Path(__file__).parent.parent / "docs" / "screens").glob("*.yaml"))
BOARDS = ("esp32_8048s070c", "dlc35010r")
OUT = os.environ.get("LUMILANG_SCREENS_OUT")


@pytest.fixture
async def made_up(hass, monkeypatch, freezer):
    await hass.config.async_set_time_zone("UTC")
    freezer.move_to("2026-03-10 07:42:00+00:00")

    async def means(_hass, eid, *_args):
        return MEANS.get(eid, [None] * histories.HOURS)

    async def prefs(_hass):
        return energy_setup()

    async def library(_hass, *_args):
        return await async_load(_hass)

    monkeypatch.setattr("custom_components.lumilang.bindings.async_hour_means", means)
    monkeypatch.setattr(energy, "async_setup_of", prefs)
    monkeypatch.setattr("custom_components.lumilang.spec.async_library_for", library)
    setup_home(hass)


@pytest.mark.parametrize("path", SCREENS, ids=lambda p: p.stem)
@pytest.mark.parametrize("board", BOARDS)
async def test_an_example_screen_compiles_and_is_fed(hass, made_up, path: Path, board: str):
    spec = load(path)
    glass = replace(displays.BOARDS[board], caps=CAPS)
    texts = await async_texts(hass)
    ctx = await async_context(hass, spec, texts)
    first = compile_spec(spec, glass, ctx)
    assert not first["dead"]
    pages = [first] + [compile_spec(spec, glass, ctx, page=n) for n in range(1, first["pages"])]
    # On the panel it is made for, a screen takes at most one page more than its file names.
    if board == BOARDS[0]:
        assert len(pages) - len(spec.get("pages", [spec])) in (0, 1)
    for number, screen in enumerate(pages):
        bindings = parse_bindings(hass, screen["bindings"])
        values = async_values(hass, bindings)
        values |= await async_forecast_values(hass, bindings)
        values |= await async_history_values(hass, bindings)
        values |= await async_source_values(hass, [b for b in bindings if b.source != "energy"])
        values |= {b.key: TODAY[b.part] for b in bindings if b.source == "energy"}
        if OUT:
            state = {**screen["state"], "page": number, **values}
            shot = {"document": screen["document"], "state": state, "w": glass.w, "h": glass.h, "dpi": glass.dpi}
            write(Path(OUT) / f"{path.stem}-{glass.w}x{glass.h}-{number + 1}.json", shot)


def load(path: Path) -> dict:
    return yaml.safe_load(path.read_text("utf-8"))


def write(path: Path, shot: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(shot), "utf-8")
