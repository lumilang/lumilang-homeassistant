# Layouts

A design, or one of its pages, picks how its tiles are laid out on the glass (`layout` in the spec, the *Layout*
select in the editor). This is what each layout is for, how a person moves through it on the panel, what each board
class makes of it, and what it falls back to. The rules are `spec.py`'s (`LAYOUTS`, `pick`, `compile_spec`); the
editor's model lays tiles out by the same rules, held equal by `frontend/test/drawn.json` and the paging fixtures.

Every layout compiles to a LumiLang document the panel already renders. Only the time, bedside's and the clock tile's,
needs firmware that feeds the panel's clock to documents (UI-89, HA-40); on older firmware it shows
dashes.

## Moving through a screen on the glass

- **Pages turn by a sideways drag anywhere** (UI-98): the screen follows the finger and turns past a
  quarter of its width, or when thrown; a slider, an arc or a knob under the finger, or a strip that scrolls sideways,
  keeps the drag, and a mostly vertical drag is the page's. Firmware without UI-98 turns by the edge swipe only.
- **Pages also turn by the panel's edge swipe.** A document's `on.swipe` is a system swipe in from an edge (LumiLang
  LumiLang SPEC §7, `panel/main/gesture.c`): the finger starts in the 4 mm strip at the right edge and travels inward to
  turn to the next page, from the left edge for the previous one. It wraps from the last page to the first. A stroke
  that starts inside the screen stays the page's own: a tap, or a scroll.
- **The dots** in the band under the grid show which page is on the glass; past 8 pages they become a count, "3 / 9".
  They are not tapped: a 6.5 mm dot would need a band that takes a grid row (HA-50). The header is one line (the
  panel's time, the page's title, or nothing), with no arrows.
- **A scroller** (scroll, list, sections) scrolls with a vertical drag anywhere inside it; a carousel with a sideways
  drag that starts inside the glass; an edge swipe still turns its pages.
- **A tap** on a tile runs its action; a hold opens its sheet.
- **A panel without touch** shows each page in turn, 10 s each, with no dots or swipes.

The editor's glass behaves the same: the virtual panel draws the document, and the editor is its system layer (it has
none of its own), so a sideways drag or an edge swipe on the glass turns the page in Edit layout and in Try it; the
editor has no page tabs (HA-60). In Try it the swipe is sent to the session as the panel would send it; the editor never sends the page back.

## Board classes

