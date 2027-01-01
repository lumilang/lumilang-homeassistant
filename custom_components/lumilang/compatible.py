"""A panel and this integration of different ages: what each speaks, and the one notice with the update that solves it.

Panels update themselves, a home when a person gets to it, so each side may be the newer one. Inside one contract number
both go on working (lumilang-interfaces contracts/README.md). A panel that shares no number with this integration gets
no screen, awake or asleep, and no question: its last screen stays. What a panel says of itself is no proof and loosens
no check.
@req HA-314 @req PRO-1
"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir

from . import firmware
from .const import CONF_TRANSPORT, DN_UPDATE, DOMAIN, TRANSPORT_VIRTUAL

if TYPE_CHECKING:
    from .panel import DisplayPanel

_LOGGER = logging.getLogger(__name__)

SPEAKS = (1, 1)  # the oldest and newest number of the contract home-panel this integration speaks
# The signed manifest every panel reads by itself. The panel fetches it, Home Assistant never does.
UPDATE_PAGE = "https://lumilang.ai/install/firmware/firmware.json"
ANSWER_SECONDS = 90

PANEL_OUTDATED = "panel_outdated"
HOME_OUTDATED = "integration_outdated"
DRAWN_PARTLY = "screen_drawn_partly"
UNKNOWN_PART = "screen_unknown_part"  # the same, with no newer firmware to be had: the design has to change
NOTICES = (PANEL_OUTDATED, HOME_OUTDATED, DRAWN_PARTLY, UNKNOWN_PART)

UPDATING, NO_ANSWER, FAILED, NEWEST = "updating", "no_answer", "failed", "newest"
# The panel's own words for why it takes no update (lumilang-firmware panel/main/panel_ota.c).
ANSWERS = {
    "updates are off on this panel": "off",
    "no network yet": "offline",
    "could not reach the update page": "offline",
    "the update page gave no usable answer": "offline",
    "already up to date": NEWEST,
    "nothing published for this panel": NEWEST,
    "no firmware for this chip here": NEWEST,
    "the cell is too low to update - nothing was changed": "battery",
}


def spoken(announce: dict[str, Any]) -> tuple[int, int]:
    """The numbers a panel speaks, oldest and newest; one that names none, or no range, speaks 1."""
    match announce.get("home"):
        case [int(oldest), int(newest)] if 0 < oldest <= newest and not isinstance(oldest, bool):
            return oldest, newest
    return 1, 1


def outdated(announce: dict[str, Any]) -> str | None:
    """Which side needs an update before the two can talk, or None: they share a number."""
    oldest, newest = spoken(announce)
    if newest < SPEAKS[0]:
        return PANEL_OUTDATED
    return HOME_OUTDATED if oldest > SPEAKS[1] else None


def _notice(panel: DisplayPanel) -> str | None:
    report = panel.data.report or {}
    partly = report.get("t") == "built" and isinstance(n := report.get("unknown_types"), int) and n > 0
    if panel.config_entry.data.get(CONF_TRANSPORT) == TRANSPORT_VIRTUAL:  # a browser's panel is this integration's own
        return None
    newest = panel.newest_runs is not None and panel.newest_runs == panel.data.announce.get("fw")
    return outdated(panel.data.announce) or ((UNKNOWN_PART if newest else DRAWN_PARTLY) if partly else None)


@callback
def async_judge(panel: DisplayPanel) -> None:
    """One notice for the panel, or none; one too old to talk to is asked to update, once for each firmware it runs."""
    if not panel.data.announce:
        return  # not heard yet: nothing is known of it
    entry, notice = panel.config_entry, _notice(panel)
    for other in NOTICES:
        if other != notice:
            ir.async_delete_issue(panel.hass, DOMAIN, f"{other}.{entry.entry_id}")
    if notice is None:
        return
    ir.async_create_issue(
        panel.hass,
        DOMAIN,
        f"{notice}.{entry.entry_id}",
        is_fixable=notice in (PANEL_OUTDATED, DRAWN_PARTLY),
        severity=ir.IssueSeverity.WARNING if notice in (DRAWN_PARTLY, UNKNOWN_PART) else ir.IssueSeverity.ERROR,
        translation_key=notice,
        translation_placeholders={"panel": entry.title},
        data={"entry_id": entry.entry_id},
    )
    runs = panel.data.announce.get("fw")
    if notice == PANEL_OUTDATED and panel.data.online and panel.update_asked != runs:
        panel.update_asked = runs
        entry.async_create_background_task(panel.hass, async_ask(panel), f"{DOMAIN} update {entry.entry_id}")


async def async_ask(panel: DisplayPanel) -> str:
    """The panel checks its update page now, as it does by itself each hour; what came of it, as the repair says it."""
    if panel.update_steps is not None:
        return UPDATING
    said: asyncio.Future[str] = asyncio.get_running_loop().create_future()
    ran = panel.data.announce.get("fw")

    @callback
    def heard(payload: str) -> None:
        state = payload.partition(" ")[2]
        if state != "checking" and not said.done():
            said.set_result(state)

    @callback
    def back() -> None:  # a panel short of memory says nothing while it downloads: other firmware is the answer
        if panel.data.announce.get("fw") != ran and not said.done():
            said.set_result("installed - restarting")

    panel.update_steps = heard
    listening = panel.async_add_listener(back)
    try:
        await panel.transport.async_publish(panel.topic(DN_UPDATE), UPDATE_PAGE, retain=False)
        async with asyncio.timeout(ANSWER_SECONDS):
            state = await said
    except (TimeoutError, HomeAssistantError):
        return NO_ANSWER
    finally:
        listening()
        if panel.update_steps is heard:
            panel.update_steps = None
    _LOGGER.info("%s was asked to update: %s", panel.panel_id, state)
    answer = UPDATING if state in firmware.GOING else ANSWERS.get(state, FAILED)
    if answer == NEWEST:
        panel.newest_runs = panel.data.announce.get("fw")
        async_judge(panel)
    return answer


@callback
def async_forget(hass: HomeAssistant, entry_id: str) -> None:
    for notice in NOTICES:
        ir.async_delete_issue(hass, DOMAIN, f"{notice}.{entry_id}")
