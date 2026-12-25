# The journey: from "I installed the integration" to "my panel shows my screen"

What a person does and sees at every step, from the first open of the
integration to a panel on the wall showing a screen they designed. The editor
itself is in `editor.md`, how everything looks is in `look.md`, and the
clickable prototype of every screen named here is at
https://claude.ai/artifact/Fz5EU1gDzkwfj4xvyrmAXb. `displays.md` restructures §1-2 (one list of displays, the
add-display flow, pages on the glass) and holds where the two disagree.

Two rules hold throughout:

- **No typing on a device.** Nobody types a broker address, panel id or token.
  HA already knows them and hands them over. The only thing a person may type
  is their Wi-Fi password, once, on a screen with a real keyboard.
- **Nothing needs AI, an account or the internet**, other than fetching the
  firmware. Every step works on an HA with no conversation agent, no
  LumiLang account and the user's own MQTT broker.

## The map

```
 Design ──► Choose a board ──► Get it ──► Install (USB) ──► Adopted ──► Showing
   ▲             │                            │                │           │
   └─ edit ◄─────┴──── compare ◄──────────────┴── recovery ◄───┴───────────┘
```

| # | Stage | Where it happens | Built today | This design changes |
|---|---|---|---|---|
| 1 | Open "Displays" | HA sidebar | Sidebar page `/lumilang` is a virtual panel (V3, #43) | The page becomes the Displays home: designs + panels, the virtual panel moves into the editor preview |
| 2 | Design a screen | HA → Displays → editor | Options flow only: starter screens, entity picker, YAML files | New: the editor (`editor.md`) |
| 3 | Choose a board | Editor → board picker / compare | `BOARDS` in `display.py`; board pages on the bring-up site | New: design-driven board comparison with a "fits / tight / split" verdict |
| 4 | Get the board | Link out to the board page | Board pages, `price_usd` in `boards/*.yml` | Links only; no shop |
| 5 | Install | Install page in the browser, over USB | Bring-up page (WEB-1); owner page `install.html` in PR #1006 (WEB-16), unmerged | Opened from HA with a one-time install link; nothing to type but Wi-Fi |
| 6 | Adoption | HA, automatic | MQTT discovery, confirm step asks for a room | A panel installed from an install link adopts itself: no discovery card to confirm |
| 7 | First screen | Panel + HA | HA pushes the room screen on adoption | HA pushes the design the link was made for; the room screen stays the fallback |
| 8 | Live with it | Panel, HA editor | Options flow, services | Edit in the editor; changes reach the panel as you save |

## 1. Opening Displays

The sidebar entry "Displays" (icon `mdi:tablet-dashboard`) opens the
Displays home. It has two sections:

- **Designs.** Cards, one per design: a thumbnail of page 1 on its target board,
  the design name, the board name, and which panels show it ("On Kitchen
  panel", "Not on a panel yet").
- **Panels.** One row per panel: name, room, status dot (online, offline, needs
  attention), the design it shows, and "Change design".

First run, when there are no designs and no panels, the page shows one
illustrated empty state:

> **Design a screen for your wall**
> Pick the devices you want at hand and see them on a real panel, before you own one.
> [Design a screen]  [I already have a panel]

"I already have a panel" goes straight to stage 5 with no design attached; the
panel gets the room screen, as today.

Acceptance:
- With zero designs and zero panels, the empty state is the only content, and
  both buttons work.
- The existing virtual-panel URL `/lumilang?panel=<id>` still opens that
  panel full-page (it is a contract, `SIDEBAR` in `config_flow.py`); the home
  only shows when there is no `?panel=`.

## 2. Designing

See `editor.md`. The design is stored in HA per design, not per panel, and
targets a board. It needs no panel to exist.

### Setting up a new display (HA-57, HA-58; was HA-48)

A new display is set up in three steps in one sheet, each with Back and a step count (Skip on the first two, Finish on
the last), before the editor opens
(`displays.md`):

1. **Display** — every catalogue glass drawing one sample screen at true relative size, and *Custom* (width, height,
   dpi, round); a name, optional ([Weiter] with none takes a free one, HA-56), and a room.
2. **Layout and style** — first *Start from*: promoted store designs (the 3D house, shown as coming with the store
   until HA can install a whole-document page, HA-9/HA-30; *Weather* (a 2x2 weather tile on a page of its own, which fills the glass; drawn with sample days), *Thermostat*, *Alarm* and *Now playing*, the house's own entity as one tile to the glass, drawn from a demo and not offered while HA has none, a moving picture last on e-paper; *Energy at a glance*, drawn from a demo Energy setup; *Bedside*) and *Create your own with
   AI*, which makes the display at once and opens the editor's AI sheet (the person's own conversation agent drafts
   it, one undoable edit). Then every layout (`layouts.md`) as a card, the person's room drawn in it on the chosen board, with
   one line on what it is for ("Pages of tiles, a room a page", "One long scrolling grid", "One big tile at a
   time"…), and every style (Home Assistant, Light, Dark, the panel's own, the person's own themes) drawn in the chosen
   layout. A layout the board can't have says what it shows instead.
3. **Widgets** (HA-59) — added in order, never placed here (placing is drag and drop on the editor's glass); the
   preview beside them is swiped (or arrowed) through every screen, with no page or screen tabs. Home Assistant's
   devices by room, then by kind, each drawn as the tile the panel will draw (the chosen
   style, its default size), with search and [Add]; beside it, the page they fill, drawn as the panel draws it. Over
   the page, **Colours**: the style's own colours (chosen), six colours that remix the style into a theme of the
   design's own (the panel's look in that colour, as a custom theme is), Light or Dark, and [More], which opens
   Themes' fields for that theme (`editor.md` "Themes": brightness, colour, style, Random, every colour) in the
   page's column, beside the tiles.

Where Home Assistant has fewer than three devices to draw, the layout and style cards are drawn with a demo home
(said in a line; nothing of it is added). The devices step proposes widgets that are no device first (the clock, the
energy flow); widgets from the store follow once Home Assistant can reach it (HA-30: the store's read API is not served
yet). The renderer is started for the recommended board as the Displays page opens, so the cards draw at once, and it
draws at 2x wherever the bundle has a 2x renderer, as the editor's glass does.

What a card shows is drawn by the panel's own renderer, from one renderer for the whole setup (one at a time: another
board's setup stops the one started for the recommended board). The devices' tiles are drawn a screen of tiles at a
time, the ones in view first, then those within three views of it, so a scroll finds them drawn (a hundred devices in
under a second); a tile is drawn again only when its state or style changes. The choices live in the sheet until
[Finish] (no round trip); nothing is created before then.

Stories:

- **S1** As a person who just picked a board, I am asked how the screen should be laid out, and see each layout on my
  board with a line on what it is for, so I can choose without knowing the words.
- **S2** I choose a style the same way, each drawn in the layout I chose. The one in Home Assistant's mode is chosen
  (Dark while HA is dark, Light while it is light) until I pick another.
- **S3** A sensible choice is made for me (the grid; Home Assistant's
  look in its current mode), and I can skip the display and layout steps and keep it; Finish ends the devices step.
- **S4** I browse my devices by room and kind as the tiles the panel will draw, and search them by name, room or id.
- **S5** I add and remove devices; each room's go on a page named after it, small rooms share one ("Pantry · Study"),
  and I see that page fill the glass as the panel will draw it.
- **S6** When a page's screen is full I am told the next device continues on the next screen.
- **S7** [Finish] opens the editor with the design saved as I chose it; I can change all of it there. [Cancel] leaves
  no design behind; starting empty stays one click.
- **S8** While I see my devices as tiles, I tap a colour, or Light or Dark, and every tile and the page are drawn in it
  at once (under 100 ms to the last tile in view), so I can try colours against my own home; the style's own colours
  are one tap back.
- **S9** [More] opens every field of the theme beside the tiles, so each change shows on them as I make it; [Done] keeps
  it, [Cancel] puts back the colours I had. On [Finish] the colours are saved as a theme of my own (named after the
  design unless I name it), which the design wears; I find it in Themes.

Acceptance (frontend tests in `test/setup.test.tsx` and `test/setup.model.test.ts`; the walkthrough is `perf/setup.mjs`):

- S1–S3: the layout step lists every layout with its line, grid preselected (one tile at a time is no choice any more: a round board shows the grid that way) and Home
  Assistant's look; each card is sent to the renderer; Skip keeps the defaults; a fallback layout says what it shows.
- S4: the catalogue groups by room then kind; a search narrows it to matches only; each card is drawn once and kept.
- S5: Add puts the device on its room's page and the preview shows it; rooms of at most half a screen share a page
  while they fit it; no cell of the page's screen is empty; Remove takes it off; a device with no room goes
  on the first page.
- S6: on the 3.5" grid (4 a screen) the fifth device of a room says it continues on screen 2; a scrolling page is
  cut by the board's widget budget and says so.
- S7: Finish saves layout, style and pages and opens the editor; Cancel creates nothing; [Start with an empty
  design] opens an empty editor.
- S8: the style's own colours are chosen; a swatch sends every tile and the page in view to the renderer again with the
  swatch's `dn/lumilang/theme` and compiles nothing again (each card's document is compiled once; on a renderer that takes
  no `dn/lumilang/theme`, the pinned one, its colours go in the document as Themes' glass does); colours had before are
  drawn from the kept drawings; Light and Dark switch Home Assistant's look where no colour is picked.
- S9: More lists the theme's fields in the page's column, the catalogue still shown; a changed colour is drawn on the
  tiles; Cancel puts back the colours from when More opened; Finish creates the theme (`themes/create`, a name taken
  gets a number) and the design wears it as `custom:<id>`; closing the setup, or choosing another style on the layout
  step, creates none.
- Walkthrough: in headless Chromium on the pinned renderer, a display is created end to end and each step is
  screenshot; about 100 entities are drawn by one renderer within 2 s; each colour picked is timed from the tap to
  every drawing in view drawn in it (`colours` in `setup.json`).

## 3. Choosing a board

From the editor's toolbar, **Compare boards** shows the current design
rendered side by side on every supported board (the rows of `BOARDS` in
`display.py` that are real products, plus their `boards/*.yml` name and
price). Each board card shows:

- The design's page 1, rendered at that board's physical size relative to the
  others (a 2.4" board is visibly smaller than a 7").
- A verdict chip, computed from the compile:
  - **Fits**: every page compiles to one document each.
  - **Pages split**: some pages were split to fit (`spec.py` splits a page past
    the widget budget or the grid). The chip says how many pages it becomes.
  - **One tile at a time**: the glass is narrower than `FOCUS_W` (the round
    1.28" face), so each tile gets its own screen.
- Physical size in cm and inches, touch or not, colour or e-paper, and price.
- [Use this board] retargets the design; [Get this board] opens stage 4.

Acceptance:
- The verdicts match what `spec.py` would compile for that board (same page
  count), not a separate estimate.
- Boards render at a common millimetre scale, so relative size is true.

## 4. Getting the board

[Get this board] opens the board's page on the LumiLang site (new tab),
which lists where to buy it. HA remembers "waiting for a Kitchen panel" on the
design card, with [Install it now] for when it arrives.

## 5. Installing

[Install it now] (on the design card, or on "I already have a panel") opens a
dialog in HA:

> **Install a panel**
> The install page asks which board you have, or detects it, and installs the panel.
> 1. Plug the board into this computer with a USB data cable.
> 2. Open the install page. It works in Chrome or Edge on this computer.
> [Make the install link] → [Open the install page]
> This link works once and for 30 minutes. It tells the panel how to reach Home Assistant, so you won't have to type it.
>
> Once the panel is on: what should it show? Its name and room are set on its device page. Both are skippable.

Home Assistant asks nothing about the board (HA-84): the install page holds the whole catalogue, its search and the
probe, so the link names no board and asks the page to detect it, and the page shows its own chooser with detection
offered. Detection works on a board that already runs the panel software; the install page identifies a blank one. The
link is made on the press, not on opening the dialog, because making one mints a broker login.

The link is `https://<site>/install/#t=<token>` (a fragment, so the token never
reaches a server log). The token is one-time, 30 minutes, and carries: the
broker host, port, TLS flag, per-panel MQTT credentials HA minted for this
panel, the panel id HA reserved, the design id, and the request to detect the
board. HA holds the token server-side; the page only relays it to the panel.

*Changes existing behaviour.* Today a person types broker, panel id and
password into `install.html` (PR #1006, step 4 of its glass check). With a
link, those fields are pre-filled and hidden behind "Advanced". A person who
opens the install page without a link still gets the typed flow.

The install page, one column, one step visible at a time, each step's
progress named with its bound (WEB-16's rule):

1. **Connect** — "Select your board's USB port." Chrome's port picker. If the
   design targets a board, the page expects it and says so: "Expecting:
   Elecrow CrowPanel 3.5"."
2. **Identify** — the probe runs (WEB-2). "Checking which board this is… (up to
   20 s)". If the probe says a different board than the design targets:
   "This is a 2.4" board, but your design was made for a 3.5" board. Your
   design will be adapted: 3 pages instead of 1. [Continue] [Compare in Home
   Assistant]".
3. **Install** — "Installing the panel software… 1.2 of 1.9 MB" with a
   progress bar and "(about 40 s, keep the cable in)".
4. **Wi-Fi** — the only typed step. The page asks the panel to scan
   (a serial `wifi scan`, *new*: `log.md:78` names it, it doesn't exist) and
   shows the networks it sees, strongest first, lock icon on secured ones.
   Pick one, type the password, [Connect]. "Joining 'Hollowell 5G'… (up to 20
   s)". On failure: "The panel couldn't join 'Hollowell 5G': wrong password.
   Try again." (the reason from the panel, not a guess).
5. **Home Assistant** — the page writes the link's settings with `keep set` /
   `keep secret` (PR #1006) and waits for the panel to reach the broker:
   "Connecting to Home Assistant… (up to 30 s)". Success: "Done. You can
   unplug the board and put it where it belongs." with a picture of the
   panel showing the design.

The panel's own screen during install mirrors the page: "Installing…",
"Joining Wi-Fi…", "Connecting to Home Assistant…", then the design.

Acceptance:
- With a link, the only field a person types is the Wi-Fi password.
- An expired or used link opens the page with: "This install link has expired.
  Make a new one in Home Assistant: Displays → Install a panel." and still
  allows the typed flow.
- Nothing from the token is shown, logged, or stored by the page, and it isn't
  put in any URL other than the one it arrived in. The page removes the
  fragment from the address bar on load.

## 6. Adoption

The panel announces itself on `disp/<id>/up/announce` with the id HA
reserved. HA recognises the id as issued by an install link and adopts it
without asking:

- *Changes existing behaviour.* Today every discovered panel opens a
  discovery card with the confirm step ("Add panel {name}? Its room's devices
  become its first screen", `strings.json`). A reserved id skips confirm: the
  link says the design's room if it carries a design, else none (the room is
  set on the device page once the panel is on). An unreserved announce
  still gets the discovery card, unchanged.
- HA shows a notification: "Kitchen panel is on your wall. It's showing
  'Kitchen'." with [Open Displays].

## 7. The first screen

HA compiles the design for the board the panel announced (its `model` and
`caps`) and pushes it, retained, on `dn/lumilang/doc`, exactly as it pushes the
room screen today (`_first_screen` in `__init__.py`). If the board differs from
the design's target, the design is compiled for the real board; it may split
pages. The design card then shows "Adapted for 2.4": 3 pages".

## 8. Living with it

- Editing a design that panels show updates them on **Save**. The editor's
  save bar says "Save · updates Kitchen panel". There is no separate "Send".
- A panel's row has [Change design] (pick any design; compiled for that
  panel), [Show on this device] (the virtual mirror, today's `mirror`), and
  the existing Configure (options flow) for display settings.
- One design can be on several panels; each compiles for its own glass.

## Recovery paths

| Situation | What the person sees | Where | Built today |
|---|---|---|---|
| No Wi-Fi saved on the panel | On glass: the network picker (`ui_wifi.c`), "Not now" goes to the lock screen | Panel | Yes |
| Wi-Fi password wrong | Install page step 4: "wrong password" from the panel, retry in place | Page | Partly (#1006 names waits, not the reason) |
| Wi-Fi gone later | On glass: "No Wi-Fi · 'Hollowell 5G' is out of reach. Retrying… [Choose network]" | Panel | No: today it shows the lock screen |
| Broker refuses the panel | On glass: "Home Assistant refused this panel: not authorized. Reinstall it from Home Assistant: Displays → the panel → Reinstall." HA raises a repair on the panel | Panel + HA | No: only "mqtt down" in settings; WEB-16 requires the reason on glass |
| Panel offline in HA | Panel row: grey dot, "Offline since 14:02"; after 1 h a repair "Kitchen panel is offline" with checks (power, Wi-Fi, [Show last report]) | HA | Status entity yes; repair no |
| Panel lost or replaced | Panel row → [Replace panel]: makes an install link that reuses the old panel's id, design and entities, so automations keep working | HA | No |
| Reflash (same board) | The install page, same link flow; settings kept unless "Erase device" is ticked (WEB-4 keeps Wi-Fi) | Page | Yes (WEB-4) |
| Wrong board for the design | Install page step 2 warning (above), and the design card "Adapted for …" | Page + HA | No |
| Design refused by the panel | Existing repair "Kitchen panel refused its screen" (`strings.json`), plus the editor shows the same finding inline on the next open | HA | Repair yes |
| Entity removed from HA | Existing repair "shows an entity that is gone" with a replace picker; the editor marks the tile "Missing: light.kitchen_old" | HA | Repair yes |

## Open decisions (for the user; the defaults are taken above)

1. The install link carries per-panel MQTT credentials HA mints. That needs
   HA to create broker users: automatic on the Mosquitto add-on (its user
   list), manual on any other broker. Default: mint on the add-on, otherwise
   fall back to the typed broker fields.
2. Adoption without the confirm card. Default: only for ids HA reserved
   through an install link.
3. The install page's host. Default: the LumiLang site (lumilang.ai); an
   offline HA can't serve firmware anyway.
