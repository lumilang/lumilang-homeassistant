"""Looks: which theme a panel wears, and Home Assistant's theme as the panel's theme message (UI-61).

A look is `ha` (HA's default theme, followed live), `ha_dark`/`ha_light` (HA's built-in theme),
`panel` (the panel's own), `seed` (the panel's derivation from one colour) or `custom:<id>`, a theme the
editor built (themes.py: its message is computed by the editor's lumilang-theme and held to the contract
here by `check_message`; documents in it are the panel look's). An HA look is sent as a
retained `dn/lumilang/theme`; the panel derives, snaps, walks what misses its floors and answers on
`up/lumilang/theme`. Documents keep colour tokens, so a theme change costs a message, not a document.
A panel that never answered (firmware before UI-61) gets the same colours as hex in each document.
"""

from __future__ import annotations

from collections.abc import Callable
import json
from pathlib import Path
import re
from typing import Any

THEMES = ("ha", "ha_dark", "ha_light", "panel", "seed")
DEFAULT_THEME = "ha"
HA_LOOKS = ("ha", "ha_dark", "ha_light")
CUSTOM = "custom:"  # a custom theme's look: `custom:<id>` (themes.py)
CUSTOM_LOOK = re.compile(r"^custom:(t[0-9a-f]{8}|y_[a-z0-9_]{1,40})$")  # made in the editor, or in YAML (themes.py)


def custom_id(look: str) -> str | None:
    """The custom theme a look names, or None for a built-in look."""
    return look.removeprefix(CUSTOM) if look.startswith(CUSTOM) else None


def baked(look: str) -> bool:
    """A look whose colours go into the document as hex for a panel that takes no theme message (UI-61)."""
    return look in HA_LOOKS or look.startswith(CUSTOM)


# What the integration reads of the vendored lumilang-theme (scripts/lumilang_theme.py writes it): its pin, and the
# theme contract's colour tokens (in the panel's order), modes and directions. A panel that names a contract of its own
# (`panel_tokens`) is held to that one instead; a contract bump is a re-pin, not a code change.
LUMILANG_THEME = json.loads((Path(__file__).parent / "lumilang_theme.json").read_text())
PIN: str = LUMILANG_THEME["pin"]
TOKENS: tuple[str, ...] = tuple(LUMILANG_THEME["colors"])
MODES: tuple[str, ...] = tuple(LUMILANG_THEME["modes"])
DIRECTIONS: tuple[str, ...] = tuple(LUMILANG_THEME["directions"])
TOKEN_NAME = re.compile(r"^[a-z][a-z0-9_-]{0,22}$")  # a colour token a panel may define (plug_view.c refuses longer)
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
_REFUSED_MAX = 8


def panel_tokens(announce: dict[str, Any] | None, report: dict[str, Any] | None) -> tuple[str, ...]:
    """The colour tokens a panel defines: its `up/lumilang/theme` report's `contract.colors`, else its announce's
    `theme_contract.colors`, else lumilang-theme's contract (what every panel so far draws)."""
    for where in ((report or {}).get("contract"), (announce or {}).get("theme_contract")):
        colors = where.get("colors") if isinstance(where, dict) else None
        if isinstance(colors, list) and colors and all(isinstance(c, str) and TOKEN_NAME.match(c) for c in colors):
            return tuple(dict.fromkeys(colors))
    return TOKENS


def for_panel(msg: dict[str, Any] | None, tokens: tuple[str, ...]) -> dict[str, Any] | None:
    """A theme message with only the colours `tokens` names: a token the panel does not define is left out."""
    if not msg or "colors" not in msg:
        return msg
    return {**msg, "colors": {k: v for k, v in msg["colors"].items() if k in tokens}}


def worn_mode(report: dict[str, Any] | None) -> str | None:
    """The mode a panel says it wears now: its `up/lumilang/theme` answer names the theme as `<direction>-<mode>`
    (`hearth-light`); None when it has not answered, answered an error, or names no mode."""
    if not isinstance(report, dict) or report.get("error"):
        return None
    name = str(report.get("theme") or "")
    return next((m for m in MODES if name.endswith(f"-{m}")), None)


