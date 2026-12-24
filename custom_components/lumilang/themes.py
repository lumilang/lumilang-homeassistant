"""Custom themes: made in the editor or registered in YAML, worn by designs and panels as `custom:<id>`.

A theme has one variant per mode it is worn in: one of dark, light or night, or a light and a dark one that follow Home
Assistant's light/dark mode (`ha_mode`). A variant is a seed, a direction and colour overrides, with `message` (the
`dn/lumilang/theme` a panel is sent) and `shown` (every token as the panel shows it, for a document that carries its
colours). Both are computed by the editor with lumilang-theme (frontend/src/vendor/lumilang-theme, the one
implementation of the derivation) at the pin `pin`; this module only checks them against the panel's contract (theme.py)
and keeps them.

Editor themes (`t<8 hex>`) live in `.storage/lumilang.themes`. YAML themes (`y_<slug>`) follow HA's
`frontend: themes:` pattern under `lumilang: themes:` and are read-only; the editor derives each one once per
content and pin (`async_derive`), and until then a panel is sent its seed, mode and overrides over the panel's own
direction, which needs no derivation. A theme a design wears cannot be deleted.
"""

from __future__ import annotations

from collections.abc import Callable
import copy
import hashlib
import json
import logging
import secrets
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util, slugify
from homeassistant.util.hass_dict import HassKey
import voluptuous as vol

from . import styles, theme as looks
from .const import DOMAIN
from .messages import KeyedError

_LOGGER = logging.getLogger(__name__)
THEMES: HassKey[ThemeStore] = HassKey(f"{DOMAIN}_themes")
STORE_VERSION = 2  # 2: a theme is variants by mode (v1: one seed, direction, mode, overrides, message)
MAX_NAME = 60
MAX_THEMES = 100
FIELDS = ("name", "variants", "pin")
PAIR = ("dark", "light")
SUN = "sun.sun"
PIN_V1 = "3cf26f96b6bef04eee0dd738b504fc0324e53f09"  # the lumilang-theme a v1 theme's message was derived with
MAX_STYLED = 64  # a look's colours kept, by what they derive from (styles.py); the oldest go first


class ThemeError(KeyedError):
    """A theme that cannot be saved or deleted as asked."""


class ThemeNotFound(ThemeError):
    """No theme has that id."""


class ThemeInUse(ThemeError):
    """Designs wear the theme: it stays until they wear another."""


def _hex(value: Any) -> str:
    if not looks.is_hex(value):
        raise vol.Invalid(f"{value!r} is not a colour #rrggbb")
    return value.lower()


def _token(value: Any) -> str:
    if not isinstance(value, str) or not looks.TOKEN_NAME.match(value):
        raise vol.Invalid(f"{value!r} is not a colour token")
    if (kebab := looks.kebab_token(value)) != value:
        _LOGGER.info("lumilang theme: the colour %r is read as %r (LumiLang words are kebab-case)", value, kebab)
    return kebab


OVERRIDES = vol.Schema({_token: _hex})


def _checked(mode: str, variant: dict[str, Any]) -> dict[str, Any]:
    """A variant with its message checked: one a panel takes whole, for this seed and mode, every token of
    lumilang-theme's
    contract and the overrides of a panel's own (none at night, which ignores colours); and `shown`, every token."""
    extras = tuple(k for k in variant["overrides"] if k not in looks.TOKENS)
    took = looks.check_message(variant["message"], looks.TOKENS + extras)
    if took["refused"]:
        raise vol.Invalid(f"a panel would refuse this theme's message: {took['refused']}")
    if took.get("seed") != variant["seed"] or took.get("mode") != mode:
        raise vol.Invalid(f"the {mode} message is for another seed or mode")
    want = set() if mode == "night" else {*looks.TOKENS, *extras}
    if set(took["colors"]) != want:
        raise vol.Invalid("a theme's message gives every colour token, and none at night")
    if set(variant["shown"]) != set(looks.TOKENS):
        raise vol.Invalid("a theme's shown colours name every token")
    message = {"seed": took["seed"], "mode": mode} | ({"colors": took["colors"]} if want else {})
    return {**variant, "message": message, "shown": {k: _hex(v) for k, v in variant["shown"].items()}}


VARIANT = vol.Schema(
    {
        vol.Required("seed"): _hex,
        vol.Required("direction"): vol.In(looks.DIRECTIONS),
        vol.Optional("overrides", default=dict): OVERRIDES,
        vol.Required("message"): dict,
        vol.Required("shown"): dict,
    }
)


