# HA-6 — Demo devices let a person design and try a screen without owning the devices

## need

People may experiment when they do not have enough devices. Someone deciding whether to buy a panel, or planning a room they
have not fitted yet, has no entities to bind.

## accepts

- a catalogue of simulated devices, one per tile kind (at least light with brightness and colour, switch, climate, cover, media player, lock, sensor, weather, scene and script), typed like real entities (HA-5) and behaving realistically in Try it
- a demo binding is marked on the tile and in the inspector, and "Replace with..." offers only real entities that fit, keeping size, name and actions
- a design with demo bindings saves and deploys, with a warning (HA-13)
