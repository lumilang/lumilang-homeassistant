# HA-8 — A widget is composed from library components and declares typed inputs; reusing it asks only for those inputs

## need

People must be able to compose widgets using components. A widget
nobody can build without writing LumiLang by hand limits the editor to the tiles
it ships; a composed widget that makes every reuser rewire its parts brings
miswiring back (HA-5).

## accepts

- a widget is built from components of the pinned `ha` library, each component input bound to one of the widget's declared inputs (e.g. "one light, optionally one temperature sensor") or to a typed source
- a saved widget appears in the palette; adding it asks only for its declared inputs, filtered by type, and the editor wires the parts
- a composed widget with an unwired part saves with a warning (HA-12), never refused
