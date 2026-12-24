# HA-5 — Widget wiring is automatic and type-checked: a wrong binding cannot be made without an explicit expert override

## need

The goal is a UI that is hard to get wrong, with no accidental miswiring of widgets, automated, and experts allowed to override; a component added to a layout is always clear about what it controls, and is bound to Home Assistant. A slider on a sensor, a toggle on a script with
fields, or a tile that silently controls the wrong light is worse than no
tile: it erodes trust in every other one.

## accepts

- the person picks what (an entity, device, area, script, scene or service); the editor picks the widget and wires every part from the entity's domain, supported features and attributes
- every input of a widget and of a library component has a type (on/off-able, settable number with range, readable value with unit or device class, runnable script/scene/service, page) and the palette, the inspector and drops offer only matching things; a test tries every domain against every input type, and a mismatch can be made only through the override
- the expert override (any entity, attribute, service or template) is an explicit per-binding switch, badged on the tile and listed on the deploy button; what can still be checked (the service exists, the attribute exists, the value is numeric) keeps being checked
- every widget shows what it controls or displays: its entity's name and icon on the tile, and every binding in the inspector
- panel-provided values (time, date, page navigation) are typed sources and count as bound
- bindings follow HA's entity registry unique id, so renaming an entity keeps the binding