def worn(sent: dict[str, Any] | None, report: dict[str, Any] | None) -> dict[str, Any] | None:
    """The theme message a live view draws to match the glass: what HA sent the panel, with the mode the panel says it
    wears (its own look has no message at all, and a person's pick on the glass beats the server's `mode`). A server's
    `colors` hold only while the glass wears the mode the server named (the panel's `ignored` says so too)."""
    mode = worn_mode(report)
    if mode is None:
        return sent
    out = dict(sent or {})
    named = out.get("mode")
    out["mode"] = mode
    if "colors" in out and (named not in (None, mode) or (report or {}).get("ignored")):
        del out["colors"]
    return out


# HA's frontend built-ins (color.globals.ts), by variable name; alpha colours composited on the card.
_BUILTIN = {
    "primary-color": "#009ac7",
    "success-color": "#43a047",
    "warning-color": "#ffa600",
    "error-color": "#db4437",
    "amber-color": "#ffc107",
    "deep-orange-color": "#ff6f22",
    "blue-color": "#2196f3",
    "cyan-color": "#00bcd4",
    "purple-color": "#926bc7",
    "state-light-active-color": "var(--amber-color)",
    "state-climate-heat-color": "var(--deep-orange-color)",
    "state-climate-cool-color": "var(--blue-color)",
    "state-fan-active-color": "var(--cyan-color)",
    "state-cover-active-color": "var(--purple-color)",
}
_BUILTIN_MODE = {
    "dark": {
        "primary-background-color": "#111111",
        "card-background-color": "#1c1c1c",
        "secondary-background-color": "#2a2a2a",
        "divider-color": "#2c2c2c",
        "primary-text-color": "#e1e1e1",
        "secondary-text-color": "#9b9b9b",
    },
    "light": {
        "primary-background-color": "#fafafa",
        "card-background-color": "#ffffff",
        "secondary-background-color": "#ededed",
        "divider-color": "#e0e0e0",
        "primary-text-color": "#212121",
        "secondary-text-color": "#727272",
    },
}
# Token: the HA variables that fill it, first that resolves wins (docs/design/ha-look.md).
MAPPING = {
    "bg": ("lovelace-background", "primary-background-color"),
    "surface-1": ("ha-card-background", "card-background-color"),
    "surface-2": ("secondary-background-color",),
    "outline": ("ha-card-border-color", "divider-color"),
    "fg": ("primary-text-color",),
    "muted": ("secondary-text-color",),
    "ok": ("success-color",),
    "warn": ("warning-color",),
    "danger": ("error-color",),
    "light": ("state-light-active-color",),
    "heat": ("state-climate-heat-color",),
    "cool": ("state-climate-cool-color",),
    "water": ("state-fan-active-color",),
    "shade": ("state-cover-active-color",),
}
TINTED = ("accent", "ok", "warn", "danger", "light", "heat", "cool", "water", "shade")
_CHOICE = re.compile(r"(?<![=!]=)(?<![=!]= )'([a-z][a-z0-9-]*)'(?!\s*[=!]=)")  # a word a string chooses, not compares
TINT_OPACITY = 20  # HA's icon circle: the mark at 20 % over the card
_DEPTH = 8
_VAR = re.compile(r"var\(\s*--([\w-]+)\s*(?:,\s*(.+))?\)", re.S)
_RGB = re.compile(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(?:,\s*([\d.]+%?)\s*)?\)")


