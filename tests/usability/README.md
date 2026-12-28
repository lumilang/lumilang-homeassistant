# Usability tests of the Displays app and the editor

A usability test asks whether a person gets a thing done, not whether the code does what it says.

## The chain

```
requirement (requirements.yml) -> story (stories.yml) -> scenario (scenarios.yml)
    -> browser test, or fresh-eyes brief (FRESH_EYES.md) -> recorded result (results.yml)
```

Each link is by id. A story says who, the goal, why and what the person sees when it works; a scenario says the steps
and names its story and the requirements it proves. `RUNS.md` tells each run in words; `lounge.lumi.json` is the
made-up screen the scenarios import.

```
python3 scripts/usability.py chain    # the chain, with the latest result per requirement
python3 scripts/usability.py check    # fails on a broken link; CI runs it as tests/test_usability_scenarios.py
```

The check fails on: a story or scenario without a requirement or with a gone one; a scenario without a story; a story
without a scenario, or with a requirement none of its scenarios proves; a browser scenario without a test; a fresh-eyes
scenario the brief does not name; a result for a scenario that is gone.

A requirement's `pass` means its scenarios passed. It does not mean every line under the requirement's `accepts` was
tried: add a scenario for a line that has none.

## Method

1. **Stories and scenarios first**, from the requirements, the README and what was promised. Never how to do it in the
   interface.
2. **Two ways to run one.** What a machine can judge (a device's state, what the panel is sent, a word on the page) is a
   browser test. Whether a person finds the way, reads a label right or notices a feedback needs a fresh-eyes run: it is
   the only one that finds what nobody thought of.
3. **Judge by the effect**: the panel and the device before and after, not the button's own reaction.
4. **Test what ships.** A result counts for a release only when the published zip ran. A run against the source tree is
   recorded as that, and `chain` does not count it for a release.
5. **Record** every run in `results.yml` and tell it in `RUNS.md`: what ran, against what, each fault with a way to
   reproduce it, and what was not run.
6. **Every finding names a requirement.** Where none fits, add one to `requirements.yml`, with its story and scenario.
7. **A fault still open is a test marked `open_fault`** (a strict expected failure). The change that fixes it removes
   the mark.

## Run against what ships

```
python3 scripts/usability.py run --release v0.4.2 --record
```

It downloads that release's `lumilang.zip`, checks it against the published sha256, and runs:

- from an empty Home Assistant (`tests/from_zero`, newest pinned version): the README's own commands install the zip,
  Home Assistant restarts, a person adds the integration and a panel through its pages;
- the browser scenarios (`tests/e2e/test_usability.py`, `--ha`, default 2026.9.4): a fresh Home Assistant with the
  made-up devices of `harness/config/`, the zip unpacked by `scripts/install_into_config.sh`, a browser panel.

The tests come from this checkout; the product is the zip. Without `--release` the same runs against the checkout (CI
runs the browser tests with the other end-to-end tests). `--record` appends the results to `results.yml`.

Needs `pip install -r harness/requirements.txt`, a Chrome (`E2E_CHROME`, or the system's), and Docker or
`mosquitto`, `unzip`, `E2E_BACKEND=native`, `HASS_BIN` (the `--ha` version) and `HASS_BIN_NEWEST`. A
Debian `mosquitto` may be unable to read the harness's config under `/tmp`: put a copy of the binary earlier on `PATH`.
One run at a time: they share ports.

`python3 scripts/usability.py serve --release v0.4.2` starts that Home Assistant with the release for a fresh-eyes
tester.

## What this does not reach

No real panel (the panels are the browser tab and `scripts/panel_emulator.py`), no real phone or on-screen keyboard, no
install through the Marketplace or HACS (a GitHub sign-in), no AI. The unavailable device (S16) is set through Home
Assistant's REST API, which a real outage does not do.
