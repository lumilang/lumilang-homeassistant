# The screen editor

How a person puts their own devices, scripts and scenes on a panel: drag and
drop, click to assign, with a live panel beside them. It works before any
panel exists and without AI. The journey around it is in `journey.md`, and the
look is in `look.md`. The clickable prototype is at https://claude.ai/artifact/Fz5EU1gDzkwfj4xvyrmAXb.

## What a design is

A **design** is stored in HA (`.storage/lumilang.designs`), independent
of panels:

```yaml
id: 01J8…                       # stable
name: Kitchen
board: dlc35010r                # the board it is laid out for (display.py BOARDS)
theme: ha                       # as spec.py
pages:
  - title: Kitchen
    tiles:
      - {entity: light.kitchen_ceiling, size: 1x1}
      - {entity: climate.kitchen, size: 2x1}
      - {entity: script.good_morning, size: 1x1, name: Morning}
      - {entity: cover.kitchen_blind, size: 2x1, hold: {page: 2}}
```

That is `spec.py`'s existing `SPEC_SCHEMA` (`pages` of `tiles` with `entity`,
`size`, `name`, `icon`, `tap`) plus two keys: `board` on the design and `hold`
on a tile. So the compiler, the services and the YAML files keep working
unchanged. A YAML screen file opened in the editor saves back to its file.

A design keeps the `ha` tile library it was saved with (`library: {version,
sha256}` in its spec, HA-10). The copy is kept under `.storage`,
and Pages keeps every version. After an update the design compiles with that
copy, and the editor offers to move it to the new one: one undoable edit, saved
like any other.

**Placement is order, not coordinates.** Tiles flow into the board's grid in
order (row by row, left to right), and a tile that doesn't fit the rest of a
row starts the next row. This is what `spec.py` already does, and what makes
one design work on every board: the same order reflows onto a 2.4" or a 7"
glass. Moving a tile means changing its place in the order; the canvas shows
that as a move. There is no free positioning (FMT-1: the device lays out).

## The grid, per board

From `spec.py`: rows at least 12 mm share the room between the header's band
and the dots' band (the dots': one caption line and 0.75 mm above and below it; the
header's: one line of the largest of title or body that keeps the rows; each inside
the glass's edge inset where that is deeper, so neither takes a row), gap 2 mm,
a column at least 32 mm wide, at most 6 columns. Sizes are `1x1`, `2x1` (two
columns, one row) and `2x2`. A tile sits in a cell (`at`, column and row), by a
"+" cell, a drag onto a free cell, Move here in a free cell's picker, or arrows
once picked up (onto a free cell, or trading with a tile its size); one without a cell, or whose cell is taken, takes the first free
one. The header is the design's: the panel's time (default), the page title, or none.

