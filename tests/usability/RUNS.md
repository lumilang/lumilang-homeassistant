# Usability runs and what they found

"Now" is the state on main at `76dbb18` (2026-12-28). "Test" means a browser test of `tests/e2e/test_usability.py` saw
it in run 4; "not looked at" means no run has checked it since it was found.

## Run 0: hand test with a real panel (2026-12-27, released 0.4.0, informed)

A user with a real panel. Recorded in pull requests #99 and #109; the steps were reproduced in a test Home Assistant.

| Found | Requirement | Now |
|---|---|---|
| The home did not list every panel | HA-55 | fixed (#99); test S1 sees an added panel, pending ones not looked at |
| Choosing a screen did not say what each choice was, and closed without effect for a panel with no room | HA-121 | fixed (#99); test E9 sees the contents; the room picker not looked at |
| The clock of a bedside display could not be selected or removed | HA-122, HA-143 | fixed (#99, #109); test S9 on a grid layout, bedside not looked at |

## Run 1: walk through the app and the editor (2026-12-27, 0.4.0 and the branch of #99, informed)

Test Home Assistant 2026.9.4, German, headless Chrome, demo devices, plus a second walk at `f14e5e6`. Not fresh eyes:
the tester knew the product.

| Found | Requirement | Now |
|---|---|---|
| Removing the clock leaves the time at the top | HA-143 | fixed (#109); test S9 |
| Clock and energy widgets offer device actions | HA-132 | fixed (#109); test S12 (clock only) |
| "Room" in the editor and a panel's room cannot be told apart | HA-152 | fixed: the editor says *Room for new devices*, choices name the panel's room; test E5 |
| A seeded display named like the browser panel | HA-55 | name changed to "Clock (sample)"; not looked at |
| The Panels page opens on an empty waiting section | HA-134 | fixed; test E1 |
| A screen sent to a closed browser panel is not explained | HA-135 | fixed; test E2 |
| The offer to restore unsaved changes does not say what differs | HA-136 | fixed; test E3 |
| A bedside display shows no place for the next key | HA-3 | not looked at (E6) |
| Each size button carries its own long reason | HA-137 | fixed; test E4 |
| A panel's settings are split between two places | HA-153 | **open** (E7) |
| A screen file is not shown on the home, its panel listed as without a display | HA-82, HA-145 | fixed (#114); test E8 |
| "+" lists every entity and offers no widgets | HA-132 | widgets offered (#109, held by the frontend tests); the order of the list not looked at |
| A closed browser panel's live view reads "Offline since ?" | HA-144 | not looked at (E10) |

One further finding, a console line a restart alone removes from a panel's screen, belongs to the firmware.

## Run 2: fresh eyes (2026-12-27, `ca2307c`, #109)

An AI agent that acted only on screenshots, in a test Home Assistant 2026.9.4 with demo devices and a browser panel.
It was not wholly uninformed: the scenario list it wrote first quotes requirements, which name some buttons, and it read
drop-down lists with a helper. No real panel, AI or store. Close and the minus button were not pressed.

| Scenario | Run 2 | Fault | Requirement | Now |
|---|---|---|---|---|
| S1 | pass | | HA-55 | pass (test) |
| S2 | difficult | Import from file refused a screen file | HA-145 | fixed (#112); test |
| S3 | fail | a lamp's level read 1 %, a target temperature "heat" | HA-145 | fixed (#111); test. A new fault nearby: S20 |
| S4 | difficult | button lists left out lights, switches and locks; a slider sent 50 of 255 from half-way | HA-145 | fixed (#111); test for the lists and a tap, the slider by the integration's tests |
| S5 | fail | unconnected parts looked normal | HA-145, HA-144 | fixed (#112); test. A value nothing fills still reads as a bare unit, dimmed |
| S6 | pass | | HA-145, HA-116 | pass (test) |
| S7 | difficult | few devices offered when changing a button | HA-145 | fixed (#111); test |
| S8 | own display pass, imported not possible | no way to add a device to an imported screen | HA-3, HA-150 | own: pass (test). Imported: **open** (S8i) |
| S9 | own display pass, imported not possible | no way to remove its clock | HA-143, HA-150 | own: pass (test). Imported: **open** (S9i) |
| S10 | difficult | the new-display steps offered board models, not the run's browser panel | HA-57, HA-154 | a panel that is no browser tab is offered first (`tests/e2e/test_add_display.py`); a browser panel still is not (**open**, E12, read in the code) |
| S11 | fail | a swipe did not turn the browser panel's page | HA-60 | fixed (#112); test |
| S12 | pass | | HA-132 | pass (test) |
| S13 | pass | the notice was clipped | HA-34, HA-144 | taps run nothing (test); the clipping not looked at |
| S14 | pass | the earlier screen came back light, not dark | HA-121, HA-114 | not looked at |
| S15 | pass on a new display, imported not tested | Unlock offered only after the lock was also chosen as a value | HA-103, HA-145 | fixed (#111); test on an imported screen |
| S16 | difficult | an imported screen showed a bare "°C" for an unavailable device | HA-11 | fixed; test |
| S17 | not completed | the filter box vanished on the first letter and further typing opened Home Assistant's command window | HA-151, HA-145 | fixed (#111); test by touch, no keyboard |
| S18 | pass | | HA-121 | pass (test) |
| S19 | not tested | | HA-117 | not run |

Other faults of this run: "Show" gave no confirmation and the preview did not follow the devices (HA-145: fixed, #111 and
#112, held by the frontend tests); raw verb names, a camera suggested for a temperature and "connected by themselves"
after choosing by hand (HA-145: fixed, #111; the verb still stands in small type beside each button's name).

## Run 3: replay after the fixes (2026-12-27, the heads of #111 and #112, informed)

The agent that made the fixes repeated the failed scenarios by screen. **Not fresh eyes.** S2, S3, S4, S5, S11 and S15
passed; S17 in part (no full phone walk, no keyboard); S16 still failed; S8 and S9 on imported screens were not worked
on; S7, S10, S13 and S19 were not repeated. It also saw the heating value's suggestions lead with outdoor sensors
(HA-145; not looked at since).

## Run 4: the browser tests (2026-12-28, `76dbb18`, automated)

The browser tests against the source tree, Home Assistant 2026.9.4 with the made-up devices of `harness/config/`. No person looked at the
screens. Passed: S1 to S9, S11 to S13, S15, S17, S18, E8, E9; S10 by `test_add_display.py`. Failed: S16, S20, E1 to E4.

New in this run:

| Found | Requirement | Steps |
|---|---|---|
| S20: a value saved unfitted, so a lamp at half reads 1 % | HA-145 | In Connect a screen, choose the lamp and press Allow and show at once, before the sheet has answered |

S20 is fixed since: the save fits a pick as the sheet's answer does (test).

## Run 5: the released 0.4.2 (2026-12-28, automated; `R5` in `results.yml`)

`python3 scripts/usability.py run --release v0.4.2 --record` from a fresh clone in a throwaway Linux lab without Docker.
The published `lumilang.zip` (sha256 starting `c5f9ded14cb5`, commit `0467cc8`) was checked against its published sum.

- From an empty Home Assistant 2026.12.3, installed by the README's commands: 11 tests passed, 1 known fault (a second
  board behind an install link is refused, #33). S0 and S0d passed.
- Browser scenarios on a fresh Home Assistant 2026.9.4 with made-up devices, the zip unpacked by the install script; the
  Panels page named `v0.4.2`: 19 tests passed, 6 expected failures.
- Passed: S0, S0b, S0d, S1 to S13 (the automated ones), S15, S17, S18, E8, E9.
- Failed: S16, S20, E1, E2, E3, E4, as in run 4.

Not run: every fresh-eyes scenario (S0c, S8i, S9i, S14, S17k, S19, E5, E6, E7, E10, E11, E12); no new tester was started. No
real panel, phone, on-screen keyboard, Marketplace or HACS install, or AI. Home Assistant 2026.2 was not run against the
release (CI runs the source tree on it).

Friction met following the method from a clean clone: a Debian `mosquitto` could not read the harness's config under
`/tmp` until a copy of the binary stood earlier on `PATH`; a run whose setup failed looked like six expected failures,
which is why `run` now records nothing from such a run.

## Run 6: editing an imported screen (2026-12-28, the branch adding HA-150's editor, informed, automated)

`scripts/usability.py`, Home Assistant 2026.9.4. S8i and S9i pass as browser tests: from the panel's row, Edit, one
device added (it shows and switches it), the clock removed and put back. The maker looked at the pictures; **not fresh
eyes**, so whether a person finds Edit, and reads the parts list right, is not tested. Seen: the preview draws the time
of a screen's own clock as ":" (the Connect sheet's preview did too: the test screen did not declare the time in `globals`, which it now does).

## Run 7: the room labels (2026-12-28, automated, source tree; `R7` in `results.yml`)

`tests/e2e/test_usability.py` on the source with the change for HA-152, Home Assistant 2026.9.4, a throwaway Linux lab
without Docker: 20 tests passed, 6 expected failures. E5 passed for the first time: the editor's field reads *Room for
new devices*, and the panel's status line and *Change design* name the panel's own room.

Not run: the fresh-eyes scenarios, `test_add_display.py`, the from-empty install and the release zip. A test reads the
words; whether a person tells the two rooms apart by them was not tried with a new tester.

## Run 8: the scenarios left open (2026-12-28, main with pull request 135, informed; `R8` in `results.yml`)

By screen in a headless Chrome, Home Assistant 2026.9.4, an emulated 800×480 panel and a browser panel. The tester had
read the code: **not fresh eyes**. S19 was taken only as far as it goes without an AI, so that nothing is spent.

- S14 passed by picking the first screen again; the panel showed it exactly as before. The light colours of run 2: a
  panel without a design is dark, while every new design is saved with the theme of the user's Home Assistant (light
  here), so picking a design turns the panel light. There is still no one-press Back.
- S19: with no assistant set up, *Create your own with AI* says so, offers a temporary link and keeps the display.
  No screen from a sentence was tried.
- E7 passed: *Device settings* holds brightness, the screen and, behind the pencil, name and room. A browser panel has no
  brightness.
- E10 passed: "Offline since" with a time. E11 passed: the seeded display reads *Clock (sample)*, "Not on a panel yet".

| Found | Requirement | Steps |
|---|---|---|
| E6: nothing shows where the next key goes; a fourth key lands on a second screen while the first stays in view | HA-3 | Add a display from *Bedside*, then *Add a device* twice |
| The editor's *Layout* reads *Grid, in pages* for a bedside page, and its outlines cross the clock | HA-3 | The same display in the editor |
| A new display for an added 800×480 panel is named `3.6″ screen`, the size of another glass: the panel's own size is not in the board list, so the name is taken from the 480×320 default | HA-56 | *Add a display*, keep the pre-picked panel |
