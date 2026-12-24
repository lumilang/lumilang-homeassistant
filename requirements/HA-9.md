# HA-9 — A free design mode allows unbound and decorative elements, labelled as such

## need

Bound widgets are the rule, with a free design mode as the exception. Labels,
images and spacers have a place on a panel that is a design first.

## accepts

- a per-design switch allows unbound and decorative elements (label, image, spacer, free text)
- a design in free design mode says so in the toolbar, the designs list and the deploy button's tooltip
- switching it off turns each unbound element into a warning (HA-12), not a deletion
