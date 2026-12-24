"""A waited show gets its own document's render report, never the one before it (#129)."""

from __future__ import annotations

import asyncio

from .conftest import fire


def doc(ident: str) -> dict:
    return {"lumilang": 1, "id": ident, "root": {"type": "label", "text": ident}}


async def _two_waited(hass, panel):
    first = hass.async_create_task(panel.async_show(doc("one"), wait=True))
    for _ in range(5):
        await asyncio.sleep(0)
    second = hass.async_create_task(panel.async_show(doc("two"), wait=True))
    for _ in range(5):
        await asyncio.sleep(0)
    return first, second


async def test_two_waited_documents_each_get_their_own_report(hass, mqtt_mock, panel_entry):  # @req #129
    panel = panel_entry.runtime_data
    first, second = await _two_waited(hass, panel)
    fire(hass, "up/lumilang/report", {"t": "built", "id": "one", "nodes": 1})
    await asyncio.sleep(0)
    assert first.done() and not second.done()  # the first's report is not the second's
    fire(hass, "up/lumilang/report", {"t": "built", "id": "two", "nodes": 1})
    assert (await first)["id"] == "one"
    assert (await second)["id"] == "two"


async def test_a_later_documents_report_says_the_earlier_was_replaced(hass, mqtt_mock, panel_entry):  # @req #129
    panel = panel_entry.runtime_data
    first, second = await _two_waited(hass, panel)
    fire(hass, "up/lumilang/report", {"t": "built", "id": "two", "nodes": 1})
    assert (await second)["t"] == "built"
    replaced = await first
    assert replaced["t"] == "replaced" and replaced["id"] == "one"


async def test_a_refused_report_without_an_id_answers_the_oldest_waiting(hass, mqtt_mock, panel_entry):  # @req #129
    """The firmware's refusal names no document: the panel takes them in order, so it is the oldest's."""
    panel = panel_entry.runtime_data
    first, second = await _two_waited(hass, panel)
    fire(hass, "up/lumilang/report", {"t": "refused", "what": "doc", "why": "parse"})
    assert (await first)["t"] == "refused"
    assert not second.done()
    fire(hass, "up/lumilang/report", {"t": "built", "id": "two", "nodes": 1})
    assert (await second)["t"] == "built"


async def test_reports_of_other_kinds_or_documents_answer_nothing(hass, mqtt_mock, panel_entry):  # @req #129
    panel = panel_entry.runtime_data
    shown = hass.async_create_task(panel.async_show(doc("one"), wait=True))
    for _ in range(5):
        await asyncio.sleep(0)
    fire(hass, "up/lumilang/report", {"t": "refused", "what": "patch", "why": "too big"})
    fire(hass, "up/lumilang/report", {"t": "built", "id": "other", "nodes": 1})
    await asyncio.sleep(0)
    assert not shown.done()
    fire(hass, "up/lumilang/report", {"t": "built", "id": "one", "nodes": 1})
    assert (await shown)["id"] == "one"
