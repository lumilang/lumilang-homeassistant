"""A panel's control channel (display-fleet panel/CONTROL.md): `dn/ctrl` carries one line, `up/ctrl` its `@@` replies.

HA asks for a restart with the firmware's own verb, `RESTART <board>` (OTA-6), in a `#<tag>` bracket so it reads only
its own reply. The firmware refuses to restart an image still on probation (it would roll back) and says why: HA
passes that on and never sends the override. A verb that answers with its own `@@<VERB> {json}` line (ROTATE) is read
the same way. A panel whose firmware has no control channel (a browser panel, an older image) does not answer, and HA
says so instead of pretending.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
from typing import TYPE_CHECKING

from homeassistant.exceptions import HomeAssistantError

from . import messages
from .const import DN_CTRL

if TYPE_CHECKING:
    from .panel import DisplayPanel

_LOGGER = logging.getLogger(__name__)

ANSWER_WITHIN = 8.0  # s: the firmware answers before its 1.5 s settle; a slow broker and radio get the rest


def ensure_online(panel: DisplayPanel) -> None:
    """A panel known to be offline is told nothing: the button says so at once."""
    if panel.data.online is False:
        raise messages.error("panel_offline", panel=panel.config_entry.title)


class _Reply:
    """The lines of one tagged command, as the panel answers them."""

    def __init__(self, tag: str, verb: str) -> None:
        self.tag, self.verb = tag, verb
        self.bracket: str | None = None  # the tag whose lines are coming, ours or another command's
        self.answer: asyncio.Future[str] = asyncio.get_running_loop().create_future()

    def feed(self, payload: str) -> None:
        for raw in payload.splitlines():
            line = raw.strip()
            if line.startswith("@@BEGIN "):
                self.bracket = line.removeprefix("@@BEGIN ")
            elif line.startswith("@@DONE "):
                self.bracket = None
            elif self.answer.done() or self.bracket not in (None, self.tag):
                continue  # another command's answer, which may name our verb too (a presence hold's DISPLAY)
            # Inside our bracket, or (firmware that drops the tag) a line naming our verb.
            elif (self.bracket and line.startswith(("@@OK", "@@ERR", f"@@{self.verb} "))) or line.startswith(
                (f"@@OK {self.verb}", f"@@{self.verb} ")
            ):
                self.answer.set_result(line)


class Replies:
    """A panel's standing subscription to `up/ctrl` (made at setup): a reply that comes fast is never missed, as one
    could be while a subscription made per command was still on its way to the broker."""

    def __init__(self) -> None:
        self.waiting: set[_Reply] = set()

    def heard(self, payload: str, retained: bool) -> None:
        if not retained:
            for reply in list(self.waiting):
                reply.feed(payload)


async def async_command(
    panel: DisplayPanel, verb: str, args: str = "", within: float | None = None, unanswered: str = "control_no_answer"
) -> str:
    """Send `verb args` on the control channel; the panel's `@@OK …` or `@@VERB {…}` line.

    Raises on `@@ERR`, and with the `unanswered` message when nothing answers."""
    ensure_online(panel)
    within = ANSWER_WITHIN if within is None else within
    tag = f"ha{secrets.token_hex(4)}"
    reply = _Reply(tag, verb)
    panel.replies.waiting.add(reply)
    try:
        line = f"#{tag} {verb} {args}".rstrip()
        try:
            # Past async_send: an editor's preview holding the glass does not hold back a restart.
            await panel.transport.async_publish(panel.topic(DN_CTRL), line, retain=False, qos=1)
        except HomeAssistantError as err:
            raise messages.error("control_not_sent", panel=panel.config_entry.title, error=err) from err
        try:
            async with asyncio.timeout(within):
                answer = await reply.answer
        except TimeoutError as err:
            raise messages.error(unanswered, panel=panel.config_entry.title, seconds=f"{within:.0f}") from err
    finally:
        panel.replies.waiting.discard(reply)
    if answer.startswith("@@ERR"):
        why = answer.removeprefix("@@ERR").strip()
        _LOGGER.warning("%s refused %s: %s", panel.panel_id, verb, why)
        raise messages.error("control_refused", panel=panel.config_entry.title, why=why)
    return answer


async def async_restart(panel: DisplayPanel) -> None:
    """Reboot the panel: RESTART names the board it reboots, the id its topics carry (ctrl_channel.c)."""
    await async_command(panel, "RESTART", panel.panel_id)
    _LOGGER.info("%s is restarting on request", panel.panel_id)