| Class | Board | Glass | Grid (columns × rows) | Touch |
|---|---|---|---|---|
| 3.5" | `dlc35010r` | 73.9 × 49.3 mm | 2 × 2 | yes |
| 7" | `esp32_8048s070c` | 152.8 × 91.7 mm | 4 × 5 | yes |
| narrow | `esp32_2432s024` (2.4") | 48.7 × 36.5 mm | 1 × 1 | yes |
| round | `gc9a01`, `amoled_143` | 32.4 mm, 36.3 mm round | one tile a screen | yes |
| no touch | `nm-epd-420` (e-paper) | 85.4 × 64.0 mm | 2 × 3 | no |

A glass whose usable width is under a column (`FOCUS_W`) is narrow in `spec.py`'s sense and shows one tile a screen
like a round one; no catalogue board is that narrow, so the 2.4" (one column) stands for the narrow class here.

Two limits of the panel cut every layout: a page holds what the panel's **widget budget** and **widget pool** take
(about 26 light tiles on the 3.5" and the 7", 14 on the 2.4"), and a grid has **at most 16 rows** (LumiLang SPEC §3:
a grid of more is laid out as one row). Past either, the page goes on to the next screen, and the editor says so.

## The layouts

### flow (a new design's, HA-311)

- **For** everyone: one design for every screen size. It holds for all pages of a design, so a page has no layout of its own.
- **Shows** lines of tiles on as few pages as hold them, side by side before one above the other. Where that saves a
  page, a slider or keys stand beside the name instead of below it, and a later tile fills a place left free. A line
  grows with the screen up to one and a half times its height; on a wide screen what is in a tile is larger too. The document says for each
  size class how many columns (one on a small or narrow upright screen, two, up to four on one wider than 100 mm), how high the
  lines and which page; the panel takes its class's.
- **Moving:** edge swipes turn pages, taps run tiles.
- **Saved** as the LumiLang document itself (`document.py`): a tile is made once, when it is added, its settings change or
  its device does; what was changed by hand in one that must be made again is named before saving. The editor asks the integration for the picture.
- **Converts** a saved design when it is chosen for it; the design as it was stays in its history for good.
- **Falls back** to what grid shows without touch and on a round or narrow glass.

### grid

- **For** saved designs; a design that names no layout is a grid.
- **Shows** pages of tiles in the glass's fixed grid, each tile in its cell (placed, or the first free one), under a
  one-line header and over the dots, neither of which takes a row. A page that holds more goes on to "Kitchen 2".
- **Pick it when** each page is a room or a theme and fits a screen or two.
- **Moving:** edge swipes turn pages; taps run tiles.
- **3.5":** 4 small tiles a page (2 × 2). **7":** 20. **narrow:** one a page. **round:** one tile a screen (focus).
  **no touch:** pages rotate.
- **Filled** (a page's `fill`, set by the setup): the page's rows are those its tiles take, sharing the glass's height,
  and each tile grows right, then down, over free cells. The only tile of a design is drawn in the glass's middle.
  A tile is never built bigger than its size says, so it keeps its content and the page takes the next tile as before.

### scroll

- **For** a wall panel with one long list of things in one room.
- **Shows** one grid that scrolls vertically: every tile the budget holds on one screen, no pages or dots.
- **Pick it when** a person would rather scroll than turn pages.
- **Moving:** a vertical drag scrolls; taps run tiles. A page the budget cuts goes on to the next screen, turned as a
  grid's.
- **3.5":** 2 columns, about 26 light tiles. **7":** 4 columns, the same budget. **narrow:** one column, 14.
- **Falls back** to grid without touch (nothing to drag), to focus on a round or narrow glass; the editor says so.

### carousel

- **For** a few big controls a person flicks between: scenes, a media player, the cameras.
- **Shows** one horizontal strip that snaps to each tile, every tile as wide as its cells.
- **Pick it when** the tiles are few and each deserves the glass's height.
- **Moving:** a sideways drag moves the strip; the strip owns sideways drags, so a design of carousels only claims no
  edge swipe and turns pages by the header's arrows. A carousel page beside grid pages is turned to by the swipe.
- **3.5", 7":** cards a column or two wide. **narrow:** one card at a time.
- **Falls back** to grid without touch, to focus on a round or narrow glass.

### focus (withdrawn as a choice, 2026-10-08)

It was dropped because "one tile per page" read as an offer of one huge tile. It is offered
nowhere any more (setup, editor, page select; HA-58). A design that chose it keeps it and compiles as
before; the editor shows it as "no longer offered" until another is picked. A round or narrow glass still shows
the grid one tile a screen by itself.


- **For** small and round panels, and any tile that should take a whole page (HA-46).
- **Shows** one tile a screen, as wide and tall as the glass: a light, switch, scene, script or button is one key you
  can press anywhere, whatever size it was given; a thermostat shows the room's temperature in the largest font with
  a key per mode, its setpoint in the sheet a tap on the temperature opens; any other tile is its card, stacked.
- **Pick it when** every tile matters on its own.
- **Moving:** edge swipes turn tiles; there are no dots (the screens are the tiles).
- **All boards:** one tile a screen; a round or narrow glass is focus whatever is chosen but bedside. On a round face
  a thermostat keeps its plain tile, as the modes do not fit.
- **Why a layout, not a tile size:** focus already compiles one tile a screen; a `page` size would need a page cut
  by layout inside the grid, another resize step and its own fitting rules, for what a focus page of one tile does.

### bedside (new)

- **For** a panel by the bed: the time, large, and the two or three things reached for at night.
- **Shows** the panel's own time (hours and minutes, 24-hour) in seven-segment digits as large as the glass holds
  above the keys, the hours over the minutes where that is larger (portrait); under it the page's first three
  tiles as round keys, each its icon circle in its state's colour with its name (an alarm, a sensor, a climate or
  the weather: its state) under it. A key does what its tile's tap does: a lamp toggles, a lock asks again first,
  an alarm opens its arm sheet. Further tiles go on to another bedside screen, three at a time, each with the time.
- **The time is the panel's:** the digits are one `shapes` group (UI-59) reading `g.time.hour` and `g.time.minute`;
  Home Assistant sends no time and renders no template for it, and until the panel's clock is synced it shows
  dashes. Theme colours only, no header, no dots: the night theme leaves the glass black but for the time and keys.
- **Moving:** edge swipes turn bedside screens; nothing scrolls.
- **3.5", 7":** the time across the glass, three keys. **narrow:** three keys, a smaller time. **round:** two 7 mm
  keys (look.md 11), no names under them. **portrait:** the hours over the minutes. **no touch:** read only.

### hero

- **For** a room with one main device: the living room's TV, the hallway's alarm.
- **Shows** the page's first tile 2 × 2 across every column, the rest a grid under it, paged.
- **Pick it when** one device is used far more than the others.
- **Moving:** as grid.
- **3.5":** the hero spans both columns, and a two-row hero (a dimmable light, the heating) is the whole first
  screen; the rest go on. **7":** the hero spans all 4 columns, 3 rows of tiles under it. **narrow:** one tile a
  screen, the hero first.
- **Falls back** to focus on a round or narrow glass (the editor says so).

### list

- **For** reading at a glance: sensors, people, a to-do of switches.
- **Shows** one scrolling column, every tile as wide as the glass.
- **Pick it when** the names are long or the tiles are mostly read, not pressed.
- **Moving:** a vertical drag scrolls; past 16 tiles (the panel's 16 rows) the page goes on to the next screen.
- **3.5", 7":** one glass-wide column. **narrow:** the same as scroll.
- **Falls back** to grid without touch, to focus on a round or narrow glass.

### split (new)

- **For** a landscape panel with one device that wants to be big *and* a few things beside it: a media player with
  the room's lights, the heating with its sensors.
- **Shows** the page's first tile as tall as the page on the left half (2 × 2 where that half is two columns or more,
  a tall 1 × 1 on one column), and the rest in a grid of the columns beside it. A page that holds more goes on to
  plain grid screens.
- **Pick it when** a hero would leave too little room under it: on the 3.5" a hero takes a whole row of two, a split
  takes one column and keeps two tiles beside it.
- **Moving:** as grid.
- **3.5":** the first tile a tall tile in one column, 2 tiles beside it. **7":** the first tile 2 × 2 across 2 columns
  and 5 rows, 10 tiles beside it. **narrow:** one column leaves nothing beside: a grid, and the editor says it needs a
  wider glass.
- **Falls back** to grid on one column, to focus on a round glass.

### sections (new)

- **For** a whole-flat screen on a big panel: many devices, found by kind rather than by page.
- **Shows** one scrolling grid in groups, each under a heading line: Lights, Switches, Climate, Blinds and covers,
  Locks and alarms, Media, Scenes and scripts, Sensors, Other (by the tile's entity domain), groups in the order
  their first tile has, and the design's order inside each.
- **Pick it when** a page has more than a screenful of mixed devices and a person scans for "the lights".
- **Moving:** a vertical drag scrolls; the budget and the 16 rows (a heading is a row) cut it into screens, a group
  that goes on repeats its heading.
- **3.5":** 2 columns under each heading. **7":** 4. **narrow:** one column, headings between.
- **Falls back** to grid without touch, to focus on a round or narrow glass.

## Why these two, and not the others

The gaps were judged against what the firmware renders and against the board classes above:

- **split** fills the gap hero leaves on the default board: on a 2 × 2 glass a hero is a whole row, so a page holds
  the hero and two tiles at most, under it. A split keeps the big tile and two controls side by side, and on the 7"
  it gives a media player or a camera the whole height. It is one LumiLang row: the first tile's node at a fixed width
  and `height: fill`, a `columns` grid beside it.
- **sections** fills the gap between pages and scrolling: today a person groups by making pages, and a big panel
  then pages through half-empty screens. Headings are label rows spanning the grid's columns, so a scroller with
  headings needs nothing new on the panel.

Rejected:

- **A status strip above the controls** (sensors in a strip over a grid). The panel's tiles have no compact form a
  strip could hold, so the strip would be a row of full tiles: on the 3.5" that is half the glass, for values the
  sensor tiles already show. A real strip needs a new tile component, which is a library change, not a layout.
- **A room per page carousel.** Pages of rooms, swiped, is what grid already does with a page per room and its title in
  the header; as a carousel each room would lose its grid. It is a way to make a design (a starter), not a layout.
- **A compact grid of 1 × 1 tiles.** The sizes are the tile's own (1 × 1 is one choice in the inspector); forcing them
  per page would hide a choice the person made.

## The edge cases

`frontend/perf/edges.mjs` moves through every layout on every board class in headless Chromium on the pinned renderer,
by touch on the glass only (edge swipes, the header's arrows where nothing claims a swipe, taps, a finger's drag), and
writes the matrix to `perf/out/edges.md`: the first tile, a new row, an overflowing tile, adding a page, an empty page,
removing a page's last tile (the page stays, empty), resizing across a row or page, dragging a tile to another page,
switching layout and back (every tile and its order kept), a page past the budget and pool, the fallbacks, many pages
(dots or the count) and Try it (the swipe goes to the session, the editor follows, no session starts again).
