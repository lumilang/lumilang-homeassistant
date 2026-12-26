# Set up locally

LumiLang panels and Home Assistant work together on your home network with no LumiLang account and no LumiLang cloud.
The panel and Home Assistant talk MQTT through a broker on your network: Home Assistant's own (the Mosquitto add-on),
or the small broker LumiLang runs inside Home Assistant. (Auf Deutsch: [local-setup.de.md](local-setup.de.md).)

## What needs the internet, and what does not

| Step | Needs |
|---|---|
| Installing the integration (Marketplace, HACS or the zip) | the internet, once |
| Flashing a panel with the install page | the internet, once: the page and the firmware come from the web |
| The panel's very first start | nothing: without the internet it waits about 30 seconds for the clock, then makes its own key anyway. Firmware older than 2026-12-23 needs the internet once |
| Everything after that: screens, taps, updates of what the panel shows | only your home network |

This path was tested with a real Home Assistant and no internet, with the panel's own firmware running
in an **emulator** (QEMU, an ESP32-C3 with a 320x240 screen), over plain MQTT on both brokers and over the WebSocket on
Home Assistant's own port, with the panel's code built for Linux as the phone app runs it, and with a simulated panel;
not yet on a real board.

## Before you start

- Home Assistant 2026.2 or newer, reachable on your home network (for example `192.168.1.20`).
- A panel and a USB cable, and a computer with Chrome or Edge for the install page.
- The panel and Home Assistant on the same network: the panel must reach Home Assistant's address.

## 1. Install the integration