def _colour(value: Any, variables: dict[str, Any], depth: int = 0, seen: frozenset[str] = frozenset()) -> str | None:
    """`value` as #rrggbb, `var()` resolved; None for what is not an opaque colour, too deep or a cycle."""
    if not isinstance(value, str) or depth > _DEPTH:
        return None
    v = value.strip().lower()
    if m := _VAR.fullmatch(v):
        name, fallback = m[1], m[2]
        got = None if name in seen else _colour(variables.get(name), variables, depth + 1, seen | {name})
        return got or _colour(fallback, variables, depth + 1, seen)
    if re.fullmatch(r"#[0-9a-f]{3}", v):
        return "#" + "".join(c * 2 for c in v[1:])
    if re.fullmatch(r"#[0-9a-f]{6}", v):
        return v
    if (m := _RGB.fullmatch(v)) and m[4] in (None, "1", "1.0", "100%") and all(int(x) <= 255 for x in m.groups()[:3]):
        return "#" + "".join(f"{int(x):02x}" for x in m.groups()[:3])
    return None


def _pick(names: tuple[str, ...], variables: dict[str, Any]) -> str | None:
    return next((c for n in names if (c := _colour(variables.get(n), variables))), None)


def _is_light(hex_colour: str) -> bool:
    r, g, b = (int(hex_colour[i : i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b > 127


def message(theme: dict[str, Any] | None, mode: str | None = None) -> dict[str, Any]:
    """The `dn/lumilang/theme` message for an HA theme (None: HA's built-in) in `mode`, or the theme's own."""
    theme = {k.removeprefix("--"): v for k, v in (theme or {}).items()}
    modes = theme.pop("modes", None) or {}
    if mode is None:
        mode = "dark" if "dark" in modes or not modes else "light"
    own = {**theme, **{k.removeprefix("--"): v for k, v in (modes.get(mode) or {}).items()}}
    if not modes and mode == "dark":
        # A theme with no modes sets its own ground: a light one is worn light.
        bg = _pick(MAPPING["bg"], {**_BUILTIN, **_BUILTIN_MODE["dark"], **own})
        mode = "light" if bg and _is_light(bg) else "dark"
    builtin = {**_BUILTIN, **_BUILTIN_MODE[mode]}
    variables = {**builtin, **own}
    colors = {t: _pick(names, variables) or _pick(names, builtin) for t, names in MAPPING.items()}
    seed = _pick(("primary-color",), variables) or _BUILTIN["primary-color"]
    return {"seed": seed, "mode": mode, "colors": colors}


def frontend(themes: dict[str, Any], default: str | None, dark: str | None) -> dict[str, Any]:
    """The message for HA's server-wide themes: its default dark theme if set, else its default theme.

    HA's dark mode is a browser's; a wall panel with no browser takes the dark default first.
    """
    name = dark or default
    return message(themes.get(name) if name else None)


def look_message(
    look: str, seed: str | None, ha: dict[str, Any], custom: Callable[[str], dict[str, Any] | None] | None = None
) -> dict[str, Any] | None:
    """What `dn/lumilang/theme` carries for a look; None clears it (the panel's own theme). `custom`: a custom theme's
    message by id; a custom look whose theme is gone is the panel's own."""
    if (theme_id := custom_id(look)) is not None:
        return custom(theme_id) if custom else None
    if look == "ha":
        return ha
    if look in ("ha_dark", "ha_light"):
        return message(None, look[3:])
    if look == "seed":
        return {"seed": _colour(seed, {}) or _BUILTIN["primary-color"]}
    return None


def _refuse(refused: dict[str, str], key: Any, why: str) -> None:
    if len(refused) < _REFUSED_MAX:
        refused[re.sub(r"[^A-Za-z0-9_-]", "?", str(key)[:23])] = why


def is_hex(value: Any) -> bool:
    return isinstance(value, str) and bool(_HEX.match(value))


def kebab_token(name: str) -> str:
    """The contract's spelling of a colour token: a theme saved before LumiLang words went kebab-case names `surface_1`,
    and it is read as `surface-1`. Any other name (a panel's own token) stands as it is."""
    kebab = name.replace("_", "-")
    return kebab if name not in TOKENS and kebab in TOKENS else name


def check_message(msg: Any, tokens: tuple[str, ...] = TOKENS) -> dict[str, Any]:
    """What a panel takes from a `dn/lumilang/theme` message and what it refuses, as its plug_view.c reads it
    (lumilang-theme's checkMessage, in the panel's words): `{seed?, mode?, colors, refused}`."""
    out: dict[str, Any] = {"colors": {}, "refused": {}}
    if not isinstance(msg, dict):
        return out
    for k, v in msg.items():
        if k == "seed":
            if is_hex(v):
                out["seed"] = v.lower()
            else:
                _refuse(out["refused"], k, "not #rrggbb")
        elif k == "mode":
            if v in MODES:
                out["mode"] = v
            else:
                _refuse(out["refused"], k, "not dark, light or night")
        elif k == "colors" and isinstance(v, dict):
            for t, c in v.items():
                if t not in tokens:
                    _refuse(out["refused"], t, "not a token")
                elif not is_hex(c):
                    _refuse(out["refused"], t, "not #rrggbb")
                else:
                    out["colors"][t] = c.lower()
        else:
            _refuse(out["refused"], k, "not seed, mode or colors")
    return out


def _rgb(c: str) -> tuple[int, ...]:
    return tuple(int(c[i : i + 2], 16) for i in (1, 3, 5))


def _mix(fg: str, bg: str, share: float) -> str:
    a, b = _rgb(fg), _rgb(bg)
    return "#" + "".join(f"{round(x * share + y * (1 - share)):02x}" for x, y in zip(a, b, strict=True))


def _apca(txt: str, bg: str) -> float:
    """APCA 0.0.98G-4g Lc of `txt` on `bg`, as lumilang-theme's `contrast` computes it (negative: light on dark)."""

    def y(c: str) -> float:
        r, g, b = ((v / 255) ** 2.4 for v in _rgb(c))
        v = 0.2126729 * r + 0.7151522 * g + 0.0721750 * b
        return v + (0.022 - v) ** 1.414 if v < 0.022 else v

    yt, yb = y(txt), y(bg)
    if yb > yt:
        s = (yb**0.56 - yt**0.57) * 1.14
        return 0.0 if s < 0.1 else (s - 0.027) * 100
    s = (yb**0.65 - yt**0.62) * 1.14
    return 0.0 if s > -0.1 else (s + 0.027) * 100


def _wcag(a: str, b: str) -> float:
    def lum(c: str) -> float:
        r, g, b_ = (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in (x / 255 for x in _rgb(c)))
        return 0.2126 * r + 0.7152 * g + 0.0722 * b_

    la, lb = lum(a), lum(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


# The floors a panel walks a given colour to (display-fleet lumilang/theme.json `floors.colour`): secondary text on a
# card, a mark on the ground. A panel before UI-61, and the editor's renderer, draw the hex as given: it is brought to
# the same floors here, toward `fg`, not along the panel's lightness walk, so a hue may differ a little (display-fleet
# #1507). `accent` stays the seed: `on-accent` is HA's white on it.
_FLOORS = {"muted": ("surface-1", 60, 4.5), **{t: ("bg", 45, 3.0) for t in TINTED if t != "accent"}}


MARK_CONTRAST = 1.6  # a coloured mark on a card: Home Assistant's own amber on white; the words beside it say the state


def _legible(c: dict[str, str], marks: bool = False) -> dict[str, str]:
    """`c` with each colour of _FLOORS mixed toward `fg`, in twentieths, until it holds its floor on its ground.
    `marks`: what a card fills and draws with, in the theme's own colours where Home Assistant's cards wear them."""
    out = dict(c)
    for token, (ground, lc, ratio) in _FLOORS.items():
        if marks and token != "muted":
            lc, ratio = 0, MARK_CONTRAST
        base = out[token]
        for k in range(21):
            out[token] = _mix(c["fg"], base, k / 20)
            if abs(_apca(out[token], c[ground])) >= lc and _wcag(out[token], c[ground]) >= ratio:
                break
    return out


KEY_CONTRAST = 1.35  # a key against its card, at least; many themes leave less between their surfaces


def keyed(msg: dict[str, Any]) -> dict[str, Any]:
    """`msg` with keys that stand out from the card and whose text reads: the theme's own `surface-2` where it does
    both, else the card's colour moved toward the text's, as little as it takes."""
    c = msg["colors"]
    ground, fg, key = c["surface-1"], c["fg"], c["surface-2"]
    text = min(4.5, _wcag(fg, ground) * 0.75)  # a theme whose text is faint on its card cannot do better on a key
    if _wcag(key, ground) < KEY_CONTRAST or _wcag(fg, key) < text:
        steps = (_mix(fg, ground, k / 40) for k in range(1, 20))
        key = next((v for v in steps if _wcag(v, ground) >= KEY_CONTRAST), key)
    return {**msg, "card": True, "colors": {**c, "surface-2": key, "on-accent": on(msg["seed"])}}


def on(ground: str) -> str:
    """The text colour on `ground`: white as Home Assistant's, or dark where white would not read."""
    return "#ffffff" if _wcag("#ffffff", ground) >= 3 else "#141414"


def palette(look: str, msg: dict[str, Any] | None) -> dict[str, Any]:
    """Token (and `_tint`) → what the document names instead: hex for a panel before UI-61."""
    if look not in HA_LOOKS:
        tints = {f"{t}_tint": "surface-3" for t in TINTED}
        # A panel before LumiLang's UI-62 has no `shade`.
        out = {**tints, "accent_tint": "accent-container", "shade": "accent", "shade_tint": "accent-container"}
        if not (colors := (msg or {}).get("colors")):
            return out
        # A message naming every token (a custom theme's): as hex, for a renderer or panel that takes no message.
        return {**{k: colors.get(v, v) for k, v in out.items()}, **colors}
    if not msg:
        return {f"{t}_tint": {"background-color": t, "background-opacity": TINT_OPACITY} for t in TINTED}
    c = msg["colors"]
    surface_3 = _mix(c["fg"], c["surface-2"], 0.06)
    out = _legible({"on-accent": "#ffffff", **c, "accent": msg["seed"], "surface-3": surface_3}, bool(msg.get("card")))
    return {**out, **{f"{t}_tint": _mix(out[t], c["surface-1"], TINT_OPACITY / 100) for t in TINTED}}


# What an HA look adds to a class: HA's ha-card hairline, in light and dark.
_HAIRLINE = {name: {"border-width": 1, "border-color": "outline"} for name in ("tile", "ha_tile")}


def apply(doc: dict[str, Any], look: str, msg: dict[str, Any] | None = None) -> dict[str, Any]:
    """The document in `look`; `msg` puts its colours in as hex, for a panel that cannot take the message."""
    colours = palette(look, msg)
    words = palette(look, {**msg, "card": False}) if msg and msg.get("card") else colours  # a text holds its floor
    classes = doc.get("classes") or {}
    if look in HA_LOOKS:
        for name, extra in _HAIRLINE.items():
            if name in classes:
                classes[name] = {**classes[name], **extra}

    def named(x: str, colours: dict[str, Any]) -> Any:
        """A token's colour; in a choice, each token it names ("{on == 1 ? 'accent' : 'fg'}"), a tint left alone."""
        if not x.startswith("{"):
            return colours.get(x, x)
        return _CHOICE.sub(lambda m: f"'{c}'" if isinstance(c := colours.get(m[1]), str) else m[0], x)

    def walk(v: Any) -> Any:
        if isinstance(v, list):
            return [walk(x) for x in v]
        if not isinstance(v, dict):
            return v
        out: dict[str, Any] = {}
        for k, x in v.items():
            # `tone`: a library tile's colour parameter (FMT-5), a token like any colour key.
            coloured = (k.endswith("color") or k in ("tint", "tone")) and isinstance(x, str)
            got = named(x, words if k == "color" else colours) if coloured else walk(x)
            if isinstance(got, dict) and isinstance(x, str):
                out.update(got if k == "background-color" else {k: x})  # a tint: the mark, faded
            else:
                out[k] = got
        return out

    return walk(doc)
