# HA-4 — Widgets are reordered by drag and drop, within and across pages, by pointer, touch and keyboard

## need

People must be able to re-order widgets by drag and drop, and the simulator supports drag and drop with hover highlights on drop slots. Placement is order
(lumilang-ha docs/ux/editor.md), so reordering is the main layout
operation, and it has to work on a phone in the HA companion app as well as
with a mouse.

## accepts

- a widget moves to any place in its page's order, and to another page, by mouse drag, by touch long-press (400 ms) and drag, and by keyboard (arrows move one place or one row); each is one undo step
- after every move the canvas equals what the compiler produces for the target board: the same order, sizes and page split (a test compiles the saved design and compares tile positions)
- the scroll position and selection survive the move (HA-2)
- drag and drop happens on the panel's rendered glass: hovering a widget highlights it, and while a widget or palette item is dragged every valid drop slot (the insertion points, the free "+" slots and the trailing page of HA-3) is highlighted and the one under the pointer emphasised, while a slot it cannot go in is not highlighted
- the highlights are the editor's, drawn at frame rate (HA-1), and an e2e test drops on a highlighted slot and finds the widget there