def _variants(value: Any) -> dict[str, Any]:
    """One variant in a mode, or a dark and a light one."""
    if not isinstance(value, dict) or not (
        set(value) == set(PAIR) or (len(value) == 1 and set(value) <= {*looks.MODES})
    ):
        raise vol.Invalid("a theme is one of dark, light or night, or a dark and a light variant")
    return {mode: _checked(mode, VARIANT(v)) for mode, v in value.items()}


NAME = vol.All(str, vol.Strip, vol.Length(min=1, max=MAX_NAME))
THEME_SCHEMA = vol.Schema(
    {
        vol.Required("name"): NAME,
        vol.Required("variants"): _variants,
        vol.Required("pin"): vol.Match(r"^[0-9a-f]{40}$"),
    }
)

# YAML, as HA's frontend themes: a name, and a seed, a mode, and colours (overrides); or a `dark:` and a `light:` each.
_YAML_VARIANT = {
    vol.Required("seed"): _hex,
    vol.Optional("direction"): vol.In(looks.DIRECTIONS),
    vol.Optional("colors", default=dict): OVERRIDES,
}
YAML_THEME = vol.Any(
    vol.Schema({**_YAML_VARIANT, vol.Optional("mode", default="dark"): vol.In(looks.MODES)}),
    vol.Schema({vol.Required("dark"): vol.Schema(_YAML_VARIANT), vol.Required("light"): vol.Schema(_YAML_VARIANT)}),
)
CONFIG_THEMES = vol.Any(None, {cv.string: dict})  # each theme is checked on its own (async_set_yaml)


STYLED = "styled:"  # what listeners are told when a look's colours were derived: `styled:<key>`


def styled(
    store: ThemeStore,
    look: str,
    style: str,
    own: dict[str, Any] | None,
    mode: str | None = None,
    panel_mode: str = "dark",
) -> dict[str, Any] | None:
    """`look`'s colours in `style`'s direction (styles.py), {message, shown}: the seed, mode and overrides of the theme
    worn (`own`, its message, for a built-in look; `panel`: the direction's own seed in `panel_mode`), derived in the
    look's direction. None for Standard, at night, and until the editor has derived them (the key is then wanted).
    `mode`: a paired custom theme's variant (else HA's)."""
    direction = styles.direction(style)
    if direction is None:
        return None
    overrides: dict[str, Any] = {}
    if (theme_id := looks.custom_id(look)) is not None:
        got = store.variant(theme_id, mode)
        if got is None:
            return None
        mode, v = got
        if v.get("direction") == direction and v.get("message"):  # already the look's: the theme as it is
            return {"message": v["message"], "shown": v.get("shown") or v["message"].get("colors") or {}}
        seed, overrides = v["seed"], v.get("overrides") or {}
    elif look == "panel":
        seed, mode = "", panel_mode
    else:
        seed, mode = (own or {}).get("seed") or "", (own or {}).get("mode") or "dark"
    if mode == "night":
        return None
    return store.styled(styles.styled_key(direction, seed, mode, overrides))


def look(theme_id: str) -> str:
    """The look a design names to wear the theme."""
    return f"{looks.CUSTOM}{theme_id}"


def ha_mode(hass: HomeAssistant) -> str:
    """Home Assistant's light or dark mode for a wall panel, which has no browser of its own: dark while the sun is
    below the horizon (HA's `sun`), light while it is up; dark without one."""
    sun = hass.states.get(SUN)
    return "light" if sun is not None and sun.state == "above_horizon" else "dark"


def _yaml_theme(name: str, conf: dict[str, Any]) -> dict[str, Any]:
    """A YAML theme as the editor lists it: its variants' seed, direction and overrides, and a key of its content."""
    parts = {m: conf[m] for m in PAIR} if "dark" in conf else {conf["mode"]: conf}
    variants = {
        m: {"seed": v["seed"], "direction": v.get("direction"), "overrides": dict(v.get("colors") or {})}
        for m, v in parts.items()
    }
    key = hashlib.sha256(json.dumps([name, variants], sort_keys=True).encode()).hexdigest()[:16]
    return {
        "id": f"y_{slugify(name)[:36] or 'theme'}",
        "name": name,
        "source": "yaml",
        "variants": variants,
        "key": key,
    }