This is an early preview; the [README](../README.md#install) says what does not work yet and has each click.

- Home Assistant 2026.11 or newer: Settings → *Marketplace* → *Add from link*, with this repository's address. It asks
  for a free GitHub account once.
- Any version, no account: the five commands under [Without the Marketplace](../README.md#without-the-marketplace).
- Older versions with HACS, which Home Assistant does not include: HACS → three dots → *Custom repositories* → add this
  repository as an *Integration* → *Download*.

Then restart Home Assistant (Settings → System → three dots → *Restart*). *Displays* appears after the next step, not
after the restart.

## 2. Choose the broker

Settings → Devices & services → *Add integration* → **LumiLang** → *ESP board*. The menu offers:

- **Home Assistant's MQTT broker**: pick it when you already use the Mosquitto add-on (or another broker in Home
  Assistant's MQTT integration). Nothing else to set up. Without the MQTT integration it says *Home Assistant's MQTT
  integration is not set up*: add it, or take the next choice.
- **LumiLang's own broker in Home Assistant (no add-on)**: no add-on, works on every kind of Home Assistant
  (OS, Supervised, Container, Core). The form shows the addresses it will listen on and the port (1883). Press
  *Submit*. The answer reads: *The broker runs at mqtt://192.168.1.20:1883. Next: open Displays → Install a panel.*
- **A LumiLang broker**: a broker of your own elsewhere (an account that reads and writes `disp/#`), with or without TLS.

Home Assistant Container: run the container with host networking (`network_mode: host`), or publish the port you
chose (`-p 1883:1883`), so panels can reach it.

## 3. Install a panel

1. Open **Displays** in the sidebar → **Install a panel**. Pick the board, give it a name and a room.
2. Open the install link on the computer with the panel plugged in by USB. The page flashes the panel and writes your
   Wi-Fi and the panel's own broker login into it. Nobody types an address or a password.
3. The panel restarts, joins your Wi-Fi and connects. Within a minute it appears under *Displays → Panels* as
   **Online**, adds itself with the name and room from the link, and shows that room's devices.

Without the install page (a panel already flashed, and you are at home on a serial console): the panel's USB console
takes the same settings. The install link carries them: the part after `#t=` is base64 of a JSON object whose `mqtt`
holds `uri`, `id` and `pass`, and whose `claim` is the claim. Type, with those values:

    keep set mqtt-link id dfp_0a1b2c3d4e5f6a7b
    keep secret mqtt-link pass <pass>
    keep secret mqtt-link claim <claim>
    keep set mqtt-link uri mqtt://192.168.1.20:1883

## 4. Check that it works

- *Displays → Panels* shows the panel **Online**, and *Live view* shows its screen.
- Tap a tile on the panel: the light (or switch) changes in Home Assistant. Change it in Home Assistant: the panel
  follows within a second.
- *Displays → Panels → Diagnostics* lists `wslink: tcp on` with the address and port, and the panel's id under `live`.

## When something goes wrong

| What you see | What it means | What to do |
|---|---|---|
| *Another program on this machine already uses that port* (in the form) or a repair *LumiLang's broker cannot use port 1883* | The Mosquitto add-on or another broker already listens there | Use Home Assistant's MQTT broker instead, or pick another port (1884) and make a new install link |
| *Home Assistant has no address on a home network* | Home Assistant's network adapter is off, or it has only a public address | Settings → System → Network: enable the adapter on your home network |
| The panel's status (on its screen or its USB console) says *wrong username or password* | The panel's login is not the one Home Assistant made, or the panel was removed | Make a new install link and flash or type it again |
| The panel shows *mqtt waiting for the identity* | The panel's first start has no internet to set its clock | Wait: it goes on after about 30 seconds. Firmware older than 2026-12-23 needs the internet once, then works offline |
| The panel stays offline, no error on its screen | The panel cannot reach Home Assistant's address: another network, a guest Wi-Fi, a VLAN, or a firewall on the port | Put the panel on the network Home Assistant is on, or open the port on the Home Assistant machine |
| A panel installed again stays offline and says *wrong username or password* | It is still added under its old entry, which holds its place on the broker | Remove it under *Displays → Panels*, then install it again |
| Five wrong logins in a minute | The broker shuts that address out for ten minutes | Correct the login; it lets the address in again after ten minutes |
| Displays is missing after Home Assistant restarted, before the first panel was added | Home Assistant loads LumiLang at start only once it has a panel | Open *Add integration → LumiLang → ESP board* and pick your broker again: the page, the broker and a link still valid come back |
| The panel lost its screen after Home Assistant restarted | It reconnects by itself within seconds; Home Assistant keeps what it last sent | Wait a moment; if it stays, see *Displays → Panels → Diagnostics* |

## Moving to the cloud later, or never

Nothing here needs an account. If you later link a LumiLang account (Settings → Devices & services → *Add integration* → LumiLang →
*Link a LumiLang account*), panels keep their local broker; the account adds the cloud features. To move a panel to
another broker, make a new install link while that broker is chosen and install the panel again.

## Security

On the local path, traffic between the panel and Home Assistant is neither encrypted nor signed: anyone who can read
and send on your home network can read what your panels show and drive them. Each panel still has its own login, made
by Home Assistant, which can read and write only that panel's own topics. If you need more, use your own broker with TLS
or the LumiLang cloud.

- Home Assistant keeps only a salted hash of each panel's password (`.storage/lumilang.wslink`); the panel keeps its
  password in its flash. Removing a panel deletes its login and ends its connection at once.
- LumiLang's own broker listens only on your home-network addresses (private addresses of the adapters enabled under
  Settings → System → Network), never on a public, tailnet or link-local address. Install links name the address Home
  Assistant routes by. It also answers on Home Assistant's own port at `/api/lumilang/mqtt` (MQTT over
  a WebSocket), encrypted wherever Home Assistant itself is served over https.
- Limits that protect Home Assistant itself: 64 panels at once, packets up to 64 KiB, 100 packets a second per panel,
  32 kept messages per panel, a login within 5 seconds of connecting, and five failed logins in a minute shut an
  address out for ten minutes. Panels that reach Home Assistant through one address (behind a router's NAT or a proxy)
  share that count.
