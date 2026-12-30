# Set up locally

This guide is about the versions after 0.3.0. For 0.3.0, read [the guide of that version](https://github.com/lumilang/lumilang-homeassistant/blob/v0.3.0/docs/local-setup.md).

LumiLang panels and Home Assistant work together on your home network with no LumiLang account and no LumiLang cloud.
A panel talks to Home Assistant over a WebSocket on Home Assistant's own address, so nothing new listens on your
machine and nothing has to be opened in a firewall. LumiLang's own broker inside Home Assistant serves the panels. If
you run an MQTT server of your own, you can connect a panel to that one by hand instead. (Auf Deutsch: [local-setup.de.md](local-setup.de.md).)

## What needs the internet, and what does not

| Step | Needs |
|---|---|
| Installing the integration (Marketplace, HACS or the zip) | the internet, once |
| The first start of Home Assistant after installing LumiLang, updating it from 0.4.8 or older, or updating Home Assistant itself | the internet: Home Assistant fetches a package LumiLang needs. Without it LumiLang does not load; restart Home Assistant once it is back online |
| Flashing a panel with the install page | the internet, once: the page and the firmware come from the web |
| Panel firmware updates through Home Assistant | the internet when Home Assistant looks for firmware (a signed file of about 1 KB, once a day) and when you press *Install* (the image, 2.6 to 2.9 MB). Without internet, fill `config/lumilang_firmware/` by hand (below) |
| The panel's very first start | nothing: without the internet it waits about 30 seconds for the clock, then makes its own key anyway. Firmware older than 2026-12-23 needs the internet once |
| Everything after that: screens, taps, updates of what the panel shows | only your home network |

This path was tested with a real Home Assistant and no internet, with the panel's own firmware running
in an **emulator** (QEMU, an ESP32-C3 with a 320x240 screen), over the WebSocket on Home Assistant's own port, with the panel's code built for Linux as the phone app runs it, and with a simulated panel.
Without the internet it has not been tried on a real board yet. The listener on a port of its own is gone: everything runs over the WebSocket.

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

Then restart Home Assistant (Settings → System → three dots → *Restart*). *Designs* appears after the next step, not
after the restart.

## 2. Nothing to set up for the broker

There is no broker question and no port. The integration announces the address panels dial on your network and serves
them itself. If Home Assistant also answers over HTTPS, on its own port or behind a proxy that its network settings
name, panels can use that too: you pick HTTPS or HTTP when you add the panel, and HTTPS is preselected.

## 3. Install a panel

1. Open **Designs** in the sidebar → **Install a panel** → **Open lumilang.ai**, on a computer with Chrome or Edge.
2. Plug the panel in with a USB data cable. The page installs it and puts it on your Wi-Fi.
3. On your Wi-Fi the panel looks for every Home Assistant and shows six digits.
4. In the Home Assistant that should own it, open the panel's card under Settings → Devices & services (or its row under
   *Designs → Panels*, *Waiting to be added*) and type the digits. Both sides check them. The panel gets a login of its
   own, and your other Home Assistants stop showing it. It then appears as **Online**; choose its design there.

A panel that is flashed already starts at step 3. After three wrong codes the panel shows a new one. If it finds no
Home Assistant, type the address in its settings.

A panel on your own MQTT server: make a login for it there, enter the server and the login on the panel, and press *Add*
on its card in Home Assistant. Home Assistant's MQTT integration must be set up. Give that login only the panel's own
topics (`disp/<its id>/#`) if your server can limit it.

## 4. Check that it works

- *Designs → Panels* shows the panel **Online**, and *Live view* shows its screen.
- Tap a tile on the panel: the light (or switch) changes in Home Assistant. Change it in Home Assistant: the panel
  follows within a second.
- *Designs → Panels → Diagnostics* lists `wslink: ws on` and the panel's id under `live`.

## 5. Update a panel's firmware

A panel with older firmware shows an update on its device in Home Assistant (*Firmware update*), with the new version
and what changed. Press *Install*: Home Assistant fetches the image for the panel's chip from `lumilang.ai/install/firmware/`
if it does not have it yet, hands it to the panel, shows the progress, and the panel restarts into it or goes back to the
firmware it had. Home Assistant holds no key; the panel checks the signatures itself. A panel that is offline, one on battery
that sleeps between wakes, a board the feed has no image for and a panel that already runs a newer build each say so in the
update's `note` attribute, and a panel without an offer keeps following its own store.