class _Store(Store[dict[str, Any]]):
    async def _async_migrate_func(self, old_major: int, old_minor: int, old_data: dict[str, Any]) -> dict[str, Any]:
        if old_major > STORE_VERSION:
            raise NotImplementedError(f"themes stored by a newer release ({old_major}.{old_minor})")
        if old_major == 1:
            return {"themes": {i: _from_v1(t) for i, t in old_data.get("themes", {}).items()}, "derived": {}}
        return old_data


class ThemeStore:
    """Every custom theme by id: the editor's, persisted in .storage, and HA's YAML; who to tell when one changes."""

    def __init__(self, hass: HomeAssistant, in_use: Callable[[str], list[str]] = lambda _look: []) -> None:
        self.hass = hass
        self._store = _Store(hass, STORE_VERSION, f"{DOMAIN}.themes")
        self._themes: dict[str, dict[str, Any]] = {}
        self._yaml: dict[str, dict[str, Any]] = {}
        self._derived: dict[
            str, dict[str, Any]
        ] = {}  # a YAML theme's editor-derived variants, by id: {key, pin, variants}
        self._listeners: list[Callable[[set[str]], None]] = []
        self._in_use = in_use  # the names of the designs wearing a look
        # A look's colours (styles.py) by `styles.styled_key`: {pin, message, shown}, the editor's derivation; and the
        # keys a panel asked for that none has derived yet (the editor derives them as it loads).
        self._styled: dict[str, dict[str, Any]] = {}
        self.wanted: set[str] = set()

    async def async_load(self) -> None:
        stored = await self._store.async_load() or {}
        self._themes, self._derived = stored.get("themes", {}), stored.get("derived", {})
        for theme in self._themes.values():  # colours a theme overrides, as the contract spells them now
            for variant in theme.get("variants", {}).values():
                variant["overrides"] = {looks.kebab_token(k): v for k, v in variant.get("overrides", {}).items()}
        self._styled = stored.get("styled", {})

    def styled(self, key: str) -> dict[str, Any] | None:
        """A look's colours derived from `key` (styles.styled_key) at this lumilang-theme: {message, shown}; None until
        the
        editor derives them, and the key is then wanted."""
        got = self._styled.get(key)
        if got is not None and got["pin"] == looks.PIN:
            return {"message": got["message"], "shown": got["shown"]}
        self.wanted.add(key)
        return None

    async def async_set_styled(self, key: str, pin: str, message: Any, shown: Any) -> None:
        """A look's colours as the editor derived them, checked as a theme's variant is."""
        try:
            direction, seed, mode, overrides = json.loads(key)
        except (ValueError, TypeError) as err:
            raise vol.Invalid("not a look's key") from err
        if direction not in looks.DIRECTIONS or mode not in looks.MODES or not isinstance(overrides, dict):
            raise vol.Invalid("not a look's key")
        if pin != looks.PIN:
            raise vol.Invalid(f"derived with lumilang-theme {pin}, this integration speaks {looks.PIN}")
        variant = _checked(
            mode,
            VARIANT(
                {
                    "seed": (message or {}).get("seed"),
                    "direction": direction,
                    "overrides": overrides,
                    "message": message,
                    "shown": shown,
                }
            ),
        )
        if seed and variant["seed"] != seed:
            raise vol.Invalid("the message is for another seed")
        self._styled.pop(key, None)
        self._styled[key] = {"pin": pin, "message": variant["message"], "shown": variant["shown"]}
        while len(self._styled) > MAX_STYLED:
            del self._styled[next(iter(self._styled))]
        self.wanted.discard(key)
        await self._changed({STYLED + key})

    @callback
    def async_set_yaml(self, conf: Any) -> None:
        """HA's YAML themes (`lumilang: themes:`), at setup and on `lumilang.reload_themes`. A theme YAML gets
        wrong is left out with a warning; the others stand. Two names with one slug get `_2`, ... in YAML's order."""
        before = self._yaml
        self._yaml = {}
        for name, c in (conf if isinstance(conf, dict) else {}).items():
            try:
                t = _yaml_theme(NAME(name), YAML_THEME(c))
            except vol.Invalid as err:
                _LOGGER.warning("lumilang theme %r left out: %s", name, err)
                continue
            base, n = t["id"], 2
            while t["id"] in self._yaml:
                t["id"], n = f"{base}_{n}", n + 1
            self._yaml[t["id"]] = t
        self._tell({i for i in {*before, *self._yaml} if before.get(i) != self._yaml.get(i)})

    @callback
    def async_listen(self, listener: Callable[[set[str]], None]) -> Callable[[], None]:
        """`listener(ids)` after themes were saved, derived, reloaded or deleted."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    def _view(self, theme_id: str) -> dict[str, Any] | None:
        if theme_id in self._themes:
            return {**self._themes[theme_id], "source": "editor"}
        if (t := self._yaml.get(theme_id)) is None:
            return None
        derived = self._derived.get(theme_id)
        fresh = derived is not None and derived["key"] == t["key"]
        variants = {
            m: {
                **v,
                **(
                    {k: derived["variants"][m][k] for k in ("direction", "message", "shown")}
                    if fresh
                    else {"message": None}
                ),
            }
            for m, v in t["variants"].items()
        }
        rederived = fresh and derived.get("rederived", False)
        return {
            **t,
            "variants": variants,
            "pin": derived["pin"] if fresh else None,
            "read_only": True,
            "rederived": rederived,
        }

    def list(self) -> list[dict[str, Any]]:
        views = [self._view(i) for i in (*self._themes, *self._yaml)]
        return copy.deepcopy(sorted((v for v in views if v), key=lambda t: t["name"].casefold()))

    def get(self, theme_id: str) -> dict[str, Any] | None:
        found = self._view(theme_id)
        return copy.deepcopy(found) if found else None

    def variant(self, theme_id: str, mode: str | None = None) -> tuple[str, dict[str, Any]] | None:
        """The variant a panel wears now (`mode`: dark or light, else HA's), with its mode; None: no such theme."""
        found = self._view(theme_id)
        if found is None:
            return None
        variants = found["variants"]
        if len(variants) == 1:
            return next(iter(variants.items()))
        m = mode if mode in PAIR else ha_mode(self.hass)
        return m, variants[m]

    def message(self, theme_id: str, mode: str | None = None) -> dict[str, Any] | None:
        """The `dn/lumilang/theme` for the theme now; for a YAML theme not derived yet, its seed, mode and overrides
        over
        the panel's own direction (no derivation needed)."""
        got = self.variant(theme_id, mode)
        return _message(*got) if got else None

    def shown(self, theme_id: str, mode: str | None = None) -> dict[str, Any] | None:
        """The message with every token as the panel shows it, for a document that carries its colours."""
        got = self.variant(theme_id, mode)
        return _shown(*got) if got else None

    def by_mode(self) -> dict[str, dict[str, Any]]:
        """Every theme's message, shown colours and variant by mode, by id: what the editor's own compiler wears."""
        views = (self._view(i) for i in (*self._themes, *self._yaml))
        return {
            t["id"]: {
                m: {
                    "message": _message(m, v),
                    "shown": _shown(m, v),
                    "variant": {"seed": v["seed"], "direction": v.get("direction") or "", "overrides": v["overrides"]},
                }
                for m, v in t["variants"].items()
            }
            for t in views
            if t
        }

    def paired(self, theme_id: str) -> bool:
        found = self._view(theme_id)
        return found is not None and len(found["variants"]) == 2

    async def async_create(self, data: dict[str, Any]) -> dict[str, Any]:
        if len(self._themes) >= MAX_THEMES:
            raise ThemeError("too_many_themes", max=MAX_THEMES)
        valid = THEME_SCHEMA({k: v for k, v in data.items() if k in FIELDS})
        self._check_name(valid["name"])
        theme_id = f"t{secrets.token_hex(4)}"
        while theme_id in self._themes:
            theme_id = f"t{secrets.token_hex(4)}"
        now = dt_util.utcnow().isoformat()
        self._themes[theme_id] = {"id": theme_id, **valid, "rev": 1, "created": now, "updated": now}
        await self._changed({theme_id})
        return self.get(theme_id) or {}

    async def async_update(self, theme_id: str, changes: dict[str, Any], rederived: bool = False) -> dict[str, Any]:
        """Save `changes` over an editor theme. `rederived`: the editor derived it again for a new lumilang-theme pin
        (its list says so until the next save)."""
        current = self._require(theme_id)
        if "variants" in changes and "pin" not in changes:
            raise vol.Invalid("new variants carry the lumilang-theme pin they were derived with")
        merged = {k: current[k] for k in FIELDS} | {k: v for k, v in changes.items() if k in FIELDS}
        # A rename leaves the variants as stored (a v1 night theme's lack `shown` until derived again).
        valid = THEME_SCHEMA(merged) if "variants" in changes else {**merged, "name": NAME(merged["name"])}
        self._check_name(valid["name"], theme_id)
        now = dt_util.utcnow().isoformat()
        rev = current["rev"] + 1
        self._themes[theme_id] = {**current, **valid, "rev": rev, "updated": now, "rederived": rederived}
        await self._changed({theme_id})
        return self.get(theme_id) or {}

    async def async_derive(self, theme_id: str, key: str, pin: str, variants: dict[str, Any]) -> dict[str, Any]:
        """A YAML theme as the editor derived it (its content `key`, at lumilang-theme `pin`), checked like a saved
        one."""
        yaml_theme = self._yaml.get(theme_id)
        if yaml_theme is None:
            raise ThemeNotFound("no_theme", theme_id=theme_id)
        if key != yaml_theme["key"]:
            raise ThemeError("theme_yaml_changed", name=yaml_theme["name"])
        full = {m: {**yaml_theme["variants"][m], **variants.get(m, {})} for m in yaml_theme["variants"]}
        for v in full.values():
            v["direction"] = v["direction"] or looks.LUMILANG_THEME["default"]["direction"]
        checked = THEME_SCHEMA({"name": yaml_theme["name"], "variants": full, "pin": pin})
        was = self._derived.get(theme_id)
        self._derived[theme_id] = {
            "key": key,
            "pin": pin,
            "variants": checked["variants"],
            "rederived": was is not None,
        }
        await self._changed({theme_id})
        return self.get(theme_id) or {}

    async def async_delete(self, theme_id: str) -> None:
        self._require(theme_id)
        if wearing := self._in_use(look(theme_id)):
            raise ThemeInUse("theme_in_use", designs=", ".join(sorted(wearing)))
        del self._themes[theme_id]
        await self._changed({theme_id})

    async def async_duplicate(self, theme_id: str, name: str | None = None) -> dict[str, Any]:
        source = self._require(theme_id)
        name = name or self._free_name(f"{source['name']} copy")
        return await self.async_create({**{k: source[k] for k in FIELDS}, "name": name})

    def _require(self, theme_id: str) -> dict[str, Any]:
        if theme_id in self._yaml:
            raise ThemeError("theme_yaml_read_only", name=self._yaml[theme_id]["name"])
        if theme_id not in self._themes:
            raise ThemeNotFound("no_theme", theme_id=theme_id)
        return self._themes[theme_id]

    def _by_name(self, name: str) -> dict[str, Any] | None:
        return next(
            (t for t in (*self._themes.values(), *self._yaml.values()) if t["name"].casefold() == name.casefold()), None
        )

    def _check_name(self, name: str, own_id: str | None = None) -> None:
        taken = self._by_name(name)
        if taken and taken["id"] != own_id:
            raise ThemeError("theme_name_taken", name=name)

    def _free_name(self, base: str) -> str:
        name, n = base[:MAX_NAME], 2
        while self._by_name(name):
            name, n = f"{base[: MAX_NAME - 4]} {n}", n + 1
        return name

    async def _save(self) -> None:
        await self._store.async_save({"themes": self._themes, "derived": self._derived, "styled": self._styled})

    async def _changed(self, ids: set[str]) -> None:
        await self._save()
        self._tell(ids)

    def _tell(self, ids: set[str]) -> None:
        if ids:
            for listener in list(self._listeners):
                listener(ids)


def _message(mode: str, v: dict[str, Any]) -> dict[str, Any]:
    if v.get("message"):
        return v["message"]
    return {"seed": v["seed"], "mode": mode} | (
        {"colors": v["overrides"]} if v["overrides"] and mode != "night" else {}
    )


def _shown(mode: str, v: dict[str, Any]) -> dict[str, Any]:
    msg = _message(mode, v)
    return {**msg, "colors": v["shown"]} if v.get("shown") else msg


def _from_v1(theme: dict[str, Any]) -> dict[str, Any]:
    """A v1 theme (one mode): its one variant, at the pin its message was derived with; `shown` is the message's colours
    (at night, which sends none, the editor derives it again at its next load: the pin is left unknown)."""
    mode = theme["mode"]
    colors = theme["message"].get("colors")
    variant = {k: theme[k] for k in ("seed", "direction", "overrides", "message")} | {"shown": colors or {}}
    keep = {k: theme[k] for k in ("id", "name", "rev", "created", "updated")}
    return keep | {"variants": {mode: variant}, "pin": PIN_V1 if colors else "0" * 40}
