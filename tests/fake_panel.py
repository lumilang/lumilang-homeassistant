"""A panel's half of the stamp rule (PRO-7), as research/state-sync.md states it and the firmware keeps it.

Only enough of a panel for the page: a page it turns itself and reports with its stamp, a table of the newest stamp per
shared key, and a counter that passes every stamp it sees. Never answers anything it hears.
"""

from __future__ import annotations

import json
from typing import Any

from custom_components.lumilang import stamps

KEY = "page"


class FakePanel:
    def __init__(self, panel_id: str = "disp-b2", pages: int = 2) -> None:
        self.panel_id, self.pages, self.page = panel_id, pages, 0
        self.clock = stamps.Clock(stamps.PANEL, wall=False)
        self.table = stamps.Table(stamps.PANEL)
        self.emitted: list[dict[str, Any]] = []  # everything it ever sent: only a gesture adds to it

    def tap_next(self, doc: str = "ha_a") -> dict[str, Any]:
        """A finger on the arrow: the page turns now, and the emit says so with its stamp."""
        self.page = (self.page + 1) % self.pages
        stamp = self.clock.tick()
        self.table.note(KEY, stamp)
        emit = {"doc": doc, "v": "page.next", "from": KEY, "value": self.page, "o": stamp.o, "n": stamp.n}
        self.emitted.append(emit)
        return emit

    def hear(self, leaf: str, payload: str) -> None:
        """A dn/ message. Applying it is silent: this method never emits."""
        if leaf not in ("dn/lumilang/patch", "dn/lumilang/state") or not payload:
            return
        msg = json.loads(payload)
        data, stamp = stamps.read_dn(msg)
        self.clock.see(stamp)
        if KEY not in data:
            return
        # A state names each key's stamp (`~s`); a patch has one for the message. Older than the record: dropped whole.
        mine = stamps.parse_compact((msg.get(stamps.WIRE_S) or {}).get(KEY)) or stamp
        held = self.table.seen.get(KEY)
        if mine is None or held is None or mine.beats(held):
            self.page = int(data[KEY])
            if mine is not None:
                self.table.note(KEY, mine)
        # equal to the record: the value this panel already shows; older: a late copy, ignored

    def reboot(self) -> None:
        """Memory gone: no records, a counter from zero."""
        self.table.clear()
        self.clock.n = 0
