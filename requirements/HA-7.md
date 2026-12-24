# HA-7 — A screen is composed from a layout template filled with widgets

## need

People must be able to compose views from existing layouts using widgets. Grid tiles cover a room of devices; a room overview, a media
screen or a thermostat screen wants a different arrangement without free
positioning.

## accepts

- a page picks a layout template (at least grid, hero plus grid, list, carousel) and its slots are filled with widgets by drag, click or the slot's picker
- switching a page's template keeps every widget, in order, reflowed into the new slots
- the template reflows onto every product board, and the canvas equals the compile for each
