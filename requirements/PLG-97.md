# PLG-97 — A person binds an HA camera or a webcam that is no entity to an image widget from the editor, and sees a frame or the reason there is none

## need

Home Assistant needs a camera feature: a plugin that selects webcams and renders them in image or webcam widgets. PLG-95 builds the link that carries a frame to the panel and bindings.py binds `camera.<id>`; nothing says how a person chooses the camera, and a webcam that is not a Home Assistant entity (a plain snapshot URL or an MJPEG URL) has no path at all. Validated 2026-09-30 against Home Assistant 2026.9.4 (MEA-1: x86_64, 16 cores, Pillow 12.3.0, Python 3.14): Home Assistant exposes a frame for every camera entity kind tried (demo, local_file, generic still, generic MJPEG, generic stream-only), so choosing an entity works. What it does not give is a webcam without an entity: the person must first add a generic or MJPEG camera under Settings > Devices, outside our editor.

## accepts

- the editor's entity picker lists every camera entity Home Assistant holds, each with its state and whether it can stream, and binds by registry unique id (HA-5) so a rename keeps the binding
- an image or webcam widget accepts a camera and only a camera, and a camera dropped on a widget of another type is refused with the reason (HA-5's typing)
- a webcam that is not an entity is added from the same picker by a URL of a still (http, https) or of an MJPEG stream, tried once before it is saved: the editor shows the first frame, or the named reason from PLG-98, and a webcam never tried does not save
- a webcam URL is fetched only by Home Assistant, only the URL the person entered and never one a redirect names on another host
- it and any credential in it stay on the Home Assistant side: neither is in a document, a retained state, `up/lumilang/report` or a diagnostics download (SEC-1, SEC-2; a test greps all four for the credential)
- a bound camera or webcam reaches the panel by PLG-95's link and no other route, in the box of the widget it fills rather than the glass, and a binding the person deletes revokes its link on the next rotation (410, then 404 as PLG-95 records)
- from the pick to the first frame on the editor's virtual panel takes at most 5 s for a warm camera and at most 15 s for a stream-only one (targets); `benchmarks/` records the whole path under MEA-1 before the target is kept or moved
- every camera Home Assistant offers is drawable or refused with a reason: a camera entity that has no still and no working stream is listed as such in the picker, never bound and left blank
- proved on: host (picker listing, typing, credential grep, unit tests in lumilang-ha/tests); e2e fake Home Assistant (lumilang-ha/harness with PLG-99's cameras: pick, bind, link, frame, the webcam form); lab Home Assistant plus the QEMU panel (`espsim shot` shows the frame in the widget); glass: none yet

## note

The plugin is the lumilang integration's camera source (camera_feed.py,
bindings.py) plus the editor's picker; the panel side stays lumilang-remote and
PLG-95. This entry adds the choosing and the webcam that is not an entity; the
link, ETag, rotation and the panel's memory rules are PLG-95 and PLG-96 and are
not restated.
