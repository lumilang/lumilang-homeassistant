# Developing the integration

[Back to the README](../README.md)

The Displays page (`custom_components/lumilang/frontend/displays.js`) and the code editor (`editor.js`) are built from
`frontend/`, not committed: run `scripts/build_frontend.sh` once in a checkout (Node 20 or newer) and again after a change
under `frontend/`; CI and the release workflow build them the same way. A folder copied from git without them still loads
and logs that the Displays page is missing; `pytest` needs them (tests/test_frontend.py serves them).
A branch that still has them committed takes main in with `scripts/take_main_in.sh` (see its header); that merge deletes your built copies, so build again afterwards. HACS cannot install the default branch of this repository: `zip_release` makes it download the release asset named for the version, and there is none for `main` (hacs/integration `repositories/base.py`: `download_zip_files` is used whenever `zip_release` and `filename` are set, with the asset URL built from the ref), so only a copy taken from git by hand lacks the page.

```sh
uv venv -p 3.14 && uv pip install -r tests/requirements/ha-2026.9.txt ruff==0.16.9
pytest && ruff check . && ruff format --check .
python scripts/panel_emulator.py <panel-id> --render-harness <LumiLang engine checkout>/lumilang/render_harness/build/render_harness
```
`scripts/lumilang_theme.py --check` (CI) holds `frontend/src/vendor/lumilang-theme` to lumilang-tools' pinned commit; `--from <lumilang-tools checkout> --commit <sha>` refreshes it and the pin, then `node scripts/custom_theme_cases.mjs > tests/fixtures/custom_themes.json`.
The integration ships the panel renderer, the `ha` and `std` libraries and `write-out.js` (lumilang-tools' write-out of a document for a panel) in `custom_components/lumilang/vendor`, so the editor draws offline. `scripts/lumilang_build.sh FIRMWARE OUT` builds them from the panel firmware commit `deps/lumilang.json` names; `scripts/vp_pin_check.py OUT` and `scripts/lib_pin_check.py OUT` (CI) fail unless the shipped copies are that build (`--refresh OUT` copies a new build in after a pin move).
`scripts/panel_emulator.py` acts as a panel (announce, last will, report, patches, taps on stdin).
`scripts/local_e2e.py prove` runs a real Home Assistant and the panel emulator (or, with `--firmware`, the firmware's esp32c3 image under QEMU) through first setup, an install link, a tap and both restarts.
`scripts/lan_e2e.py --panel EXE` pairs the firmware's own panel code (`python3 plugin/host/live_panel.py --out EXE` in a firmware checkout) with real Home Assistants: over HTTP, a pinned and a public certificate, on a real Mosquitto, and beside hostile clients.
`scripts/versions_e2e.sh integration` runs this checkout with the last released panel firmware, and `scripts/versions_e2e.sh firmware FOLDER` a firmware checkout with the last released integration: pairing, a screen, a tap, a value, restarts and an update of one side. It needs a C compiler and uv.

Translations follow LumiLang's translation contract: English sources are `strings.json` (then `python scripts/i18n.py en` writes `translations/en.json`), `frontend/src/i18n/en.json` (ICU MessageFormat) and the virtual panel's `frontend/text.json`; code holds keys, errors are raised by key (`messages.py`). `i18n/` holds the glossary, translator notes and per-language review sidecars. `ANTHROPIC_API_KEY=… python scripts/translate.py de` fills missing or stale entries with Claude (`review: machine` until a person sets `reviewed`); `tests/test_i18n.py` checks parity, ICU, glossary, staleness and the hardcoded-string ratchet (`i18n/hardcoded_baseline.json`), `node frontend/perf/pseudo.mjs` the en-XA screens.
Errors and repairs follow LumiLang's `lumilang-tools/MESSAGES.md`; `tests/test_messages.py` holds `strings.json` to it, exceptions in `tests/message_exceptions.json` with a reason.
`tests/fixtures/xml_pairs.json.gz` holds LumiLang's documents as `lumilangxml.js` spells them in XML;
regenerate with `node scripts/xml_pairs.mjs <LumiLang engine checkout> | gzip -9n > tests/fixtures/xml_pairs.json.gz`.

## End-to-end tests

`scripts/from-zero.sh [pytest args]` is a stranger's first day (HA-106, `tests/from_zero`): the newest Home Assistant with
nothing in it, everything through its pages in a browser, the built zip installed by the README's own commands, and
`scripts/panel_emulator.py` as a panel on another address. It prints each fault still open as `KNOWN FAULT`. Without docker,
`E2E_BACKEND=native HASS_BIN=<venv>/bin/hass` runs it on this machine, on port 8123.

`scripts/usability.py` runs the usability scenarios a machine can judge, against this checkout or a published release, and prints the chain from requirement to result: [tests/usability](../tests/usability/README.md).

`scripts/e2e.sh [HA version...] [-- pytest args]` starts mosquitto and a pinned HA (every version in
`harness/stack.py`'s `HA_IMAGES` by default), onboards it headlessly, seeds `harness/config/`, and
runs `tests/e2e/`: `scripts/panel_emulator.py` announces, HA discovers it, and taps change HA's state.
`harness/config/custom_components/e2e_agent` is a stub conversation agent that calls the tools its message names;
with `E2E_LUMILANG_MCP=<url>/mcp` the render test also runs against a real LumiLang MCP server.
`harness/config/custom_components/fake_camera` gives `camera.fake_<name>` per line of `configuration.yaml`'s
`fake_camera:` list (still, changing, sizes, slow, flaky, unavailable, and generated scenes from its
`draw_scenes.py`); `fake_camera.set` changes one's scenario at runtime.
```sh
pip install -r harness/requirements.txt && scripts/e2e.sh 2026.9.4    # docker: no HA or token of your own
python harness/stack.py serve                                          # the same stack, kept up until Ctrl-C
```
Without docker, `E2E_BACKEND=native HASS_BIN=<venv>/bin/hass` runs `hass` (exactly that version) and
`mosquitto` directly; HA installs its integrations' requirements into that venv on the first start.
`tests/e2e/test_virtual_panel.py` runs the step 3-5 tests again against the browser panel in one headless Chrome
(`$E2E_CHROME`, else the system Chrome; natively, the venv also needs `home-assistant-frontend`).

### Store story on a stub stack
`scripts/store-e2e.sh [HA version]` plays the store user story (find, adopt with ports, install pinned, update, edit,
share private and unlisted, approve, open a share link, re-map, remove, unlink) on a stack of its own and tears it
down: `harness/hub.py` starts LumiLang's cloud server, which is not public (`FFA_DIR`,
its checkout, or `FFA_REF=<ref>` to clone it) with `IDP=stub` on a fresh,
migrated Postgres, random secrets and `STORE_CHANNEL=dev`; `harness/stack.py` starts HA natively with this checkout
installed by `scripts/install_into_config.sh`, its store and cloud addresses set to that hub only. The personas sign
in through the hub's stub form (any name and email; the hub refuses `IDP=stub` with `NODE_ENV=production`): Anna
(HA's linked account), Ben (author of the design with ports), Olive (`DEV_OFFICIAL_OWNER`, the listed designs); all
three are in `STORE_OPEN_ACCOUNTS` and approve their own releases on the store website. Results land in
`out/store-e2e/<time>/`: `results.md` (one row per step, the live run of 2026-10-13 beside it), `shots/`, `run.log`,
`ha.log`, `hub.log`. It needs `HASS_BIN` (a venv's `hass` at that version with `home-assistant-frontend` and
`harness/requirements.txt`; `E2E_PYTHON` is the Python that has them), `mosquitto`, PostgreSQL (`initdb` from
`PG_BIN`, else `/usr/lib/postgresql/*/bin`), node 24 (`NODE_BIN`) and Playwright's Chromium (or `E2E_CHROME`).
`.github/workflows/store-e2e.yml` runs it every night and by hand (`workflow_dispatch`,
the secret `LUMILANG_READ_TOKEN` of the environment `ci`); it is not a required check. Its public log shows each step's
verdict only and it uploads nothing, since the private server's output must not be published: run it locally to read a
failure.
```sh
FFA_DIR=path/to/cloud-server HASS_BIN=/opt/ha/bin/hass E2E_PYTHON=/opt/ha/bin/python scripts/store-e2e.sh 2026.9.4
```
`tests/store_e2e/staging_smoke.py` is the one check against the real identity provider: a staging sign-in and
one device link at a hub that uses it (`E2E_STAGING=1 STAGING_HUB=https://… STAGING_EMAIL=… STAGING_PASSWORD=…`).
Nothing runs it automatically; it needs a staging user with a password.
