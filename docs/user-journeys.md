# User journeys

What an owner does, sees, and does next when it goes wrong, for every task
from installing the integration to fixing a panel that stopped. Each journey
ends in a state the owner can see in Home Assistant; none ends in "check the
log". The editor's design is in `ux/editor.md`, the design-to-wall journey
(the design, the install link) in `ux/journey.md`.

| # | Journey | Where | Not built yet |
|---|---|---|---|
| 1 | Install the integration | HACS or `scripts/install_into_config.sh` | |
| 2 | Connect a broker | Settings → Devices & services | |
| 3 | Get a panel in | Sidebar → Displays → Panels | |
| 4 | Name it and give it a room | The Add dialog; the device page | |
| 5 | See whether it is online, and why not | Displays → Panels; the device page | |
| 6 | Watch it live | Displays → Panels → Live view | |
| 7 | Edit its screen | Displays → a design | |
| 8 | Start from a design or starter | Displays → New design; Configure → Screen | |
| 9 | Troubleshoot | Displays → Panels → Diagnostics; Settings → Repairs | |

The last column is this document's to-do list: a change that builds a step
removes it there.

Rule for every journey: a state that blocks the owner says which state it is,
why, and the one action that moves it on (a button, or the exact place to go).
"Waiting…" with no reason is a bug.

## 1. Install the integration

1. Install from HACS (a custom repository, then *Download*), or by hand: unpack the release's `lumilang.zip` into
   `config/custom_components/lumilang`, or run `scripts/install_into_config.sh lumilang.zip` (or a `<tag>`) on the HA
   host, which backs up the installed copy, swaps it in and prints the version and commit it installed.
2. Restart Home Assistant.
3. *Displays* appears in the sidebar. Settings → Devices & services shows
   LumiLang once a panel is found or added.

Which version runs: the foot of Displays → Panels and Displays → Panels →
*Diagnostics* name the integration's version and commit; so does a panel's
diagnostics download (device page → ⋮). `scripts/install_into_config.sh v0.3.0`
installs exactly the 0.3.0 release.

## 2. Connect a broker

Nothing to choose: panels reach Home Assistant over a WebSocket on its own address. Two other setups, both in
[local-setup.md](local-setup.md):

- **Your own MQTT server**, the one Home Assistant's MQTT integration uses: make a login for the panel there, enter it on
  the panel and press **Add** on its card.
- **A separate LumiLang broker**: Settings → Devices & services → Add integration → LumiLang → *A panel on a LumiLang
  broker*: host, port, an account that reads `disp/+/up/#` and `disp/+/dn/#` and writes `disp/+/dn/#`, TLS.

## 3. Get a panel in

A panel announces itself when it connects. Home Assistant lists it at once:

1. Open Displays → **Panels**. *Waiting to be added* lists every panel the
   broker has announced that is not added yet, with its name, board,
   firmware and when it was last heard.
2. Press **Add**. The dialog asks for a name (the panel's own, or the room's)
   and a room. **Add** puts the room's devices on it as its first screen.
3. The panel moves to *Added* and shows *Online* within a minute.

While panels wait, a repair says "Panels waiting for you: N" and links
to the Panels section; it goes away when none wait. An added panel that lost
its login (*Forget server* on it, or a reset) counts too: its own row says it
wants to pair again, and **Enter code** takes the code it shows. Its name, room
and screen stay. HA's own *Discovered* cards
under Devices & services do the same thing and stay in step.

Panels that **cannot** be added are listed under *Can't be added*, each with
the reason:

| Reason shown | Meaning | Fix |
|---|---|---|
| Its firmware can't show screens from Home Assistant | The announce lacks `remote: true` (no `lumilang-remote`) | Install firmware with lumilang-remote |
| Its announcement can't be read | Not JSON, or a version this integration doesn't speak | Update the panel's or the integration's version |
| Only its health was heard | The firmware never announced | Update the firmware |

Panels not heard from since Home Assistant started (a retired board, a test
panel that is gone) are listed under *Not heard from* with **Forget**, and
**Forget all** for the lot: it removes their discovered card and what they
left on the broker. A panel that comes back announces again and reappears.

An install link (no screen makes one any more, HA-84) skips this journey: the panel adds
itself with the room and design the link carried (`ux/journey.md` §5-6).

A browser can be a panel too: Displays → *Use this browser as a panel*.

## 4. Name and room

The Add dialog sets both. Later: the device page (Settings → Devices →
the panel → ✎) renames it or moves it to another room. A panel showing its
room's screen follows the new room within a second.

## 5. Online, offline, and why

Displays → Panels and the device's *Online* sensor show one of:

| Shown | When |
|---|---|
| Online | The panel said `online` and its health is current |
| Offline since 14:02 | The panel's last will (or its own `offline`) said so |
| Not heard from since 14:02 | It said `online`, but nothing came for 3 minutes though it sends its health every minute: the broker kept an old `online` (the device's *Online* is then *unknown*) |
| Needs attention | It refused its screen, or a screen entity is gone: the repair says which |

The device page's *Last seen* is the last message heard from the panel, to the minute.
A panel not online for an hour gets a repair (Settings → Repairs) saying since
when and what to check; it goes away when the panel is back.

## 6. Watch it live

Displays → Panels → **Live view** (or `?mirror=<id>`, or the dashboard card
`custom:lumilang-card` with `mirror:`) draws what the panel shows, with
the panel's own renderer. Until it can, it says which of these holds, with
**Retry**:

| Shown | Next step offered |
|---|---|
| This panel is not added | **Open Displays → Panels** (journey 3), Retry |
| Home Assistant hasn't sent this panel a screen yet | **Send its screen now** (its room's, if it has none), Retry |
| The panel has been offline since … | Waits for what HA last sent it; the glass then carries the note |
| Nothing arrived from the broker in 10 s | Grant HA's MQTT account read on `disp/+/dn/#`; Retry |
| The panel could not start: … | Retry; the reason is HA's or the browser's |

Notes over the glass, once it draws:

- *The broker doesn't let Home Assistant read `disp/<id>/dn/#`*: the view shows
  what HA itself sent (it falls back after 3 s), not what the broker holds.
- *Offline since …*: what HA last sent it.
- *The panel shows another app*: open *Remote screen* on the panel. Needs
  firmware that reports its foreground app (`fg` in `up/health`).
- *Drawn by renderer …*: the panel's own firmware has no published renderer.
- *This panel's software doesn't say whether it is light or dark*: the colours may differ from the panel's.

The view wears the light or dark the panel says it wears (`up/lumilang/theme`), whatever look sends it, also after a
pick in the panel's settings; while it is open it asks the panel every 30 s (HA-230).

## 7. Edit a screen

Displays → a design → drag devices onto the panel, click a tile to change
it. Saving updates every panel showing the design. Displays → Panels →
*Change design* picks which design a panel shows.

The glass has two modes, switched under it:

| Mode | A tap or click on a tile | Elsewhere on the glass |
|---|---|---|
| *Edit layout* | selects it (its inspector opens); a long-press (touch) or a drag (mouse) moves it; its corner grip resizes it, by finger at once | editor gestures: drop targets, the "+" cells |
| *Try it* | does what it does on a panel: sheets, sliders, page arrows, swipes and the screen's own state all work | as on a panel |

**Preview on a panel.** *Preview on Kitchen panel* under the glass shows the
design on that panel while you edit (pick another panel beside it). It is off
when the editor opens and never turns itself on. Each edit reaches the panel
300 ms after the last one. If someone tapped the panel in the last minute, or
it shows an alert, the editor asks first. During the preview, taps on the
panel page and scroll as usual and run nothing on Home Assistant. The panel gets
its own screen back when you stop, leave the editor, close the browser, after
10 minutes without an edit, when another editor previews it, when an alert
comes, or when it reconnects; saving makes the design its real screen.

In *Try it* nothing reaches a device until you say so. The first tap on a
control asks once: "Taps here will control real devices. Continue?" That tap
itself is not carried out. After *Yes, control devices* every further tap acts
at once, as you and with your rights in Home Assistant; locks, doors, gates,
valves, sirens, alarms and anything that reaches a whole room or Home Assistant
itself still ask every time, and a tap that fails says why
beside your finger. After *Look only* a tap is named instead — "This tap would
turn on Kitchen ceiling." — with a button that turns control on.
The two keys under the glass, *Look only* and *Control*, show the choice and
change it. Going back to *Look only* also ends what a tap still has running; a
script of your own that the tap started runs on to its end in Home Assistant. The
yes is kept for you in this browser, for the designs you gave it on and what
you add to them by hand: a design from somebody else, or one an AI changed,
asks again. Values on the glass are live in both. A mode switch, not a gesture, tells editing from
using: a tap on a tile in *Edit layout* always selects, so selecting never
also switches a light.

## 8. Designs and starters

- Displays → **New design**: pick a board (or the panel you have) and a room;
  the room's devices are the first tiles.
- Configure on the device's integration entry → *Screen*: a starter screen
  (room, lights, climate, media, entities) without the editor.
- Screen files in `/config/lumilang/screens/` (README).

## 9. Troubleshoot

| Symptom | Where to look |
|---|---|
| A panel isn't listed at all | Panels section empty: HA hears nothing from it. Check the panel's Wi-Fi and broker; on a fleet broker, that the account may read `disp/+/up/#` |
| Listed but can't be added | The reason in *Can't be added* |
| Added, blank or old screen | Live view's state; *Last render* on the device page; Settings → Repairs |
| HA's screen is sent but the panel shows its home screen | The screen is inside the panel's *Remote screen* app: open it on the panel |
| Live view says the broker won't let HA read `dn/` | Give HA's MQTT account `read` (or `readwrite`) on `disp/+/dn/#` in the broker's ACL |
| Taps do nothing | The device's *Emit* event entity shows each tap the panel sent: none means the panel sent none |
| Not sure where it breaks | Displays → Panels → *Diagnostics*: the brokers, each panel's status and screen, whether the broker hands HA its own `dn/` back, open repairs, each with its fix; **Download** for a support request |
| Still stuck | Device page → ⋮ → Download diagnostics (secrets removed) |
