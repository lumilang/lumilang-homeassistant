# Example screens

[Back to the README](../../README.md)

Five screens to start from. Copy a file to `/config/lumilang/screens/`, replace the entity ids with yours, and choose it
in the panel's *Active screen* list ([screen files](../automations.md#screen-files)). The pictures show a 7-inch panel
with a made-up home; a smaller panel shows the same tiles on more pages.

## Living room wall

Heating, music with its volume, the week's weather, the ceiling light, two scenes, a lamp and the blind.
[living-room-wall.yaml](living-room-wall.yaml)

![Heating set to 21.5 degrees, a player with keys and a volume bar, a week of weather, a light at 71 %, two scenes, a lamp and a blind.](../images/screens/living-room-wall.png)

## Front door

The porch camera, the lock, the door, who is home and the alarm with its keys. Unlocking and arming the alarm
[ask first](../tiles.md#what-asks-before-it-acts).
[front-door.yaml](front-door.yaml)

![A porch camera picture, a locked front door, a closed door, two people and an alarm with Home, Away and Disarm keys.](../images/screens/front-door.png)

## Morning

The weather, the day's appointments, the shopping list and the way to work. Tap an item to tick it off.
[morning.yaml](morning.yaml)

![A week of weather, five appointments, a shopping list with five items, the next tram and the travel time.](../images/screens/morning.png)

## Energy

The home's power now; swipe for today's energy, the price of electricity and the washer. The first two tiles read Home
Assistant's Energy dashboard, so there is nothing to set up for them.
[energy.yaml](energy.yaml)

![Power flowing from the grid and solar panels to the house, the heat pump and the washer.](../images/screens/energy.png)

![Today's energy, the price of electricity over 24 hours and the washer's power.](../images/screens/energy-today.png)

## Climate

Two thermostats, the CO2 over the last 24 hours, the ceiling fan and the humidity.
[climate.yaml](climate.yaml)

![Two thermostats, a CO2 chart, a fan with a speed bar and the humidity.](../images/screens/climate.png)
