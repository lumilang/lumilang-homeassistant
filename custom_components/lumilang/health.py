"""Binding health: every design's bindings checked again whenever HA's entity or device registry changes, a design is
saved or shown, or a bound entity comes or goes; each broken binding classed; the count per design for the designs
list; and a repair for each design a panel shows, whose fix replaces the entity or keeps the tile as what still
fits."""  # @req HA-11

from __future__ import annotations

from collections.abc import Callable
import copy
import logging
from typing import Any

from homeassistant.const import EVENT_HOMEASSISTANT_STOP, STATE_UNAVAILABLE
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er, issue_registry as ir
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.start import async_at_started
from homeassistant.util.hass_dict import HassKey

from .calls import MISMATCH, MISSING
from .const import DOMAIN
from .designs import DESIGNS, pages_of
from .tiles import ALIASES, Entity, default_kind
from .wiring import OK, OVERRIDE, PAGE, UNAVAILABLE, check, fits, kind_for

_LOGGER = logging.getLogger(__name__)
HEALTH: HassKey[BindingHealth] = HassKey(f"{DOMAIN}_health")
ISSUE = "bindings_broken"
# The classes: gone from HA, no longer fitting (a feature lost), its service gone, unavailable, an override.
GONE, UNFIT, SERVICE = "missing", "unfit", "service"
REPAIRED = (GONE, UNFIT, SERVICE)  # what a repair is raised for: unavailable passes, an override is a choice


def classify(r: dict[str, Any]) -> str | None:
    """A checked binding's class (wiring.check_tile's result), None when it is ok."""
    status = r["status"]
    if status == OK:
        return None
    if status in (OVERRIDE, UNAVAILABLE):
        return status
    if status == MISMATCH:
        return UNFIT
    if status == MISSING and (r.get("entity") or r.get("type") == PAGE):
        return GONE
    return SERVICE


def issue_id(design_id: str) -> str:
    return f"{ISSUE}.{design_id}"


class BindingHealth:
    """The broken bindings of every design, kept current; `async_listen` hears when they change."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.broken: dict[str, list[dict[str, Any]]] = {}
        self._listeners: list[Callable[[], None]] = []
        self._unwatch: Callable[[], None] | None = None
        self._raised: set[str] = set()
        self._stopped = False
        self._debounce = Debouncer(hass, _LOGGER, cooldown=0.5, immediate=False, function=self.async_refresh)

    @callback
    def async_setup(self) -> None:
        # Repairs outlive a restart: those raised before are this run's to clear.
        issues = ir.async_get(self.hass).issues
        self._raised = {i.split(".", 1)[1] for d, i in issues if d == DOMAIN and i.startswith(f"{ISSUE}.")}
        bus = self.hass.bus
        bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self._changed)
        bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, self._changed)
        self.hass.data[DESIGNS].async_listen(self._changed)
        async_at_started(self.hass, self._started)
        bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, self._stop)

    @callback
    def _stop(self, _event: Any) -> None:
        # Not Debouncer.async_shutdown: it clears the job under a timer task already queued, which then asserts.
        self._stopped = True
        self._debounce.async_cancel()

    async def _started(self, _hass: HomeAssistant) -> None:
        await self.async_refresh()

    @callback
    def _changed(self, *_: Any) -> None:
        self._debounce.async_schedule_call()

    @callback
    def async_schedule(self) -> None:
        """Check again soon: a design was shown on a panel, or taken off one."""
        self._changed()

    @callback
    def async_listen(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    def count(self, design_id: str) -> int:
        """Its broken bindings for the designs list: every one but an explicit override."""
        return sum(r["class"] != OVERRIDE for r in self.broken.get(design_id, []))

    async def async_check(self, design: dict[str, Any]) -> list[dict[str, Any]]:
        """`design`'s bindings that are not ok, each with its `class`."""
        from .websocket import async_world  # websocket reads this module's HEALTH

        pages = pages_of(design["spec"])
        checked = check(pages, await async_world(self.hass, len(pages)))
        return [r | {"class": c} for r in checked if (c := classify(r))]

    async def async_refresh(self) -> None:
        if self._stopped:
            return
        from .websocket import _loaded

        await self.hass.data[DESIGNS].async_renew()
        designs = self.hass.data[DESIGNS].list()
        broken = {d["id"]: found for d in designs if (found := await self.async_check(d))}
        shown = {p.design for p in _loaded(self.hass) if p.design}
        raised = set()
        for d in designs:
            repaired = [r for r in broken.get(d["id"], []) if r["class"] in REPAIRED]
            if d["id"] in shown and repaired:
                raised.add(d["id"])
                ir.async_create_issue(
                    self.hass,
                    DOMAIN,
                    issue_id(d["id"]),
                    is_fixable=True,
                    severity=ir.IssueSeverity.WARNING,
                    translation_key=ISSUE,
                    translation_placeholders={"design": d["name"], "n": str(len({r["index"] for r in repaired}))},
                    data={"design_id": d["id"]},
                )
        for design_id in self._raised - raised:  # fixed, taken off its panels, or deleted
            ir.async_delete_issue(self.hass, DOMAIN, issue_id(design_id))
        self._raised = raised
        self._watch({e for d in designs for e in _bound(d)})
        if broken != self.broken:
            self.broken = broken
            for listener in list(self._listeners):
                listener()

    def _watch(self, entity_ids: set[str]) -> None:
        """A bound entity that comes, goes, turns unavailable or changes what it offers is checked again."""
        if self._unwatch:
            self._unwatch()

        @callback
        def moved(event: Event) -> None:
            if _offer(event.data["old_state"]) != _offer(event.data["new_state"]):
                self._changed()

        self._unwatch = async_track_state_change_event(self.hass, list(entity_ids), moved) if entity_ids else None


