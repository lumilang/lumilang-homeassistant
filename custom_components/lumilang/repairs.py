"""Repairs: what went wrong with a panel's screen, why, and the fix, in Settings → Repairs."""

from __future__ import annotations

from typing import Any

from homeassistant.components.repairs import RepairsFlow
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import issue_registry as ir, selector
import voluptuous as vol

from . import compatible
from .const import DOMAIN
from .designs import DESIGNS
from .health import HEALTH, REPAIRED, UNFIT, candidates, kept, tile_at, with_tile
from .tiles import Entity

ENTITY_MISSING = "entity_missing"
ENTITY_DISABLED = "entity_disabled"  # the same repair and fix, its own words
SCREEN_REFUSED = "screen_refused"
BOARD_REFUSED = "board_refused"
DESIGN_TOO_LARGE = "design_too_large"
THEME_WALKED = "theme_walked"
ROTATION_REVERTED = "rotation_reverted"
MQTT_MISSING = "mqtt_missing"
MQTT_DOCS = "https://www.home-assistant.io/integrations/mqtt/"
PANEL_AWAY = "panel_away"
COPY_STOPPED = "copy_stopped"
BUTTONS_STOPPED = "buttons_stopped"


def missing_id(entry_id: str, entity_id: str) -> str:
    return f"{ENTITY_MISSING}.{entry_id}.{entity_id}"


def async_entity_missing(
    hass: HomeAssistant, entry_id: str, panel: str, entity_id: str, disabled: bool = False
) -> None:
    ir.async_create_issue(
        hass,
        DOMAIN,
        missing_id(entry_id, entity_id),
        is_fixable=True,
        severity=ir.IssueSeverity.WARNING,
        translation_key=ENTITY_DISABLED if disabled else ENTITY_MISSING,
        translation_placeholders={"panel": panel, "entity": entity_id},
        data={"entry_id": entry_id, "entity_id": entity_id},
    )


# The panel's refusal code (`why`) to the kind of repair that explains it; an unknown code keeps the generic one.
REFUSAL_KIND = {
    "too_large": "limit",
    "too_deep": "limit",
    "slots": "limit",
    "no_memory": "memory",
    "render": "memory",
    "parse": "unreadable",
    "dropped": "incomplete",
    "resubscribe": "incomplete",
    "zone": "zone",
}


# The parts of what Home Assistant sends a panel, as its refusals name them; any other `what` is a screen of its own.
SENT = ("doc", "document", "state", "patch", "theme", "image", "time")


def own_screen(report: dict[str, Any]) -> bool:
    """Whether the panel refused Settings or one of its apps for memory, rather than something it was sent."""
    what = str(report.get("what") or "document")
    return report.get("why") == "no_memory" and what not in SENT and not what.startswith("state/")


def refusal_key(report: dict[str, Any]) -> str:
    """The translation key for a refusal: a camera picture first, then a screen of the panel's own, then the code's
    kind."""
    what, why = report.get("what"), report.get("why")
    kind = "image" if what == "image" else REFUSAL_KIND.get(str(why))
    if own_screen(report):
        kind = "settings" if what == "settings" else "app"
    return f"{SCREEN_REFUSED}_{kind}" if kind else SCREEN_REFUSED


def async_board_refused(hass: HomeAssistant, account: str, panel_id: str) -> None:
    """A board brought an install link's login that another board already uses: one repair for each login."""
    ir.async_create_issue(
        hass,
        DOMAIN,
        f"{BOARD_REFUSED}.{account}",
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=BOARD_REFUSED,
        translation_placeholders={"panel": panel_id},
    )


def async_board_admitted(hass: HomeAssistant, account: str) -> None:
    ir.async_delete_issue(hass, DOMAIN, f"{BOARD_REFUSED}.{account}")


