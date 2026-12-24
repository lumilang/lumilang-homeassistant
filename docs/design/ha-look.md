# What a tile looks like: Home Assistant's look on the glass

What a person sees, in words, so a render can be read against it. Changing a
sentence here is a change to the product; changing the tiles without changing
this file is the drift it exists to show.

Read against HA 2026.9's own cards (Tile card with features, light,
thermostat, alarm-panel, media-control, weather-forecast, entities, button,
more-info), rendered in HA's default light and dark theme at 320, 480 and
800 px wide, beside our tiles compiled for 320x240 @ 167 dpi, 480x320 @ 165
and 800x480 @ 133 from the same demo entities. Sheets, per domain, on the
`screenshots` branch: `ha-look/ha-look-{light,climate,cover,lock,media,sensor}.png`.

Two things win over HA when they disagree, and only these two:
**millimetres** (`TOUCH.md` in LumiLang: a target is at least 7 mm, 9 mm
when hit often, 2 mm clear of its neighbour; HA's pixel sizes are desktop
density and would put a 42 px feature button at 6.4 mm on a 167 dpi panel),
and **the panel's contrast floors** (LumiLang's `UI-11`, graded on what the
glass can show). Everything else follows HA.

---

## A tile

A tile is a rounded card, a little lighter than the page, with a **1 px
hairline** in both light and dark, as HA's `ha-card` has. Its corner is
proportional to HA's, 12 of 56: about a fifth of the tile's own row height,
which is 2.5 mm on today's 12 mm row. Inside, on the left, the **icon sits in
a circle** the height of a one-line name and the state together (HA's 36 of
56, about two thirds of the row), centred beside them: a name that wraps to a
second line (where the glass holds two, `spec.py` `_two_lines`) grows the
text, never the circle; to its right the **name above the state**, the name
in `fg` at the heavier weight, the state below it in `muted`. When the entity
is active the circle is the domain's colour, whole, and the glyph `bg` on it,
as the `ha` library's tile draws it; when inactive the circle is `surface-2`
and the glyph `muted`. HA's own 20 % tint is not copied: its glyph on the tint
measured APCA Lc 21-46 against a mark's 45 (amber on HA's light card, 21),
where the whole circle holds 47-76 in every look but night (33-55, night's
floor 30). That icon-in-a-circle is the one shape that says "Home Assistant"
from across the room; it is kept at every size. A value read from across the
room (a sensor's, the weather's temperature, the time) is `title` under its
name; the state line under a name is `label`, not `caption`, so `muted`
holds its 60 floor.

A tile with a **feature** (a brightness or position slider, a mode row,
commands) puts it **below** the name row, full width of the tile, as HA does,
whenever the tile is one column wide or its feature would leave the name
under 60 % of the row; beside the name only on a tile at least two grid
columns wide. A feature control is 9 mm tall (it is hit often) and its keys
are 9 mm square with 2 mm between them; HA's 42 px is not copied.

Tap and hold follow HA's button card, which is what a wall panel is: **a tap
toggles** (a light, switch, fan, input_boolean, the lock through its confirm,
a cover opens or closes) or runs (scene, script, button); **a hold opens the
tile's more-info sheet** (LumiLang `on.hold`). A domain with nothing to toggle
(sensor, weather, climate, alarm, media, camera) opens its sheet on a tap as
well. The sheet is HA's more-info in our form: the name as its title, the big
reading or control in the middle (a percentage above a tall slider for a
light, the setpoint for climate, the keypad for an alarm), and a close key.

## Colour, by domain and state

Each colour below is a token; a look fills it from the HA theme (below), so a
light is amber because HA's `--state-light-active-color` is amber, not because
this file says so.

