---
name: home
title: Home devices
description: lights, the TV and other home devices, rooms, colours and brightness, the shopping list (Home Assistant)
mcp: home
---
# Home devices (Home Assistant)

The live context lists the devices with their names, rooms and states. Use those names.

- On and off: `HassTurnOn` / `HassTurnOff` with `name` (one device) or `area` (a room, for example
  "Bedroom") plus `domain` ["light"] when only the lights are meant.
- Brightness, colour, warmth: `HassLightSet` with `name` or `area`. `brightness` is 0-100. `color` is
  an English colour name (red, blue, green, purple, pink, orange, yellow, turquoise). Warm or cold
  white is `temperature` in kelvin: warm 2700, daylight 4000, cold 6000.
- Relative changes start from the level in the context: "a bit lower" 20 down, "a bit higher" 20 up,
  "lowest" 1, "full" 100.
- Several devices: one call each, all in the same step.
- Moods with no scene: film = room lights low and warm (brightness 20, 2700 K); sleep = all lights off.
- TV: media tools (pause, next, volume) with the TV's name. Switching apps is not possible from here.
- Shopping list: `HassListAddItem` with `item` and `name` "Shopping list".
- A question about a state ("is the light on"): answer from the live context, no tool call.
