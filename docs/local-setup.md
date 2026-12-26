# Set up locally

LumiLang panels and Home Assistant work together on your home network with no LumiLang account and no LumiLang cloud.
A panel talks to Home Assistant over a WebSocket on Home Assistant's own address, so nothing new listens on your
machine and nothing has to be opened in a firewall. Which broker carries the messages behind it is nobody's choice:
where Home Assistant's MQTT integration is set up, that broker carries them; where it is not, LumiLang's own broker
inside Home Assistant serves the panels. (Auf Deutsch: [local-setup.de.md](local-setup.de.md).)

## What needs the internet, and what does not

| Step | Needs |
|---|---|
| Installing the integration (Marketplace, HACS or the zip) | the internet, once |
| Flashing a panel with the install page | the internet, once: the page and the firmware come from the web |
| The panel's very first start | nothing: without the internet it waits about 30 seconds for the clock, then makes its own key anyway. Firmware older than 2026-12-23 needs the internet once |
| Everything after that: screens, taps, updates of what the panel shows | only your home network |

This path was tested with a real Home Assistant and no internet, with the panel's own firmware running
in an **emulator** (QEMU, an ESP32-C3 with a 320x240 screen), over the WebSocket on Home Assistant's own port, with the panel's code built for Linux as the phone app runs it, and with a simulated panel;
not yet on a real board. The listener on a port of its own is gone: everything runs over the WebSocket.

## Before you start

- Home Assistant 2026.2 or newer, reachable on your home network (for example `192.168.1.20`).
- A panel and a USB cable, and a computer with Chrome or Edge for the install page.
- The panel and Home Assistant on the same network: the panel must reach Home Assistant's address.

## 1. Install the integration

This is an early preview; the [README](../README.md#install) says what does not work yet and has each click.

- Home Assistant 2026.11 or newer: Settings → *Marketplace* → *Add from link*, with this repository's address. It asks
  for a free GitHub account once.
- Any version, no account: the five commands under [Without the Marketplace](../README.md#without-the-marketplace).
- Older versions with HACS, which Home Assistant does not include: [step 1 of the README](../README.md#1-get-lumilang-into-home-assistant).

Then restart Home Assistant (Settings → System → three dots → *Restart*). *Displays* appears after the next step, not
after the restart.

## 2. Nothing to set up for the broker

There is no broker question and no port. The integration announces the address panels dial on your network and
serves them itself, or passes their messages to the broker Home Assistant's MQTT integration already uses. Adding or
removing that integration changes the route by itself; panels keep working.

Home Assistant answering only over HTTPS is the one case that needs your hand: a panel speaks a plain WebSocket and
holds no certificate store, so it cannot sign in, and a repair says so. Put the certificate on a reverse proxy and
let Home Assistant answer over HTTP inside your home network.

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
    keep set mqtt-link uri ws://192.168.1.20:8123/api/lumilang/mqtt

## 4. Check that it works

- *Displays → Panels* shows the panel **Online**, and *Live view* shows its screen.
- Tap a tile on the panel: the light (or switch) changes in Home Assistant. Change it in Home Assistant: the panel
  follows within a second.
- *Displays → Panels → Diagnostics* lists `wslink: ws on`, which route carries the panels (`relay` or `own`), and
  the panel's id under `live`.

## When something goes wrong

| What you see | What it means | What to do |
|---|---|---|
| A repair *Panels cannot reach Home Assistant over HTTPS* | Home Assistant itself answers only over HTTPS, which a panel cannot speak | Let a reverse proxy hold the certificate and Home Assistant answer over HTTP on the home network |
| A repair *Panels have no address to reach Home Assistant at* | Home Assistant's network adapter is off, or it has only a public address | Settings → System → Network: enable the adapter on your home network |
| A repair *LumiLang cannot reach Home Assistant's MQTT broker* | The MQTT integration's broker did not take the connection | Settings → Devices & services → MQTT: check that it is connected. Panels are served by Home Assistant meanwhile |
| The panel's status (on its screen or its USB console) says *wrong username or password* | The panel's login is not the one Home Assistant made, or the panel was removed | Make a new install link and flash or type it again |
| The panel shows *mqtt waiting for the identity* | The panel's first start has no internet to set its clock | Wait: it goes on after about 30 seconds. Firmware older than 2026-12-23 needs the internet once, then works offline |
| The panel stays offline, no error on its screen | The panel cannot reach Home Assistant's address: another network, a guest Wi-Fi, a VLAN, or a firewall | Put the panel on the network Home Assistant is on, and let it reach Home Assistant's own port |
| A panel installed again stays offline and says *wrong username or password* | It is still added under its old entry, which holds its place on the broker | Remove it under *Displays → Panels*, then install it again |
| Five wrong logins in a minute | The broker shuts that address out for ten minutes | Correct the login; it lets the address in again after ten minutes |
| The panel lost its screen after Home Assistant restarted | It reconnects by itself within seconds; Home Assistant keeps what it last sent | Wait a moment; if it stays, see *Displays → Panels → Diagnostics* |

## Moving to the cloud later, or never

Nothing here needs an account. If you later link a LumiLang account (Settings → Devices & services → *Add integration* → LumiLang →
*Link a LumiLang account*), panels keep reaching Home Assistant as before; the account adds the cloud features. To move a panel to
a LumiLang broker, add it under *Add integration → LumiLang → A panel on a LumiLang broker* and install the panel
again.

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
