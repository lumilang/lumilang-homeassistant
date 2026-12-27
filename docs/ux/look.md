# Look and feel

Two surfaces with two visual languages: the **editor and LumiLang pages look
like Home Assistant**, and **the panel looks like a Home Assistant tile on
glass** (`../design/ha-look.md`, which stays the reference for tiles; this
file adds the editor and the polish items). The prototype shows both at
https://claude.ai/artifact/Fz5EU1gDzkwfj4xvyrmAXb.

## The editor in HA's visual language

Build from HA's own frontend, not a lookalike:

- **Components.** `ha-card`, `ha-button`, `ha-icon-button`,
  `ha-textfield`, `ha-icon-picker`, `ha-selector` (entity, action, state,
  area), `ha-dialog`, `ha-list-item`, `ha-tabs` / `ha-segmented-button`,
  `ha-alert`, `ha-circular-progress`. The editor is a web component that
  receives `hass` like any HA panel (`panel_custom`), so these are available.
  The custom parts are the canvas, the palette's drag rows and the board
  cards.
- **Colour.** Only HA variables: `--primary-color` (selection outline,
  insertion bar, primary buttons), `--card-background-color`,
  `--primary-background-color` (panes), `--secondary-background-color`
  (canvas ground), `--divider-color` (pane borders, 1 px),
  `--primary-text-color`, `--secondary-text-color`, `--error-color`,
  `--warning-color`, `--success-color`, and the `--state-*-color` variables
  for entity icons in the palette. So the editor follows the user's theme and
  dark mode with no work; `hass.themes.darkMode` sets the page's
  `color-scheme`, so native controls and scrollbars follow it too.
- **Type.** HA's: `--paper-font-*` / `--ha-font-*` (Roboto, HA's sizes).
  Pane titles 14 px medium, uppercase 0.4px letter-spacing, secondary text
  colour, like HA's settings sections. Tile names in the palette 14 px
  regular, secondary lines 12 px.
- **Spacing.** HA's 8 px rhythm: 16 px pane padding, 8 px between palette
  rows, 24 px between inspector sections, 12 px card radius
  (`--ha-card-border-radius`).
- **Elevation.** None for panes (flat, divider lines, as HA settings pages).
  The canvas's panel is the one object with depth: a device bezel (the
  panel's own frame colour, 3 mm scaled) and a soft shadow
  (`0 8px 24px rgb(0 0 0 / 0.18)`), so the eye goes to it.
- **Motion.** 150–200 ms, ease-out, for tiles making room during a drag,
  pane changes and the save bar. `prefers-reduced-motion` turns tile shifts
  into instant moves.
- **Focus.** HA's focus ring on every control; a selected tile's outline is
  2 px `--primary-color` with a 2 px gap so it reads on any tile colour.
- **Icons.** HA's MDI via `ha-icon`: `lumilang:logo` (the LumiLang sidebar entry and mark),
  `mdi:view-grid-plus` (new design), `mdi:compare` (compare boards),
  `mdi:gesture-tap` (Try it), `mdi:undo` / `mdi:redo`.

## The panel: polish on today's tiles

Read against `../design/ha-look.md` and the library in LumiLang
`lumilang/lib/ha`, the tiles are close to HA's and legible. What to change,
concretely:

1. **One set of tiles.** The integration builds tiles in `tiles.py`; the
   gallery and `lumilang/lib/ha` are a second set (FMT-5 joins them). Compile the
   editor's designs to `lumilang/lib/ha`'s components, so press feedback and state
   motion (below) come with every tile.
2. **Tap target is the whole tile, no duplicate switch.** `ctl_switch` draws
   an icon circle *and* an iOS-style switch pill on a 1×1 tile, and a tap
   anywhere toggles. HA's tile card has no pill. Drop the pill on 1×1 and keep
   it only on 2×1 rows where a name is long; the circle's tint already says on
   or off. The pill is the default (`no_pill: false`); a 1×1 placement passes
   `no_pill: true`.