| Domain, state | HA variable | Token |
|---|---|---|
| light, switch, input_boolean on; binary_sensor on; climate heat_cool | `--state-light-active-color`, `--state-switch-active-color`, `--state-binary_sensor-active-color`, `--state-climate-heat_cool-color` (amber) | `light` |
| climate heat / cool | `--state-climate-heat-color` / `-cool-color` | `heat` / `cool` |
| climate auto; lock locked; person home; alarm armed_* | `--state-climate-auto-color`, `--state-lock-locked-color`, `--state-alarm_control_panel-armed_home-color` | `ok` |
| lock unlocked, jammed; alarm triggered | `--state-lock-unlocked-color`, `--state-alarm_control_panel-triggered-color` | `danger` |
| lock locking/unlocking/open; alarm arming, pending; climate dry | `--state-lock-pending-color` | `warn` |
| cover, valve open | `--state-cover-active-color` (purple) | `shade` (new) |
| fan on; vacuum cleaning; climate fan_only | `--state-fan-active-color` (cyan) | `water` |
| media_player playing | `--state-media_player-active-color` (light blue) | `cool` |
| off, idle, docked, disarmed, closed, unavailable | `--state-inactive-color` | `muted` glyph on `surface-2` |
| sensor, weather, anything else "on" | `--state-icon-color` | `muted` glyph (kept: HA's blue-grey is under the icon floor on a dark 565 card) |

A light's own colour (HA tints its tile with `rgb_color`) is **not** adopted
now: it is a hex literal, the one thing that can look wrong at night; the
light stays `light`.

## Words

The state line says what HA's tile says, from HA's translations, in HA's
number format for the language: `71%` in English (not `71 %`), `Open · 70%`
for a cover with a position, `Heat · 25 °C` with the current temperature at
the entity's precision (not `25.0`), `Disarmed`, `Docked`. A weather tile is
named like any other tile (`Demo Weather South`, `Sunny · 21.6 °C`), not
titled by its temperature. A climate setpoint reads `20.0 °C` when the step is
0.5. A title with a character the panel's face lacks (`♥♥`) drops it; it
never draws a box.

## Icons

Glyphs are Material Design Icons by HA's name: the icon HA shows for an
entity (its `icon`, else the domain and device-class default for its state,
e.g. `mdi:window-shutter-open`, `mdi:lock-open-variant`, `mdi:shield-off`,
`mdi:robot-vacuum`, `mdi:cast`) is the glyph the panel draws. MDI is
Apache-2.0, fetched at build time and compiled as a subset like today's
Phosphor face; a name the subset lacks falls back to the domain's default,
never to another domain's (today the vacuum borrows the house). HA's state
badge on the icon (a flame on a heating thermostat, a snowflake when cooling)
is adopted where the circle is at least 9 mm.

## Type

Kept: Figtree, the panel's face, with its tabular digits and its measured
flash cost. Roboto is not shipped; what makes HA read as HA is the hierarchy,
which is adopted: name heavier than state, state one role smaller and
`muted`, the big reading in `numeral`.

---

## Which theme the panel wears

**Before UI-61 the user's theme did not reach the panel.** `theme.py` swapped
every token for a hex copy of HA's *default* colours; nothing read HA's
themes, the default theme, or dark mode, and `ha_dark` was chosen whether HA
was light or dark. The hex copy also bypassed the panel's derivation: `uicheck.py` on the compiled climate and lock screens (all three
sizes) finds every secondary line, `#9b9b9b` on `#1c1c1c`, at APCA Lc 46.7
against a caption floor of 75, and the cooling glyph `#2196f3` on its tint at
Lc 38.4; and RGB565 turns HA's greys green or pink (`#1c1c1c` lands as
`(24,28,24)`, `#fafafa` as `(255,251,255)`).

What replaced it (#51):

1. **Source.** HA's dark mode is a browser's; a panel has none. So the panel
   wears HA's server-wide default dark theme (`frontend.set_theme`) when one
   is set, else its default theme; `default` means HA's built-in. A theme's `modes.light`/`modes.dark` block
   overrides its base variables for that mode; `var(--x)` references are
   resolved, up to 8 deep, cycles refused.
2. **Mapping** (first variable that resolves wins; then HA's built-in value
   for that variable; then the panel's own derivation):

   | Token | HA variables, in order |
   |---|---|
   | seed (accent, on-accent, accent-container, on-accent-container derived) | `--primary-color` |
   | `bg` | `--lovelace-background` (a colour only), `--primary-background-color` |
   | `surface-1` | `--ha-card-background`, `--card-background-color` |
   | `surface-2` | `--secondary-background-color` |
   | `surface-3` | derived: one ladder step past `surface-2` |
   | `outline` | `--ha-card-border-color`, `--divider-color` |
   | `fg` / `muted` | `--primary-text-color` / `--secondary-text-color` |
   | `ok` / `warn` / `danger` | `--success-color` / `--warning-color` / `--error-color` |
   | `light`, `heat`, `cool`, `water`, `shade` | the state variables in the table above |
   | radius | not yet: `dn/lumilang/theme` has no radius |

   A value that is not a colour (a gradient, an image, `transparent`) counts as
   missing. Mode: a theme's `modes.dark` if it has one, its only mode if it
   has one mode, else dark, unless a theme without modes sets a light page;
   HA's built-in is worn dark.
3. **Live.** A `themes_updated` event (theme reloaded, default changed, dark
   default changed) re-sends the theme, not the documents: the panel re-derives
   and redraws within one second without re-laying out a screen. The panel's
   night mode (`night`, amber) always wins over the HA theme at night.
4. **Contrast on the glass.** The panel snaps every mapped colour to its
   display class (RGB565 on today's panels) before grading, grades the eighteen
   pairs `UI-11` grades, and when a mapped `fg`, `muted`, `on-accent` or
   `on-accent-container` misses its floor it walks that token's lightness until
   it holds, as the derivation does. A mark that misses is walked the same way.
   Greys are snapped to the neutral axis of the lattice (G6 = 2·R5), never
   tinted by the snap. The integration's diagnostics names every token that was
   walked, from what to what.
5. **Per panel.** The panel's options keep one choice, *Look*: `Home
   Assistant theme` (`ha`, the default: 1–4 above), `Home Assistant default,
   dark`/`light` (`ha_dark`/`ha_light`: HA's built-in through the same
   mapping), `Panel theme` (`panel`: its own) or `Seed colour` (`seed`: the
   panel's derivation from a colour the options give). There is no separate
   mode choice. A spec's `theme` overrides the look for its screens.

## Accepted when

- the sheets re-rendered after the change show, at 320, 480 and 800 in both
  modes, the tinted icon circle, the hairline, the domain colours of the table,
  MDI glyphs and HA's state wording on every tile, and read side by side with
  HA's without a caption;
- switching HA's default theme to a custom theme, and its dark default, redraws
  a running panel within a second, with the custom theme's primary colour on
  its accent;
- a custom theme with only `--primary-color` set lands with every other token
  from HA's defaults, and one with an unreadable `--secondary-text-color` lands
  walked, named in diagnostics;
- `uicheck.py` reports no `UI-11` or `TOUCH` error on the compiled screens at
  the three sizes in both modes.