def async_design_too_large(hass: HomeAssistant, entry_id: str, panel: str, size: int, limit: int) -> None:
    """Home Assistant did not send a design: it is more than the link to the panel carries (HA-190)."""
    ir.async_create_issue(
        hass,
        DOMAIN,
        f"{DESIGN_TOO_LARGE}.{entry_id}",
        is_fixable=False,
        severity=ir.IssueSeverity.ERROR,
        translation_key=DESIGN_TOO_LARGE,
        translation_placeholders={"panel": panel, "size": str(-(-size // 1024)), "limit": str(limit // 1024)},
    )


def async_design_fits(hass: HomeAssistant, entry_id: str) -> None:
    ir.async_delete_issue(hass, DOMAIN, f"{DESIGN_TOO_LARGE}.{entry_id}")


def async_screen_refused(hass: HomeAssistant, entry_id: str, panel: str, report: dict[str, Any]) -> None:
    ir.async_create_issue(
        hass,
        DOMAIN,
        f"{SCREEN_REFUSED}.{entry_id}",
        is_fixable=False,
        severity=ir.IssueSeverity.ERROR,
        translation_key=refusal_key(report),
        translation_placeholders={
            "panel": panel,
            "what": str(report.get("what") or "document"),
            "why": str(report.get("why") or "no reason given"),
        },
    )


def async_copy_stopped(hass: HomeAssistant, entry_id: str, panel: str, file: str | None) -> None:
    """The panel shows its stored copy of a screen whose file does not load, and nothing says who made it (HA-82)."""
    if file is None:
        ir.async_delete_issue(hass, DOMAIN, f"{COPY_STOPPED}.{entry_id}")
        return
    ir.async_create_issue(
        hass,
        DOMAIN,
        f"{COPY_STOPPED}.{entry_id}",
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=COPY_STOPPED,
        translation_placeholders={"panel": panel, "file": file},
    )


def async_buttons_stopped(hass: HomeAssistant, entry_id: str, panel: str, file: str | None, verbs: list[str]) -> None:
    """A connected screen's buttons whose device changed or went away since the person allowed them (R77): they run
    nothing until the screen is connected again."""
    if not verbs:
        ir.async_delete_issue(hass, DOMAIN, f"{BUTTONS_STOPPED}.{entry_id}")
        return
    ir.async_create_issue(
        hass,
        DOMAIN,
        f"{BUTTONS_STOPPED}.{entry_id}",
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=BUTTONS_STOPPED,
        translation_placeholders={"panel": panel, "file": file or "", "buttons": ", ".join(sorted(verbs))},
    )


def async_panel_away(hass: HomeAssistant, entry_id: str, panel: str, since: str | None) -> None:
    ir.async_create_issue(
        hass,
        DOMAIN,
        f"{PANEL_AWAY}.{entry_id}",
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=PANEL_AWAY if since else f"{PANEL_AWAY}_never",
        translation_placeholders={"panel": panel, "since": since or ""},
    )


def async_panel_back(hass: HomeAssistant, entry_id: str) -> None:
    ir.async_delete_issue(hass, DOMAIN, f"{PANEL_AWAY}.{entry_id}")


NOTICED = 24  # of 255 in any channel: a smaller move (#2196f3 → #219af7) is not one a person sees


def noticeable(pair: Any) -> bool:
    """A walked colour moved far enough to tell the user; an unreadable pair counts."""
    try:
        before, after = (bytes.fromhex(colour.removeprefix("#")) for colour in pair)
    except (TypeError, ValueError, AttributeError):
        return True
    if len(before) != len(after):
        return True
    return max((abs(a - b) for a, b in zip(before, after, strict=True)), default=0) >= NOTICED


def async_theme_walked(hass: HomeAssistant, entry_id: str, panel: str, walked: dict[str, Any]) -> None:
    """The panel moved theme colours to be readable on its glass (UI-61): which, from what to what."""
    moved = ", ".join(
        f"{token} {pair[0]} → {pair[1]}" if isinstance(pair, list) and len(pair) == 2 else token
        for token, pair in sorted(walked.items())
    )
    ir.async_create_issue(
        hass,
        DOMAIN,
        f"{THEME_WALKED}.{entry_id}",
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=THEME_WALKED,
        translation_placeholders={"panel": panel, "walked": moved},
    )


def async_rotation_reverted(hass: HomeAssistant, entry_id: str, panel: str, asked: str) -> None:
    """A turn nobody confirmed on the glass (HW-73): the panel put its last rotation back."""
    ir.async_create_issue(
        hass,
        DOMAIN,
        f"{ROTATION_REVERTED}.{entry_id}",
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=ROTATION_REVERTED,
        translation_placeholders={"panel": panel, "asked": asked},
    )


def async_rotation_kept(hass: HomeAssistant, entry_id: str) -> None:
    ir.async_delete_issue(hass, DOMAIN, f"{ROTATION_REVERTED}.{entry_id}")


class EntityMissingFlow(RepairsFlow):
    """Pick the entity that takes the removed one's place on the panel."""

    def __init__(self, entry_id: str, entity_id: str) -> None:
        self.entry_id = entry_id
        self.entity_id = entity_id

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        return await self.async_step_replace()

    async def async_step_replace(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        entry = self.hass.config_entries.async_get_entry(self.entry_id)
        if entry is None or entry.state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="panel_not_loaded")
        if user_input is not None:
            await entry.runtime_data.async_replace_entity(self.entity_id, user_input["entity_id"], True)
            return self.async_create_entry(data={})
        domain = self.entity_id.split(".", 1)[0]
        others = set(self.hass.states.async_entity_ids(domain)) - {self.entity_id}  # none: any entity
        config = selector.EntitySelectorConfig(domain=domain) if others else selector.EntitySelectorConfig()
        return self.async_show_form(
            step_id="replace",
            data_schema=vol.Schema({vol.Required("entity_id"): selector.EntitySelector(config)}),
            description_placeholders={"entity": self.entity_id, "panel": entry.title},
        )


class UpdateFlow(RepairsFlow):
    """One press asks the panel to update itself; the answer says what comes of it. The repair goes when it is solved,
    not when it is asked. @req HA-314"""

    def __init__(self, entry_id: str) -> None:
        self.entry_id = entry_id

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        return await self.async_step_update()

    async def async_step_update(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        entry = self.hass.config_entries.async_get_entry(self.entry_id)
        if entry is None or entry.state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="panel_not_loaded")
        if user_input is not None:
            return self.async_abort(
                reason=await compatible.async_ask(entry.runtime_data), description_placeholders={"panel": entry.title}
            )
        return self.async_show_form(
            step_id="update", data_schema=vol.Schema({}), description_placeholders={"panel": entry.title}
        )


class BindingsFlow(RepairsFlow):
    """A design's broken binding fixed in one step: another entity that fits, the likeliest first, the tile kept as
    what the entity still offers (a feature lost), or the tile removed. Saved like an edit, so its panels follow.
    @req HA-11"""

    def __init__(self, design_id: str) -> None:
        self.design_id = design_id
        self.index: int | None = None
        self.rev: int | None = None  # the design's version the form named a tile of

    async def _broken(self) -> dict[int, dict[str, Any]]:
        """Each broken tile's index and what is wrong with it: its own entity before a page or an action it goes to."""
        design = self.hass.data[DESIGNS].get(self.design_id)
        found = await self.hass.data[HEALTH].async_check(design) if design else []
        broken = [r for r in found if r["class"] in REPAIRED]
        broken.sort(key=lambda r: (_own(r, self._tile(design, r)), r.get("gone", False)))
        return {r["index"]: r for r in broken}

    @staticmethod
    def _tile(design: dict[str, Any], r: dict[str, Any]) -> dict[str, Any]:
        return tile_at(design["spec"], r["index"]) or {}

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        broken, self.index = await self._broken(), None
        if not broken:
            return self.async_abort(reason="fixed")
        if len(broken) == 1:
            (self.index,) = broken
            return await self._ask()
        return await self.async_step_pick()

    async def async_step_pick(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if user_input is not None:
            self.index = int(user_input["tile"])
            return await self._ask()
        design = self.hass.data[DESIGNS].get(self.design_id)
        options = [
            selector.SelectOptionDict(
                value=str(index), label=": ".join(x for x in (_called(self._tile(design, r)), r.get("message")) if x)
            )
            for index, r in sorted((await self._broken()).items())
        ]
        pick = selector.SelectSelector(selector.SelectSelectorConfig(options=options))
        schema = vol.Schema({vol.Required("tile"): pick})
        return self.async_show_form(step_id="pick", data_schema=schema)

    async def async_step_gone(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Its entity is no longer in Home Assistant."""
        return await self._ask(user_input)

    async def async_step_replace(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Its entity no longer offers what the tile needs."""
        return await self._ask(user_input)

    async def async_step_broken(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """What it opens or runs is gone, which no other entity mends."""
        return await self._ask(user_input)

    async def _ask(self, answer: dict[str, Any] | None = None) -> FlowResult:
        store = self.hass.data[DESIGNS]
        design = store.get(self.design_id)
        why = (await self._broken()).get(self.index)
        if design is None or why is None:
            return self.async_abort(reason="fixed")
        if answer is not None and design["rev"] != self.rev:  # edited meanwhile: the index may be another tile's now
            return await self.async_step_init()
        self.rev = design["rev"]
        tile = self._tile(design, why)
        own = _own(why, tile)
        st = self.hass.states.get(tile["entity"]) if own else None
        keep = why["class"] == UNFIT and st is not None
        errors = {}
        if answer is not None:
            fixed: dict[str, Any] | None = None
            if answer.get("entity_id"):
                fixed = {k: v for k, v in tile.items() if k != "uid"} | {"entity": answer["entity_id"]}
                new = self.hass.states.get(answer["entity_id"])
                if new and new.entity_id not in candidates(self.hass, tile):
                    fixed = kept(fixed, Entity.of(new))
            elif keep and answer.get("keep"):
                fixed = kept(tile, Entity.of(st))
            if fixed or answer.get("remove"):
                await store.async_update(self.design_id, {"spec": with_tile(design["spec"], self.index, fixed)})
                return self.async_create_entry(data={})
            errors = {"base": "pick_one"}
        return self.async_show_form(
            step_id="broken" if not own else "gone" if why.get("gone") else "replace",
            data_schema=self._schema(tile, own, keep),
            errors=errors,
            description_placeholders={
                "entity": tile.get("entity") or "",
                "tile": _called(tile),
                "design": design["name"],
                "why": why.get("message") or "",
                "editor": f"/{DOMAIN}/design/{self.design_id}",
            },
        )

    def _schema(self, tile: dict[str, Any], own: bool, keep: bool) -> vol.Schema:
        fields: dict[Any, Any] = {}
        if own:
            options = [
                selector.SelectOptionDict(value=e, label=f"{(st := self.hass.states.get(e)) and st.name} ({e})")
                for e in candidates(self.hass, tile)
            ]
            fits = selector.SelectSelector(selector.SelectSelectorConfig(options=options))
            fields[vol.Optional("entity_id")] = fits if options else selector.EntitySelector()  # never an empty list
        if keep:
            fields[vol.Optional("keep", default=False)] = selector.BooleanSelector()
        fields[vol.Optional("remove", default=False)] = selector.BooleanSelector()
        return vol.Schema(fields)


def _own(r: dict[str, Any], tile: dict[str, Any]) -> bool:
    """The tile's own entity is what is wrong, so another one mends it."""
    return bool(tile.get("entity")) and r.get("entity") == tile["entity"]


def _called(tile: dict[str, Any]) -> str:
    """What a person knows a broken tile by: its name, else its entity, else its kind."""
    return str(tile.get("name") or tile.get("entity") or tile.get("tile") or "")


async def async_create_fix_flow(hass: HomeAssistant, issue_id: str, data: dict[str, Any] | None) -> RepairsFlow:
    data = data or {}
    if issue_id.startswith("bindings_broken."):
        return BindingsFlow(str(data.get("design_id")))
    if issue_id.startswith((compatible.PANEL_OUTDATED, compatible.DRAWN_PARTLY)):
        return UpdateFlow(str(data.get("entry_id")))
    return EntityMissingFlow(str(data.get("entry_id")), str(data.get("entity_id")))


def async_mqtt_missing(hass: HomeAssistant) -> None:
    """A panel is connected by hand to the server of Home Assistant's MQTT integration, and that integration is gone."""
    ir.async_create_issue(
        hass,
        DOMAIN,
        MQTT_MISSING,
        is_fixable=False,
        severity=ir.IssueSeverity.ERROR,
        translation_key=MQTT_MISSING,
        learn_more_url=MQTT_DOCS,
    )