def _offer(st: Any) -> Any:
    """What of a state the type check reads: there, available, and the attributes it offers (not their values)."""
    if st is None:
        return None
    a = st.attributes
    return (
        st.state == STATE_UNAVAILABLE,
        a.get("supported_features"),
        str(a.get("supported_color_modes")),
        a.get("friendly_name"),
        a.get("icon"),
        frozenset(a),
    )


def _bound(design: dict[str, Any]) -> set[str]:
    tiles = [
        t if isinstance(t, dict) else {"entity": t} for p in pages_of(design["spec"]) for t in p.get("tiles") or []
    ]
    return {t["entity"] for t in tiles if t.get("entity")}


def tile_at(spec: dict[str, Any], index: int) -> dict[str, Any] | None:
    """The tile at flat `index` of a spec's pages, as a dict (a bare entity id is one)."""
    tiles = [t for p in pages_of(spec) for t in p.get("tiles") or []]
    if not 0 <= index < len(tiles):
        return None
    t = tiles[index]
    return {"entity": t} if isinstance(t, str) else t


def with_tile(spec: dict[str, Any], index: int, tile: dict[str, Any] | None) -> dict[str, Any]:
    """`spec` with its flat `index`th tile replaced by `tile`, or without it."""
    spec = copy.deepcopy(spec)
    if "document" in spec:
        spec["pages"] = pages_of(spec)  # put into its document when it is saved
    n = 0
    for page in pages_of(spec):
        tiles = page.get("tiles") or []
        if index < n + len(tiles):
            tiles[index - n : index - n + 1] = [] if tile is None else [tile]
            return spec
        n += len(tiles)
    return spec


def candidates(hass: HomeAssistant, tile: dict[str, Any], limit: int = 20) -> list[str]:
    """Entities a broken tile can take instead, that fit it: the likeliest first (same name, area, then type)."""
    old = tile["entity"]
    kind = ALIASES.get(tile.get("tile"), tile.get("tile")) or default_kind(old.split(".", 1)[0])
    reg, devices = er.async_get(hass), dr.async_get(hass)

    def area(entity_id: str) -> str | None:
        e = reg.async_get(entity_id)
        device = devices.async_get(e.device_id) if e and e.device_id else None
        return (e and e.area_id) or (device and device.area_id) or None

    words = set(old.split(".", 1)[1].split("_"))
    gone_area = area(old)
    ranked = []
    for st in hass.states.async_all():
        if st.entity_id == old or st.state == STATE_UNAVAILABLE:
            continue
        entity = Entity.of(st)
        if not fits(kind, entity, tile.get("size")):
            continue
        name = set(st.entity_id.split(".", 1)[1].split("_")) | set(str(entity.name).casefold().split())
        score = (
            len(words & name),
            bool(gone_area) and area(st.entity_id) == gone_area,
            entity.domain == old.split(".")[0],
        )
        ranked.append((score, st.entity_id))
    ranked.sort(key=lambda x: (-x[0][0], not x[0][1], not x[0][2], x[1]))
    return [e for _, e in ranked[:limit]]


def kept(tile: dict[str, Any], entity: Entity) -> dict[str, Any]:
    """A tile that no longer fits its entity, as the tile that does (its features and size its own default)."""
    out = {k: v for k, v in tile.items() if k not in ("tile", "size", "features", "override")}
    kind = kind_for(entity)
    return out if kind == default_kind(entity.domain) else out | {"tile": kind}


@callback
def async_setup(hass: HomeAssistant) -> None:
    hass.data[HEALTH] = BindingHealth(hass)
    hass.data[HEALTH].async_setup()
