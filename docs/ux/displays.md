# Displays: one list, one way to add, pages on the glass

The split between designs and panels was confusing and is made simpler. This note
states what changes, the requirements it adds to the register (`HA-55`..`HA-60`, `UI-98`; the register
entries are LumiLang's, their `need`/`accepts` are summarised here), the decisions taken with their defaults, and
how what a person already has moves over. It amends `journey.md` §1-2 and `editor.md` (Canvas, Pages, Moving); where
they disagree, this note holds.

## What a person sees

1. **Displays.** The home lists displays. A display is what the person designs and looks at: a name, a glass (a board
   of the catalogue, or a custom size and dpi), and its pages of widgets. It is virtual (drawn in the browser by the
   panel's own renderer) until a real panel shows it; the panels that show it are named on its card. On the first open
   there is one, *Virtual display*, ready to edit. It can be deleted, and more added, as designs could.
2. **Add a display: which one?** Every glass of the catalogue as a card, each drawing the same sample screen at its
   true relative size, and *Custom*: width and height in pixels, dpi, round or not. A name field, optional: [Weiter]
   with it empty takes a name that is free.
3. **Layout.** First a few designs from the store, promoted (the 3D house among them), then *Create your own with AI*,
   then the built-in layouts (grid, hero, list...), each drawn on the chosen glass with a line on what it is for. *One
   tile at a time* is no longer offered anywhere: it reads as an offer of one huge tile.
4. **Widgets.** The person adds widgets (devices, the clock, the energy flow); they go on in the order added, a page
   per room, as the compile flows them. Nothing is placed by hand here.
5. **The editor's glass** is where everything else happens. Pages are no tabs: the glass is swiped (dragged) as a phone
   screen is, and a tile dragged against the glass's edge goes to the next page; an empty page disappears once the
   display is previewed. Rearranging is drag and drop on the glass, the other tiles making room live.

Reading of steps 4 and 7: widgets are *added* in the setup without placing them; *placing* is
drag and drop on the editor's glass. The two never compete: the setup has no drag, the editor has no "add without
placing" except a tap on the palette, which appends.

## Requirements

| Id | Title | Slice |
|---|---|---|
| HA-55 | The home lists displays, one virtual display is there on the first open, and every design a person had is a display | 1 |
| HA-56 | A display's name is never refused for being taken: a default is free, a typed one shows what it will be saved as, and HA numbers it rather than fail | 1 |
| HA-57 | Adding a display asks which glass, drawn at true relative size, or a custom size and dpi, and goes on without a name | 2 |
| HA-58 | A new display's layout step offers promoted store designs, creating one with AI, and the built-in layouts, each drawn on the chosen glass | 2 |
| HA-59 | A new display's widgets are added in the setup in order, without placing them | 3 |
| HA-60 | Pages are the glass's, not Home Assistant's: no tabs, turned by dragging the glass, a tile dragged to the edge goes to the next page, an empty page goes on preview | 4 |
| UI-98 | A paged screen turns by a sideways drag anywhere that follows the finger, and a control that owns the drag keeps it | 4 |
| HA-61 | A tile dragged on the glass is drawn whole under the pointer and the other tiles make room live; it may land on cells it covers itself | 5 |

HA-48 (the two guided steps after the board) is superseded by HA-57..HA-59. HA-4 ("within and across pages") keeps
its accepts with the page tabs replaced by the glass's edge (HA-60); HA-3's trailing page stays, as the page the glass
turns to after the last.

### HA-55 accepts

- on a Home Assistant whose designs store has never been seeded, opening Displays shows exactly one display, *Virtual
  display* (in HA's language), on the recommended board, with a clock on its first page; it is stored, so a reload
  shows the same one;
- deleting it leaves none, and none is made again (the store remembers it seeded); a store that already has designs is
  never seeded;
- every design stored before this release is listed as a display, unchanged (byte-equal `spec`), with the panels that
  show it on its card; a panel that shows no display is listed under *Panels without a display*;
- the home has no Designs/Panels split: one list of displays, and *Panels* (adoption, broker, diagnostics) one link
  away.

### HA-56 accepts

- `designs/create`, `designs/import` and `designs/duplicate` never answer `design_name_taken` or
  `screen_file_taken`: a taken name (by a design, a screen file or a built-in screen's name) is stored as "Name 2",
  "Name 3"... and the answer carries the stored name;
- `designs/update` with a taken name stores the numbered one the same way and says so in the answer (`renamed`);
- every default name the frontend offers is free before it is sent; a typed name that is taken shows, as it is typed,
  "Will be saved as Name 2"; the editor's rename field does the same;
- a test creates two displays with one name from the setup and finds both, the second numbered, with no error shown.

### HA-57 accepts

- the glass step lists every catalogue board, each card drawing one sample screen at the boards' common millimetre
  scale, the recommended one chosen; and *Custom*, with width and height (64-4096 px), dpi (50-600) and round or
  rectangular, drawn as it is typed; a custom display is stored with its glass (`board: {w, h, dpi, shape}`) and
  compiles, previews and edits as a catalogue board does;
- the name is optional: [Weiter] with it empty uses a free default (the room's name, else *Display*);
- the step has no "empty design" exit of its own; the layout step's *Empty* is that.

### HA-58 accepts

- the layout step shows, in this order: promoted store designs (at most three, the 3D house first), *Create your own
  with AI*, then every built-in layout but *one tile at a time* with its line, each drawn on the chosen glass by the
  panel's renderer; *one tile at a time* is offered nowhere (setup, the editor's layout and page selects), and a new
  display starts on the grid, which a round or narrow glass shows one tile a screen by itself;
- a promoted design is a pinned, offline copy shipped with the integration until the store's read API is served
  (HA-30): picking it makes the display from it, nothing fetched;
- *Create your own with AI* makes the display and opens the editor with its AI sheet; AI runs only when asked, through
  the person's own conversation agent (HA-18); without one the sheet says how to add one, and the display stays.

### HA-59 accepts

- the widgets step lists devices by room and kind as rendered tiles (HA-48's catalogue) and the no-device widgets
  first; Add appends, Remove takes off; there is no drag and no cell to pick;
- the preview beside it draws the pages the compile makes of them, swiped on its glass, not tabbed;
- Finish saves and opens the editor; Back keeps what was added.

### HA-60 accepts

- the editor has no page tabs, no page menu and no continuation tabs; the glass's own dots say where it is;
- a sideways drag on the glass (UI-98's rule, in Edit layout and in Try it) turns to the next or previous screen,
  following the finger, and snaps on release; PageUp/PageDown on the glass do the same;
- after the last screen the glass turns to an empty new page (HA-3), where a tile can be dropped or a "+" picked; a
  tile held against the left or right edge of the glass for 500 ms during a drag turns the page under it;
- a page's title, its own layout and *Delete page* are in the inspector with nothing selected (*This page*);
- switching to Try it removes every page with no tiles, as one undo step, said in a toast with Undo; `hold: {page}` and
  page tiles pointing past a removed page are renumbered, and one pointing at it points to the page before;
- no page that has tiles is ever removed by it.

### UI-98 accepts (firmware, LumiLang's `panel/main/gesture.c` and the HA editor's port `frontend/src/editor/gesture.ts`)

- on a screen whose document turns pages (`on.swipe` left and right), a stroke that starts inside the glass (not in an
  edge strip) and travels mostly sideways at least 4 mm within 300 ms is claimed as a page drag; the screen follows the
  finger; on release it turns if the travel is a quarter of the glass's width or more, or at least 6 mm thrown at
  30 mm/s or more, and springs back otherwise;
- arbitration: a stroke that starts on a node marked `"gesture": "exclude"` (a slider, an arc, a knob) or inside a node
  that scrolls sideways (a carousel, a horizontal scroll) is never claimed; a stroke mostly vertical is the document's
  (a vertical scroller scrolls); an edge strip keeps its system gesture (back) and the document's edge swipe;
- `test_gesture.c` holds each rule, and the editor's port holds the same vectors.

### HA-61 accepts

- while a tile is dragged on the glass, the other tiles stay where they are and the place under the tile is marked
  (a lit cell, tile or bar); the screen is laid out once, on the drop, and a cancel (Escape, a drop off the glass)
  changes nothing;
- the place is held while the pointer jitters: it changes only once the pointer is a quarter of a cell (8 px at least)
  past where it last was inside the old place (`model/steady.ts`, a test shakes a pointer on a boundary);
- a note by the tile says which page it lands on, and on a full page that it goes to the next ("Page full: this tile
  goes to page 2", or that another tile moves on); it is worked out when the place changes, never per pointer move;
- the dragged tile is drawn whole, at its size on the glass, under the pointer, above everything, and kept inside the
  viewport;
- a tile may be dropped on cells it covers itself: a 2x2 tile moved one column over lands there (a test drags one and
  finds it at the new cell);
- placement after the drop is the place that was marked and the page the note named;
- on a few-ink glass (e-paper: black, white, red) places, bars and the lifted tile are outlines, never a see-through
  fill, which such a glass draws solid black (drag and drop showed black spots as drop zones);
  checked at 400x300 and on a colour glass, light and dark;
- a cell names a place on a page's first screen only (HA-50's `at`); on a continuation screen a drop sets the order.

## Decisions taken (defaults)

1. **A virtual display is a design, not a config entry.** No `TRANSPORT_VIRTUAL` entry, device or entity is made for
   it. A browser that should *be* a panel (`?panel=`) stays a panel added under *Panels*. Reason: an entry per display
   would add a device and six entity platforms per design and make deleting a display a config-entry removal.
2. **Seed**: *Virtual display* / *Virtuelles Display*, recommended board, one page with a clock. Seeded once per store
   (`seeded: true`), never on a store that has designs.
3. **Numbering**: " 2", " 3"... after the name, cut to 60 characters, the same rule as themes and duplicates.
4. **Custom glass**: touch on, colour RGB565, widget budget the default; shape rect or round. No custom `nodes`.
5. **Promoted designs**: the store has no public items yet (`store_search` answers none on 2026-10-08) and its read API
   is not served (HA-30), so the three promoted designs are pinned copies shipped with the integration, marked *From the
   store*. Binding a store design's placeholders to entities (HA-30) is not part of this.
6. **AI entry**: makes the display and opens the editor's AI sheet (HA-17/18 proposals); no AI call before the person
   asks in it.
7. **Pages**: emptied pages go only on entering Try it (when the preview opens), never on save or load.
8. **Swipe arbitration**: as UI-98. In Edit layout, a press on a tile with a mouse is a tile drag; by touch a quick
   sideways swipe on a tile turns the page and a 400 ms hold picks the tile up (editor.md "Touch").
9. **Displacement preview** is the browser's compile of the moved design, drawn by the editor's renderer; the
   integration's compile still decides after the drop.

## Migration: nothing a person has is dropped

| What exists | What it becomes | How it is held |
|---|---|---|
| A design | A display, same id, name, board, spec, rev | No stored field changes; `test_designs` loads a 1.2 store and compares bytes |
| A design on panels | A display whose card names those panels | `panels` as today (`screen["design"]`) |
| A panel showing no design | Listed under *Panels without a display*, its room screen unchanged | Fleet list |
| A design with several pages | The same pages, reached by swiping the glass; titles in *This page* | Data unchanged |
| An empty page | Kept until the person previews that display; then removed with a toast and Undo | `ops.dropEmptyPages`, renumbering `hold`/page tiles |
| A design with a custom glass (`board` a dict, possible through the API) | Shown and edited as *Custom* | Frontend reads `Board` from the dict |
| An editor stash (unsaved changes in the browser) | Offered again as before | Same key |
| A design or page with `layout: focus` (one tile at a time, withdrawn as a choice) | Kept, compiling as before; its select shows "One tile at a time (no longer offered)" until another layout is picked | Spec unchanged; app test "keeps one tile at a time on a display that chose it" |
| A store with no designs and never seeded | One *Virtual display* | `seeded` in the store (minor version 3); an older release reads and ignores it |

## Slices (each a draft PR in lumilang-ha with tests and screenshots)

1. Data model, unique naming, the first-launch display, migration (HA-55, HA-56).
2. Add-display flow: glass picker with previews and custom size, optional name, layout step with promoted designs and
   the AI entry (HA-57, HA-58).
3. Widgets step (HA-59).
4. Pages out of HA's navigation: glass drag paging, edge turn during a drag, empty pages on preview (HA-60, UI-98); the
   firmware half of UI-98 is a separate draft PR in LumiLang.
5. Drag and drop with a held, marked place (no live reflow), a whole dragged tile, a tile over its own cells (HA-61).