Without internet at the time you press: copy the signed `firmware.json` and the image files it names from
`https://lumilang.ai/install/firmware/` to a folder on a computer with internet, run `python3 scripts/firmware_folder.py FOLDER`
from this repository, and copy FOLDER to `config/lumilang_firmware/`. Home Assistant uses that folder as it is and never
replaces it; delete its `bundle.json` to go back to the feed. To stop the daily look, switch off *Designs → Settings →
Panel firmware*.

## When something goes wrong

| What you see | What it means | What to do |
|---|---|---|
| A repair *Panels have no address to reach Home Assistant at* | Home Assistant's network adapter is off, or it has only a public address | Settings → System → Network: enable the adapter on your home network |
| The panel's status (on its screen or its USB console) says *wrong username or password* | The panel's login is not the one Home Assistant made, or the panel was removed | Remove the panel under *Designs → Panels* and pair it again with the code it shows |
| The panel shows *mqtt waiting for the identity* | The panel's first start has no internet to set its clock | Wait: it goes on after about 30 seconds. Firmware older than 2026-12-23 needs the internet once, then works offline |
| The panel stays offline, no error on its screen | The panel cannot reach Home Assistant's address: another network, a guest Wi-Fi, a VLAN, or a firewall | Put the panel on the network Home Assistant is on, and let it reach Home Assistant's own port |
| A panel installed again stays offline and says *wrong username or password* | It is still added under its old entry, which holds its place on the broker | Remove it under *Designs → Panels*, then install it again |
| The panel says that the server's certificate changed | Home Assistant or the proxy got a new certificate that no public authority vouches for, or someone is in between | If you changed the certificate, choose *Forget server* on the panel and enter the code it shows on its card; its room and screen stay |
| Five wrong logins in a minute | The broker shuts that address out for ten minutes | Correct the login; it lets the address in again after ten minutes |
| The panel lost its screen after Home Assistant restarted | It reconnects by itself within seconds; Home Assistant keeps what it last sent | Wait a moment; if it stays, see *Designs → Panels → Diagnostics* |

## Moving to the cloud later, or never

Nothing here needs an account. If you later link a LumiLang account (Settings → Devices & services → *Add integration* → LumiLang →
*Link a LumiLang account*), panels keep reaching Home Assistant as before; the account adds the cloud features. To move a panel to
a LumiLang broker, add it under *Add integration → LumiLang → A panel on a LumiLang broker* and install the panel
again.

## Security

Over HTTPS, everything between the panel and Home Assistant is encrypted. A certificate that a public authority vouches
for is checked by its name; any other is pinned when you pair the panel, and the panel refuses a different one. A panel
that uses HTTPS never falls back to HTTP by itself.

Over HTTP, the pairing is still safe: the six digits never cross the network, and nobody who listens can work them out
or read the login. What follows is not encrypted: anyone who can read your home network can read what your panels show
and the login they sign in with, and can drive them.

Each panel has its own login, made by Home Assistant, which reads and writes only that panel's own topics.

- Home Assistant keeps only a salted hash of each panel's password (`.storage/lumilang.wslink`); the panel keeps its
  password in its flash. Removing a panel deletes its login and ends its connection at once.
- A pairing leaves a key in that file, with which Home Assistant proves itself to the panel. A backup of Home Assistant
  holds it too: whoever has the backup can pass as this Home Assistant to your panels, so encrypt your backups.
- Whoever reads an install link can use it until a panel has claimed it, for two and a half hours at most. The password
  in it ends once the panel has one of its own.
- LumiLang's own broker listens only on your home-network addresses (private addresses of the adapters enabled under
  Settings → System → Network), never on a public, tailnet or link-local address. Install links name the address Home
  Assistant routes by. It also answers on Home Assistant's own port at `/api/lumilang/mqtt` (MQTT over
  a WebSocket), encrypted wherever Home Assistant itself is served over https.
- Limits that protect Home Assistant itself: 64 panels at once, packets up to 64 KiB, 100 packets a second per panel,
  32 kept messages per panel, a login within 5 seconds of connecting, and five failed logins in a minute shut an
  address out for ten minutes. Panels that reach Home Assistant through one address (behind a router's NAT or a proxy)
  share that count.