| Board | Glass | Grid per page | Notes |
|---|---|---|---|
| ESP32-2432S024 (2.4") | 48.7 × 36.5 mm | 1 × 2 | one column; a 2×1 or 2×2 tile is shown narrower and its extra controls move to its sheet |
| Elecrow CrowPanel 3.5" (`dlc35010r`) | 73.9 × 49.3 mm | 2 columns × 3 rows | the default board for a new design |
| ESP32-8048S070 (7") | 152.8 × 91.7 mm | 4 columns × 6 rows | |
| GC9A01 round 1.28" | 32 mm round | focus: 1 tile per page | narrower than `FOCUS_W` |

A page holding more tiles than its grid continues on an automatic next page
("continues on page 2" under the canvas). This is `spec.py`'s split, shown
while editing.

## The layout a design chooses

A design's `layout` (a page may override it, in the inspector) is one of:

| Layout | Shows | Needs |
|---|---|---|
| grid (default, stored as nothing) | pages of tiles, swiped, with page dots | |
| scroll | one grid that scrolls vertically: no pages, no dots | touch, a glass a tile fits |
| carousel | one horizontal strip that snaps to a tile, its position shown | touch, a glass a tile fits |
| focus | one tile a screen | |
| hero | the page's first tile 2×2 across every column, a grid under it | a glass a tile fits |
| list | one scrolling column of glass-wide tiles | touch, a glass a tile fits |
| split | the page's first tile as tall as the page on half the columns, a grid beside it | two columns |
| sections | one scrolling grid in groups by kind, each under a heading | touch, a glass a tile fits |

What each is for, how it is moved through on the glass and what each board makes of it: `layouts.md`.

A design that chooses nothing compiles exactly as before. Round and narrow glasses always show focus, and say so for
any layout but grid. A
scrolling layout builds every tile, and only the board's widget budget (`nodes`) cuts a page: past it the page
continues on the next screen. Light tiles that fit one screen: the 7" and the 3.5" 31 (grid 20 and 4), the 2.4"
14 (grid 1); a media tile costs 16 widgets to a light's 6, so 11, 11 and 5.

The selector is in the toolbar (the design) and in the inspector (the design and this page), plain HTML; the
glass, Edit layout's preview and Compare boards all draw the choice through the panel's renderer on every
board. Where a board can't have the choice, the option says "not on this board" (on a board without touch, "no touch here: shown as pages": nothing there swipes) and a warning finding
(`layout_fallback`: no touch, round, narrow) says what it shows instead; a cut page says `layout_budget`.
Compare boards marks such a board "Shown as grid" and one that scrolls "Scrolls on one page".

The glass is moved through as the panel's is, by touch. An edge swipe (in from the right edge for the next page, the
left for the previous) turns the page in Edit layout and in Try it; the page
tabs follow the page the glass shows, and in Try it the swipe goes to the session as a panel's would, which goes on
from there (the editor sends no page back). The virtual panel has no system layer of its own, so the editor is it
(`gesture.ts`, LumiLang's `gesture.c`). In Edit layout a finger's drag on a scroller scrolls it on the renderer
(a long-press still picks a tile up), and a wheel over a scroller drags it on the renderer, and the place a dropped tile lands is marked
in the scroller's own cells: between tiles and one "+" after the last. What is scrolled out is no drop target.
The resize grip is on tiles wholly in view; a tile partly scrolled out has none ("Scroll it into view to resize")
and on an explicit focus page of a wide board only 1x1 is offered. Not done yet: scrolling while a drag nears the edge, and
reaching a scrolled-out tile with the keyboard before it is scrolled into view.

## Layout of the editor

Three panes on a wide screen, with a toolbar across the top and a save bar
at the bottom.

```
┌ Toolbar: ← Displays · Kitchen ✎ · [Elecrow 3.5" ▾] [Compare boards] [Light|Dark glass] · ↶ ↷ ────┐
├──────────────┬───────────────────────────────────────────────┬────────────────────┤
│ Palette      │ Canvas                                        │ Inspector          │
│ 🔍 Search    │  Pages: [Kitchen] [Page 2] [+]                │ (selected tile)    │
│ Kitchen ▾    │  ┌───────── the panel, true shape ─────────┐  │ Device             │
│  💡 Ceiling  │  │ Kitchen                         14:32   │  │ Tile size 1×1 2×1  │
│  💡 Counter  │  │ ┌────────┐ ┌──────────────────────────┐ │  │ Name, icon         │
│  🌡 Climate  │  │ │ tile   │ │ tile                     │ │  │ Shows (features)   │
│ Living room ▸│  │ └────────┘ └──────────────────────────┘ │  │ Tap / hold         │
│ Scripts ▸    │  └─────────────────────────────────────────┘  │ Looks (while)      │
│ Scenes ▸     │  [Edit layout | Try it]   checks: ✓ 0 issues  │ [Remove tile]      │
├──────────────┴───────────────────────────────────────────────┴────────────────────┤
│ Save bar: "Unsaved changes" · [Discard] [Save · updates Kitchen panel]                                 │
└───────────────────────────────────────────────────────────────────────────────────┘
```

### Palette (left, 280 px)

- A search field first: "Search devices, scripts, scenes". It matches the
  friendly name, entity id and area.
- Then groups: every **area** with its entities (the one the design is about
  expanded first), then **Scripts**, **Scenes**, **Everything else** (no area).
- Filter chips under the search: *Controllable* (on by default: domains in
  `TOGGLE_DOMAINS`, `BUTTON_DOMAINS`, `OWN_KIND`), *Sensors*, *All*.
- Each row: the entity's HA icon in its state colour, its name, and a short
  secondary line with what the tile will offer ("Dimmable · colour",
  "Position · tilt", "Heat / cool · 7–35 °C", "Runs a script"). A row already
  on this design is marked "On page 1" and can still be added again.
- Hidden entities (HA's `hidden_by`) and disabled ones are left out, and
  entities not exposed to the chosen assistant are *not* filtered (that's for
  voice, not screens).

### Canvas (centre)

- The panel drawn at its true proportions, in its true shape (round boards
  are round), with a thin device bezel. It scales to the pane, but a
  **1:1 toggle** shows it at real millimetre size on a calibrated screen
  (96 dpi assumed; noted in the tooltip).
- **No page tabs** (HA-60, `displays.md`): pages are the glass's. The glass is dragged sideways as a
  phone's screen is (UI-98's rule: a control or a sideways scroller under the finger keeps its drag), swiped in from
  an edge, or turned with Page Up / Page Down; a line under it says "Screen 2 of 3 · Kitchen". After the last screen
  it turns to an empty new page (HA-3), never round. A page's title, its own layout and *Delete this page* open with
  a tap on its name in that line, and are in the inspector with nothing selected.
- **Two modes**, a segmented control under the canvas:
  - **Edit layout** (default): the glass is drawn by the panel's own renderer
    (as in Try it), sent each compiled screen with the entities' values as they
    are now, so looks, animations and tile heights are the panel's. Over it the
    editor draws only what editing needs, where the renderer says each tile is:
    outlines, a drag handle on hover, a size handle in the bottom-right corner,
    a faint "+" in empty grid cells, and the drop bar. Taps select.
  - **Try it**: the canvas is a live virtual panel. Taps and slides reach the
    real HA entities (the virtual transport, `virtual.py`), states update live,
    and animations and press feedback play as on glass. The first tap asks
    whether taps may control real devices; the strip under the glass shows the
    choice (*Look only* or *Control*) and changes it.
- **Checks** line under the canvas: "✓ No issues" or "2 issues" (clickable,
  opens the findings list; see below).

### Inspector (right, 320 px)

With nothing selected: the **design** settings: name, board, theme (HA,
light, dark, the panel's own, or one of the person's own themes, with *Themes…*), the room it belongs to (used for install and
adoption), and "Show on panels" (the panels that show it, with a picker).

With a tile selected, top to bottom:

1. **Device**: the entity with its icon and name, and [Change] (the same
   picker as the palette, filtered to the same domain first). Changing keeps
   size, name override and actions.
2. **Tile size**: a segmented control with small pictograms `1×1` `2×1`
   `2×2`, the entity's default marked "Recommended". Sizes the board can't
   show are disabled, with the reason in a tooltip ("Too wide for this
   board").
3. **Name and icon**: the name field shows HA's name as a placeholder, so
   clearing it goes back to HA's. The icon uses HA's `ha-icon-picker`.
4. **Shows**: the features the tile offers, as checkboxes, from the entity's
   `supported_features` and attributes (table below). Only features that fit
   the tile's size are offered; a feature needing 2×1 says "Needs a wider
   tile" and widens the tile when ticked.
5. **Wiring**: every binding of the tile as the integration checked it (what it
   takes, what it is bound to, whether it fits), and *Wire by hand (expert)*.
   Without it, [Change] and a drop onto the tile offer only entities that fit
   the tile (HA-5). With it, any entity is accepted, the tile is
   badged and the Save button lists it.
6. **When tapped / When held**: an action picker (`ha-selector` action
   selector, restricted): *Toggle* (default where the domain toggles), *More
   info* (opens the panel's sheet), *Run a script…*, *Activate a scene…*,
   *Call a service…*, *Go to page…*, *Nothing*. Hold defaults to *More
   info* (ha-look.md).
7. **Looks**: how the tile reacts, as `while` entries in plain words.
   Defaults per domain are shown and can be edited: "When on: amber circle
   (fades 180 ms)", "When pressed: shrinks slightly (instant)". Advanced
   entries (an expression, a loop) are behind "Add a look…". The spinning fan
   and the pulsing alarm are defaults, so nobody has to know `while` exists.
8. [Remove tile], in the danger colour, bottom.

### Themes

*Themes* (the palette button in the toolbar, or *Themes…* under the design's theme) opens over the editor:

- the person's own themes on the left, each with a strip of its colours: *New theme*, and per theme Rename,
  Duplicate, Delete (refused, with the designs and panels named, while one wears it). Themes registered in YAML are
  listed too, marked *From YAML*, read-only, with *Duplicate to change it*; a theme the editor derived again for a
  new lumilang-theme says *Updated for the new colour library*;
- the theme open: its name; a **brightness** (dark, light, night, or *Light and dark*: two variants, each with its
  own colour, style and colour changes, which panels wear by Home Assistant's mode, the sun); one **colour** (a
  colour picker and its hex), a **style** (lumilang-theme's directions); **Random** (a colour and style that always
  derive, in both variants of a pair) and *Random colour* (the colour only); *Colours of*: which panel's colour
  tokens to show (the one showing the design first, or the standard set);
- the design's page on the panel's own renderer in the colours the panel shows: at night its own dim colours, made
  from the theme's colour, with the theme's colour changes ignored;
- the colours the chosen panel defines, as swatches: picking one overrides it, a changed one says *Changed* and can be
  reset. A colour the panel would move says so beside it in words: what it misses against which colour, the contrast
  it has and needs, and what the panel shows instead (lumilang-theme's `checkOverrides`). A token of the panel's own,
  which lumilang-theme does not know, is a plain colour sent as picked, with a note saying no contrast check applies; a
  token the panel does not define is not shown and not sent. A theme no colour can be placed for (a seed like
  `#00ee66` in Signal light, or a white ground in Lumen light) says why, and can be neither saved nor used until
  changed, or Random pressed;
- *Save theme*, and *Use for this design* (saves the theme first; the design wears it as `custom:<id>`, an
  undoable edit saved with the design). A design wearing a pair gets the glass's light/dark toggle.

The setup's devices step (`journey.md` §2 S8-S9) shows the same fields, without the list and the glass, beside the tiles
they recolour; its theme is saved on Finish.

A custom theme's document is the panel look's; only the `dn/lumilang/theme` differs. A non-expert gets a readable
theme from one colour or one press of Random; changing single colours is there for whoever wants it.

## Interactions

### Adding

- **Drag** a palette row onto the canvas. While dragging:
  - a ghost of the tile at its recommended size follows the pointer;
  - the insertion point shows as a 3 px primary-colour bar between tiles
    (order is what's being chosen), and the tiles after it shift aside
    (200 ms, ease-out) to show where it will land;
  - dropping outside the canvas cancels, with no change.
- **Click** a palette row: it is appended to the current page and selected.
- **Click an empty cell** (the faint "+"): the palette's search opens in a
  popover at that cell, filtered to what fits that cell's width; picking one
  places it there.
- **Keyboard**: in the palette, Enter adds the focused row to the current page.

### Moving and resizing

- **The AI line** (HA-185): under the design, always, with Send; *Add with AI* beside *Add a device* (first on an empty
  design) takes the person to it. The answer is added as new pages, unsaved, with *Keep* and *Undo* in the line; with no
  AI set up the line says how to get one. The device list has a *Cameras* group for cameras with no room.
- **Ask AI** (HA-172): the button beside Undo/Redo opens the sheet of the person's own assistant; on a design with tiles
  it asks whether to add new pages (the default) or replace.
- **A drawing** (an AI card's, `tile: lumilang`, HA-171) is a tile: selected, moved, named and removed. Its inspector
  offers width and height, never below what it needs to be whole, and lists the devices it uses; its parts are not edited.
- **A saved AI screen as a page** (HA-174): the ⋮ menu adds a screen an AI drew and the person kept as the design's last
  page. A selected drawing the AI drew offers *Change with AI*: the wish goes with that drawing's history to the person's
  own assistant and the answer stands in the design as a draft, *Keep* or *Undo*. The tile says where it came from in
  `made` (a design with such a tile is design format 4, every other stays 3); the panel is told nothing of it. The history of
  a drawing stays as long as a design has a page made from it; where it is gone, *Change with AI* says so and offers to make
  a new one. What opens, unlocks or disarms is drawn where the wish asks for it and asks before it acts; the draft's note names those devices (HA-174).
- **Drag a tile** by its body in Edit layout (HA-61): it is drawn whole, at its size on the glass, under
  the pointer where it was picked up, and kept inside the page; it is aimed by its first cell, not the pointer. While
  it is held over a place that place is marked (the cell, the tile or the bar) and the other tiles stay put: the screen
  is laid out once, on the drop. The place holds while the pointer shakes a few pixels, and changes only once the
  pointer is a quarter of a cell past the boundary. A note by the tile says the page it lands on, and "Page full: this
  tile goes to page 2" when the page cannot take it. On a grid page the tile takes the cell (its own old cells count as
  free, so a 2×2 moves one column over onto itself) and the tiles there give their cells up and flow on, to the next
  screen if need be; on a flowing page it takes that place in the order. Nothing is saved until the drop, which lands
  where the note said; Escape or a drop off the glass changes nothing. Held at the glass's left or right edge for half a second, the page turns under it (again every 0.7 s while
  it stays), the edge lit; it is dropped on the page shown. A move is one undo step.
- **Resize** by dragging the corner handle: it snaps between `1x1` → `2x1` →
  `2x2` as the pointer crosses half a cell. The glass shows the
  design at that size as it goes, real tiles and all, and letting go keeps it (HA-22). A note
  on the tile's upper edge says the size and what it moves, or why the board refuses it. Sizes the board can't show don't snap.
- **Keyboard**, with a tile selected: arrow keys move it one place in the
  order (← →) or one row (↑ ↓); Shift+arrows resize; Delete removes (with
  undo); Enter opens the inspector's first field.

### Selecting and assigning

- Click a tile to select it: a 2 px primary-colour outline, and the inspector
  shows it. Esc clears the selection.
- Drop a palette row **onto** an existing tile (hold over it for 600 ms until
  it shows "Replace") to swap the entity and keep everything else.

### Pages

- A page starts when a tile is dropped or picked on the new page after the last; it is named "Page 2", retitled in
  the inspector.
- Entering Try it removes every page with nothing on it, said in a toast with Undo; "Go to page…" actions and page
  tiles follow the pages they point at.
- "Go to page…" actions list pages by title.

### Undo and save

- Every change is one undo step: ↶ ↷ in the toolbar, Ctrl/Cmd+Z, Shift+Ctrl/Cmd+Z.
  The history holds 100 steps and lasts for the editor session.
- **Save** is explicit. The save bar appears after the first change: "Unsaved
  changes · [Discard] [Save]". The save button names its effect when panels
  show the design: "Save · updates Kitchen panel" or "Save · updates 2 panels".
- Leaving with unsaved changes asks in-page (HA's dialog): "Leave without
  saving? Your changes to 'Kitchen' will be lost. [Keep editing] [Leave]".

### Touch and the HA companion app

- Below 870 px wide (HA's own narrow breakpoint), the panes become tabs at the
  bottom: **Devices** (palette), **Screen** (canvas), **Tile** (inspector).
  Selecting a tile jumps to Tile; adding from Devices jumps back to Screen.
- Drag works by long-press (400 ms, a haptic tick where the app supports it)
  and move. Tap-to-add and tap-empty-cell are the primary ways on a phone.
- Targets are at least 44 px; the resize handle is 24 px drawn with a 44 px
  hit area.

## Which tile a device gets

The default comes from `tiles.py` (`default_kind`, `default_size`); the
editor shows the same result it will compile. Features come from the entity.

| Domain | Tile | Default size | "Shows" options | Tap default |
|---|---|---|---|---|
| light | light | 1×1 | Brightness (if dimmable) · Colour temperature · Colour (if supported) | Toggle |
| switch, input_boolean, automation, siren | toggle | 1×1 | — | Toggle |
| fan | fan | 1×1, 2×1 with speed | Speed (if `percentage`) · Oscillate · Direction | Toggle |
| cover, valve | cover | by position/tilt attrs: 1×1, 2×1, 2×2 | Position · Tilt · Open/stop/close keys | Toggle (open/close) |
| lock | lock | 1×1 | — | Toggle through confirm |
| climate | climate | 2×1 | Setpoint ± · Mode row · Current temperature | More info |
| media_player | media | 2×1 | Transport keys · Volume · Now playing art (2×2) | More info |
| alarm_control_panel | alarm | 1×1 | Keypad (in its sheet) · State card (2×2, when ticked; `write: true` adds Home, Away and Disarm keys, only for an alarm that asks no code, and never sends one) | More info |
| scene, script, button, input_button | button | 1×1 | — | Run |
| select, input_select | select | 1×1 | Options row (≤ 12) | More info |
| number, input_number | number | 2×1 | Slider | More info |
| vacuum, timer | vacuum, timer | 2×1 | Start/pause/return · State card for a vacuum (2×2: state, battery, the same keys) | Toggle |
| lawn_mower | sensor | 1×1 | State card (2×2: state, battery, Start/pause/dock) | More info |
| weather | weather | 2×1 | Forecast (2×2) | More info |
| calendar | sensor | 2×2 | Agenda (2×2) | More info |
| sensor, binary_sensor, person | sensor | 1×1 | Trend (sensor with numbers, 2×1) · History (2×2) · Presence (person, 2×1) | More info |
| sun | sensor | 2×2 | Sun arc (2×2) | More info |
| todo | sensor | 1×1 | To-do list (2×2; a tap ticks the item) | More info |
| sensor, binary_sensor, person | sensor | 1×1 | Trend (sensor with numbers, 2×1) · History (2×2) | More info |
| camera | camera | 2×2 | Picture (1×1, 2×1, 2×2) | Full screen |
| none: HA's Energy dashboard | energy | 2×2, or 3×3 | Solar, grid, battery, home and the devices drawing the most, each with its power sensor in the Energy preferences | A circle's last 24 hours |
| none: HA's Energy dashboard | energy_today | 2×2 | Import, solar, home and export in kWh since midnight (4 texts, a binding `{"energy": "zone.home", "part": "grid"}` each, read every 5 minutes; a dash where the preferences name no meter) | — |

A script with fields, or a scene, can't be toggled: it gets a button.

A page's layout can give its tiles another form (layouts.md): on a focus page a light, switch, scene, script or
button is one key the size of the glass and a thermostat its room temperature over its modes; on a bedside page
every tile is a round key. The tile's size is kept for the other layouts.

## Looks, via `while`

The inspector's Looks section writes the tile's `while` entries (LumiLang
UI-66). The defaults compile from the tile's domain and are shown so a person
can see and change them:

| Tile | Default looks |
|---|---|
| any tappable | pressed: scale 96 % instantly, surface one step lighter over 120 ms |
| light / toggle | on: circle takes the domain's tone, fades over the state role (180 ms) |
| lock | unlocked: danger tone; locking/unlocking: warn tone pulsing (alternate, 600 ms) |
| alarm | triggered: danger tone pulsing (repeat -1, alternate, 600 ms) |
| fan | on: icon spins (repeat -1, alternate false, 1000 ms per turn; faster with speed) |
| media | playing: cool tone |
| cover | opening/closing: shade tone pulsing |

A person can switch any default off, change its colour or duration, or add
their own from "Add a look…": *When this device is…* (a state picker), *When
another entity is…*, *When pressed*, with *Colour*, *Brightness*, *Spin*,
*Pulse*. That is a readable front end to `while`'s `{state|$|expr}` plus
look plus timing.

## The panel's renderer: Edit layout and Try it

- Both modes run the real renderer (the virtual-panel bundle, WEB-18) in the
  page. It needs no board and no MQTT broker.
- Edit layout sends it `designs/compile`'s screen (`preview`) of the page shown:
  one renderer for the editor's life, one document per edit (about 0.2 s from
  an edit to the new glass: a 120 ms pause for more edits, the compile, a
  frame). A cold render of the same document reports each tile's box (its node
  `t<index>`), and the outlines and handles sit on those boxes; until the new
  glass is drawn they stay on the last one, so they always match what is shown.
  A compile that fails leaves the last good glass up, with the finding.
- Try it runs a `designs/try` session: once the person allowed it (`acts`), taps reach HA as a dashboard card's do.
- The glass is drawn at 2x on every screen, where the bundle has a
  `render-2x.wasm`, except an e-paper board's and Try it's, which are always 1x. Every figure
  (where the tiles are, a refused document) and every emit to a Try it session comes from a renderer at
  density 1 that gets the same screen (shown until the 2x one has drawn, unseen
  after), and perf records 1x figures only (HA-15).
- An e-paper board's glass (`kind: epaper`, or a 1-bit or grey colour class) is the panel's own pixels: always 1x (no 2x
  faces), sized to a whole number of device pixels per panel pixel (the largest that fits the room, by
  `devicePixelRatio`, and only counts layout can hold exactly), with `image-rendering: pixelated`. *Paper look*, on by
  default there and remembered in the browser, lays a warm tint, a fixed fine grain and an off-black ink over the
  canvas; it is CSS on top, the canvas never holds it, and off shows the exact pixels.
  Its tint and grain are flat, never a gradient. The Glass look on such a board has no backdrop and no gradient
  (its cards stay): the page is the theme's flat colour, as a gradient comes out there as black blobs.
- The renderer takes no `dn/lumilang/theme`, so the look's colours are compiled
  into the document. The glass follows the design's look; a light/dark glass
  switch on the toolbar previews an HA look both ways (hidden for the panel's
  own look, which has one).
  An e-paper board's document keeps its tokens and no theme is sent: the renderer
  (`--color epd`, WEB-17) themes it white paper and black ink, as the
  board does (UI-97), in light and dark Home Assistant alike.
- The glass is never blank. Until the first picture it says what it is waiting
  for: "Loading the panel renderer…" with the bytes of render.wasm so far
  (render.wasm is 1.1 MB, which HA serves gzipped as about 395 kB from a
  render.wasm.gz it keeps beside it, cached by the browser for 31 days; the
  bundle is fetched by HA once per firmware version, `frontend.py`), then
  "Starting the panel…" until the renderer draws.
- If there can be no picture, the glass says why in one line, with HA's or the
  browser's own words under it and a Retry key; the details go to the browser
  console. The reasons: the renderer didn't download; it took too long (no byte
  for 20 s, HA silent for 150 s, or nothing drawn 30 s after it started); it
  crashed (three failed frames in a row, or a wasm the browser can't run); the
  panel refused the document; HA couldn't provide the renderer (a BundleError,
  an integration without the design API); HA ended the Try it session. The
  editor has no drawing of the tiles of its own, so there are no hit targets
  until the renderer is back (the design list and the inspector keep working).
- The renderer is preloaded: when the Displays page opens, it asks HA for the
  bundle and fetches and compiles panel.js, render.wasm and then
  render-2x.wasm, so an editor opened a few seconds later draws at once. A
  preload that fails is only logged; the glass asks again and says why.
- The bundle's URL names its firmware version and its files never change, so
  HA serves them with `Cache-Control: public, max-age=2678400`, an ETag and
  `Vary: Accept-Encoding`, and a second visit takes render.wasm from the
  browser's cache with no bytes over the network; a new version is a new URL.
  A 404 is cached the same way.
- The 1x renderer is shown as soon as it has drawn, and render-2x.wasm is
  fetched after it (not beside it, which would share the connection and delay
  the first picture). The 2x renderer replaces the 1x one on the glass once it
  has drawn a whole frame, given the same document, state and marks; a finger
  on the glass touches both. If render-2x.wasm fails or the bundle has none
  (a 404: no virtual-panel bundle has one yet, WEB-20), the 1x
  glass stays up with a small "This glass is drawn at 1x." note.
  `frontend/perf/firstpicture.mjs` times the first picture on a throttled
  connection (cold, preloaded and cached) and checks each failure says so.

## Checks shown inline

The editor runs the same checks the compile does, after every change
(debounced 300 ms): `lumilangcheck` against the target board's manifest, and
`spec.py`'s widget budget. Findings show:

- On the tile, as a small badge in the top-right corner (of the glass, where one
  tile fills it): amber for a warning, red for an error. Hover or tap shows the finding in words.
- In the checks line under the canvas, as a count that opens the list. Each
  finding names the tile and says how to fix it: "Media · too big for this
  board. Make it 2×1, or pick a larger board."
- Findings are warnings and never block a render, a save or a deploy
  (HA-13): the Save button counts them and its tooltip lists
  them, with no confirmation. A warning is raised once, in a line under the
  canvas, when it first appears or changes; after that it is only counted. It is
  never raised as a dialog. Only a document the panel refuses stops a render,
  and the panel keeps its last screen and says why.
- A part of a tile that does nothing is a warning on that tile (LumiLang
  HA-12): a control whose verb nothing answers, or a display bound to a value
  nothing sends. The compile reports both, and every fixture design is checked
  on every board in CI.
- Every binding is checked again whenever HA's entity or device registry
  changes, or a bound entity comes, goes or changes what it offers
  (HA-11). A broken one is classed as gone, no longer fitting, its
  service gone, unavailable, or an expert override. The tile shows a badge with
  the reason in words, the designs list counts them per design, and a design on
  a panel raises one repair. The repair's fix replaces the entity, the likeliest
  fitting one first, or keeps the tile as what the device still offers.
- The advanced layout judgements (clipping, starved fills, grab areas; the
  internal `tools/lumilangdump`) are **not** shown here: they stay internal. The
  compile's own guarantees (TILE_MIN_W, the target rule in `spec.py`)
  already keep the editor's tiles legal.

## Comparing boards

[Compare boards] opens a full-width sheet over the editor: the design's
current page on every product board, at one millimetre scale, each with the
verdict chip (Fits / Pages split: *n* / One tile at a time), glass size,
touch, colour, price, [Use this board] and [Get this board]. Arrow keys move
between boards, and Enter uses the focused one.

## Empty, loading and error states

| State | What shows |
|---|---|
| Designs list empty | journey.md §1's empty state |
| New design | The setup (journey.md §2): board, layout and style, devices; [Start with an empty design] opens an empty page 1 with the hint in the canvas: "Drag devices here, or click a cell." and the palette's area for the design's room expanded |
| Board picker | Cards for each product board, largest first, with the 3.5" pre-selected ("Recommended to start"), size, touch, price. [Next] · [Start with an empty design] |
| Page empty | Canvas hint as above |
| HA has no areas | Palette shows "Everything" only, with the search |
| Entity gone | The tile shows its old name greyed with "Missing"; the inspector offers [Replace] |
| Saving | Save button shows a spinner and "Saving…", then "Saved" for 2 s |
| Save failed | Inline error in the save bar with the reason: "Couldn't save: Home Assistant is restarting. Try again." |

## Copy

All strings go through the integration's translations (`strings.json` /
`translations/*.json`), English and German.

| Key | English | German |
|---|---|---|
| sidebar | Displays | Displays |
| home.designs | Designs | Designs |
| home.panels | Panels | Panels |
| home.empty.title | Design a screen for your wall | Gestalte einen Bildschirm für deine Wand |
| home.empty.body | Pick the devices you want at hand and see them on a real panel, before you own one. | Wähle die Geräte, die du griffbereit haben willst, und sieh sie auf einem echten Panel – schon bevor du eins besitzt. |
| home.empty.design | Design a screen | Bildschirm gestalten |
| home.empty.have | I already have a panel | Ich habe schon ein Panel |
| design.card.on | On {panels} | Auf {panels} |
| design.card.none | Not on a panel yet | Noch auf keinem Panel |
| design.card.adapted | Adapted for {board}: {n} pages | Angepasst für {board}: {n} Seiten |
| board.title | Which panel is it for? | Für welches Panel ist er? |
| board.recommended | Recommended to start | Empfohlen für den Anfang |
| board.start | Start designing | Loslegen |
| editor.back | Displays | Displays |
| editor.compare | Compare boards | Boards vergleichen |
| layout.title | Layout | Anordnung |
| layout.grid · scroll · carousel · focus | Grid, in pages · Scrolling grid · Carousel · One tile at a time | Raster in Seiten · Scrollendes Raster · Karussell · Eine Kachel pro Bildschirm |
| layout.hero · list | A large first tile above a grid · A scrolling list | Eine große erste Kachel über einem Raster · Eine scrollende Liste |
| layout.split · sections | A tall first tile beside a grid · Sections with headings | Eine hohe erste Kachel neben einem Raster · Abschnitte mit Überschriften |
| layout.unsuited · unsuited_touch | {layout} (not on this board) · {layout} (no touch here: shown as pages) | {layout} (nicht auf diesem Board) · {layout} (kein Touch hier: als Seiten gezeigt) |
| layout.as_design · layout.page | As the screen: {layout} · Layout of this page | Wie der Bildschirm: {layout} · Anordnung dieser Seite |
| finding.layout_touch · round · narrow · budget | {layout} needs touch, which this board has none of: it shows {to}. · … a rectangular glass … · … a wider glass … · {layout} holds about {tiles} tiles here: the page is cut into {pages} screens. | see i18n.ts |
| compare.scrolls · compare.fallback | Scrolls on one page · Shown as {layout} | Scrollt auf einer Seite · Gezeigt als {layout} |
| editor.scrolled_edge | Scroll it into view to resize | Zum Ändern in die Ansicht scrollen |
| editor.mode.edit | Edit layout | Layout bearbeiten |
| editor.mode.try | Try it | Ausprobieren |
| editor.try.banner · editor.try.banner_on | Look only: taps switch nothing. · Taps control your real devices. | Nur ansehen: Tippen schaltet nichts. · Tippen steuert deine echten Geräte. |
| editor.hint.empty | Drag devices here, or click a cell. | Ziehe Geräte hierher oder klicke auf ein Feld. |
| editor.search | Search devices, scripts, scenes | Geräte, Skripte, Szenen suchen |
| editor.filter.controllable | Controllable | Steuerbar |
| editor.filter.sensors | Sensors | Sensoren |
| editor.filter.all | All | Alle |
| editor.continues | Continues on page {n} | Geht weiter auf Seite {n} |
| editor.checks.ok | No issues | Keine Probleme |
| editor.checks.n | {n} issues | {n} Probleme |
| inspector.device | Device | Gerät |
| inspector.change | Change | Ändern |
| inspector.size | Tile size | Kachelgröße |
| inspector.recommended | Recommended | Empfohlen |
| inspector.too_wide | Too wide for this board | Zu breit für dieses Board |
| inspector.name | Name | Name |
| inspector.icon | Icon | Symbol |
| inspector.shows | Shows | Zeigt |
| inspector.needs_wider | Needs a wider tile | Braucht eine breitere Kachel |
| inspector.tap | When tapped | Beim Tippen |
| inspector.hold | When held | Beim Halten |
| action.toggle | Toggle | Umschalten |
| action.more_info | More info | Details |
| action.script | Run a script… | Skript ausführen… |
| action.scene | Activate a scene… | Szene aktivieren… |
| action.service | Call a service… | Dienst aufrufen… |
| action.page | Go to page… | Zu Seite… |
| action.none | Nothing | Nichts |
| inspector.looks | Looks | Aussehen |
| inspector.add_look | Add a look… | Aussehen hinzufügen… |
| inspector.remove | Remove tile | Kachel entfernen |
| save.unsaved | Unsaved changes | Ungespeicherte Änderungen |
| save.discard | Discard | Verwerfen |
| save.save | Save | Speichern |
| save.updates_one | Save · updates {panel} | Speichern · aktualisiert {panel} |
| save.updates_n | Save · updates {n} panels | Speichern · aktualisiert {n} Panels |
| save.warnings | It saves and goes to the panel anyway. {n} warnings: … | Es wird trotzdem gespeichert und aufs Panel geschickt. {n} Warnungen: … |
| editor.new_warning | New warning: {text} | Neue Warnung: {text} |
| save.saving | Saving… | Speichert… |
| save.saved | Saved | Gespeichert |
| leave.title | Leave without saving? | Ohne Speichern verlassen? |
| leave.body | Your changes to '{name}' will be lost. | Deine Änderungen an „{name}“ gehen verloren. |
| leave.keep | Keep editing | Weiter bearbeiten |
| leave.leave | Leave | Verlassen |
| compare.fits | Fits | Passt |
| compare.split | Pages split: {n} | Seiten geteilt: {n} |
| compare.focus | One tile at a time | Eine Kachel pro Bildschirm |
| compare.use | Use this board | Dieses Board verwenden |
| compare.get | Get this board | Dieses Board besorgen |
| preview.loading | Loading the panel renderer… | Lade die Darstellung des Panels… |
| preview.starting | Starting the panel… | Starte das Panel… |
| preview.failed.* | The panel renderer didn't download. · … took too long. · … crashed. · The panel refused the document. · Home Assistant couldn't provide the panel renderer. · Home Assistant ended the live session. | see i18n.ts |
| preview.retry | Retry | Erneut versuchen |
| preview.no_tiles | The renderer drew the page but reported no tile boxes. | Die Darstellung hat die Seite gezeichnet, aber keine Kachelpositionen gemeldet. |

German uses "du", as HA's German translation does.

## Acceptance (per screen)

Displays home
- Loads with no network access beyond HA; the thumbnails are rendered from
  stored designs, not fetched.
- Opening a design, making no change and going back doesn't ask to save.

Board picker
- Lists exactly the product boards from `display.py` that have a board file,
  in descending glass size, with the 3.5" pre-selected.

Editor
- Every palette row can be added by drag, by click, and by the empty-cell
  picker, and all three give the same tile.
- After any move, resize or add, the canvas matches what `spec.py` compiles for
  the target board: the same order, sizes and page split (a test compiles the
  saved design and compares tile positions).
- Undo returns the design to byte-identical YAML for each of the last 100
  steps.
- The keyboard alone can add, select, move, resize, remove and save.
- At 375 px wide (a phone), all three panes are reachable and a tile can be
  added and resized by touch.
- In Try it, once taps may control devices, toggling a light tile changes `light.*`'s state in HA within
  500 ms, and a state change in HA shows on the preview within 500 ms.
- Nothing in the editor needs a conversation agent, an account or a panel.

Inspector
- Changing the device keeps size, name override and actions.
- Every string in the inspector exists in `en` and `de`.

Checks
- A design with a tile whose entity is gone shows a warning badge on that tile
  and in the list, and Save still updates its panels.
- A 2×1 tile on the 2.4" board shows a warning: "shown 1×1 on this board".

Compare boards
- The verdict and page count per board equal the compile's.
- Boards are drawn to one millimetre scale.
