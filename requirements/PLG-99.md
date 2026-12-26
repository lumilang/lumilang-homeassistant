# PLG-99 — A camera simulator gives every test a deterministic camera it can size, slow, break and re-token, and never ships

## need

A dummy plugin is needed that simulates cameras, for testing only. Today a camera test is assembled by hand: the validation of
2026-09-30 needed 18 local_file entities, two generic stills, an MJPEG
origin, an MPEG-TS origin, a libturbojpeg extraction and a 10-minute wait to
see one token rotate (Home Assistant rotates `access_token` every 5 minutes).
lumilang-ha/tests/test_camera_feed.py mocks the snapshot call and so cannot see
a real view, a content type, a rotation or a cold stream. Home Assistant's own
demo cameras are 3 fixed pictures with no failure and no size.

## accepts

- a simulator adds dummy camera entities to a Home Assistant (a custom component beside the lumilang one) and a plain HTTP origin that serves the same frames as a snapshot URL and an MJPEG stream, so PLG-97's entity and webcam forms are both testable
- frames are deterministic: frame N of a camera is a pure function of its id, seed and N, so two runs give byte-identical bodies and the same SHA-256, and a frame draws its own N and id so a pixel diff or a panel screenshot shows which frame it is
- size, format, rate, failure and token rotation are set per camera while it runs, by a service call and the origin's control URL, without a restart: width and height (1x1 to 400 MP), body bytes (padded), format (baseline, progressive, grayscale and CMYK JPEG, PNG, RGBA PNG, WebP, GIF, EXIF-rotated, and BMP as one that is refused, HA-111)
- frames per second from still to 30 and the token interval from 5 minutes down to 1 s are set the same way
- failures cover every reason PLG-98 lists and each has a scenario: timeout, 500, truncated, garbage, wrong content type, decompression bomb, camera unavailable, stream not ready, source that dies after a good frame
- the token interval reaches the entity's `access_token`, so a rotation and PLG-95's link rotation are seen in seconds, not minutes (today 300 s, measured)
- a test-only guarantee: the simulator is in no composed set, no release archive of the lumilang integration and no shipped panel image, and a release check fails if its domain, its files or its origin appear in one (`reqtrace check` traces it to a test tree)
- the simulator is itself under test: two runs give identical frames, and each control changes only what it names (a test sets one control at a time and diffs the result)
- proved on: host (determinism and control tests in lumilang-ha/tests, the release-absence check); e2e fake Home Assistant (lumilang-ha/harness replaces its hand-made camera fixtures with the simulator and gains every scenario above); lab Home Assistant plus the QEMU panel (the same scenarios with `espsim shot`); glass: none, it is a test tool

## note

The scratch harness of the 2026-09-30 validation (a webcam origin serving
stills, MJPEG and paced MPEG-TS, and a probe service around
`camera_feed.async_bind`) is the seed of this, not a substitute for it.