3. **State text and icon fade instead of swapping.** Today on/off swaps two
   hidden labels and two hidden images (`ctl_switch`'s `hidden` pairs), which
   cuts instantly. Use one label with a picked text (`"{on == 1 ? 'On' : 'Off'}"`) and one image with a picked `src`, so they fade
   through under the `state` role (UI-66's fade-through).
4. **Press feedback on every tappable tile** via `while`: the tile's surface
   fades to `surface-2` (`{"state": "pressed", "background-color":
   "surface-2"}`, back over 120 ms on release), and its icon circle scales at
   once (`{"state": "pressed", "scale": {"to": 90, "duration": 0}}` on the
   circle). A tile with no icon circle, or one on a round face where the circle
   is hidden, takes the colour alone. The scale stays on the circle, never the
   whole tile: a transformed widget is drawn through one ARGB layer allocated
   whole, and a whole tile's is 51-101 KB of the 96 KB pool (LumiLang
   #1173) where the circle's is a few KB. Visible within the 100 ms TOUCH.md
   asks for, and no layout change.
5. **State motion, sparing.** Only where HA animates or where the state is an
   alarm: the fan spins while on, the alarm pulses while triggered, a lock
   pulses amber while locking, a cover's circle pulses while moving. Nothing
   else moves at rest (a wall panel in peripheral vision must be calm). A
   motion never carries a state alone (UI-66's still rule): a busy lock and a
   moving cover also say so in words beside their state (`busy_txt`,
   `moving_txt`), so a still class, a round face that hides the circle, or a
   glance shows it too. The integration publishes `<id>.busy` and
   `<id>.moving`.
6. **Hierarchy.** The name at `fg` in the heavier weight, the state below in
   `muted` one role smaller; the big reading (a setpoint, a temperature) in
   `numeral`. Keep the header thin (7 mm, `spec.py` HEADER_H): the page title
   on the left, the time on the right in `muted`. Nothing else in the header.
7. **Empty screen.** "No devices here yet" (`spec.py` `empty`) becomes a
   centred icon (`mdi:view-grid-plus`, `muted`) above two lines: "Nothing on
   this screen yet" and, smaller, "Add devices in Home Assistant: LumiLang."
8. **Alerts.** Keep `alert.json`'s centred sheet; give it the danger or warn
   tone in the icon circle only, never a full red card (legibility at night).
9. **Setup screens on glass** (firmware, not HA): the "Waiting for the
   server" screen (`plugin/plugins/lumilang-remote/wait.lumi.json`) gets the
   same layout as the empty screen: the icon `mdi:home-assistant`, the title
   "Connecting to Home Assistant…", then the panel id in `muted` (today's
   `sys_id`). The install-time screens ("Installing…", "Joining Wi-Fi…")
   use that layout too, so every setup state looks like one family.
10. **Night.** Keep contrast floors (UI-11) as the limit; the glass never uses
    pure white text on pure black at full brightness after sunset: brightness
    follows HA's existing brightness entity, and the theme stays HA's.
11. **Round faces show fewer keys, not smaller ones.** TOUCH.md's 6.5 mm floor
    holds on a 1.28" or 1.43" round panel too, and such a disc fits about two
    7 mm keys across its inscribed square. So on a round face a tile shows at
    most two keys, at 7 mm with at least 1 mm between them. Every other key is
    class `aux`, hidden there, and the tile's hold opens the entity's sheet
    (`more`), where every key is. Routing `more` is the consumer's job: the
    library emits `<id>.more` and sets it to 1; the integration opens Home
    Assistant's more-info sheet for the entity; LumiLang's gallery shows a
    demo sheet (see `lumilang/lib/ha/README.md`). A card is that sheet: its rows of keys wrap
    onto a second line instead. Decoration gives way first: the icon circle,
    a forecast glyph, a range bar. LumiLang's `lumilang/test_ha_lib.py`
    holds the rule for every component; `tools/lumilangdump/test_ha_dump.py`
    checks the layout on all five boards.

## Acceptance

- The editor contains no hex colours: every colour comes from an HA CSS
  variable. Switching HA to dark mode restyles the editor without a reload.
- The editor passes HA's own frontend lint rules for panels (no inline font
  families; `ha-*` components for inputs).
- On glass: every tappable tile shows press feedback within 100 ms of touch
  (the `while` pressed entry), measured in the host harness at tick 0 and 100.
- On glass: on/off text and icon swaps fade (no frame with both, no hard cut),
  checked frame by frame.
- On glass: at rest, with no alarm, fan or moving cover, two frames 1 s apart
  are pixel-identical (no idle motion).
- On glass: every `ha_widgets` gallery page on 320x240, 480x320 and 800x480,
  and on the 240x240 and 466x466 rounds, in its own state, flipped and
  pressed, settled and mid-motion: no node clipped, off the panel or starved,
  no missing glyph, and every tap target's grab box at least 6.5 mm on the rect
  boards (LumiLang's `tools/lumilangdump/test_ha_dump.py`).
