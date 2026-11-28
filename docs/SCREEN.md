# The home screen: panels

Anything on Aurora's home screen besides its words is a **panel**. Aurora itself, a hub plugin, an Aurora PC plugin
and an ADP device all send the same thing. A panel says **what** to show; how it looks (colours, fonts, place, size,
animation) is Aurora's. The rules are checked once, in the hub (`hub/app/panels.py`), and the pages draw what the hub
gives them (`web/apps/hud`).

## A panel

```json
{"id": "pasta", "title": "Pasta", "icon": "timer", "keep": true,
 "blocks": [{"timer": 540}, {"buttons": ["+1 min", "Pause", "Done"]}]}
```

| Field | Needed | Meaning |
|---|---|---|
| `id` | yes | the sender's own name for it (1-40 of `A-Z a-z 0-9 . _ -`); the same id again updates the panel |
| `title` | no | at most 40 characters |
| `icon` | no | one of the icon names below |
| `tone` | no | `ok`, `warn`, `bad` or `info`: a meaning, not a colour |
| `keep` | no | `true`: stays until it is removed (a timer, a recipe, a list, what is playing) |
| `pop` | no | seconds (5-120): a popup that goes by itself (the doorbell, "your parcel came") |
| `where` | no | `reply`, `side` or `full`; normally chosen from `keep` / `pop` |
| `pin` | no | `true`: kept, on the home screen's grid in the first free place from the top left ("pin it") |
| `blocks` | yes | 1 to 6 blocks, top to bottom |

Without `keep` or `pop` a panel belongs to the reply: it sits beside the words and goes a minute after the talk.

## Blocks

Each block is an object with one key, the block's kind. The short form is accepted everywhere.

| Block | Short form | Long form |
|---|---|---|
| `text` | `"The room is empty"` | `{"value", "size": "big" / "normal" / "small"}` |
| `stat` | `["November", "162 kWh", "12% less"]` | `{"label", "value", "note", "icon", "tone"}` |
| `gauge` | `["Humidity", 48, 100, "%"]` | `{"label", "value", "max", "unit", "tone"}` |
| `progress` | `0.75` | `{"value", "label", "tone"}` |
| `track` | `["Packed", "On the way", "Out for delivery", "Delivered"]` | `{"steps", "at"}` (2-6 steps) |
| `list` | `["Milk", "Bread"]`, an item with a detail line `["Router", "shipped · 1 Dec"]` | `{"items", "numbered", "done": [i], "failed": [i], "skipped": [i], "notes": [...], "current": i}` (30 items) |
| `agenda` | `[["08:00", "Meeting", "reminder 07:45"]]` | `{"items": [{"time", "text", "note"}]}` |
| `table` | `[["USD", "34.52", "34.61"]]` | `{"head", "rows"}` (8 rows, 4 columns) |
| `tiles` | `[["sun", "Morning", "11°"]]` | `{"items": [{"icon", "label", "value", "tone"}]}` (at most 8) |
| `toggles` | `[["Ceiling light", true, "light"]]` | `{"items": [{"id", "label", "on", "icon"}]}` (at most 6) |
| `status` | `["warn", "Rain after 18:00"]` | `{"tone", "text", "icon"}` |
| `message` | `["Ayşe", "Can we move tomorrow's meeting?", "14:20"]` | `{"from", "text", "time"}` |
| `media` | `"Firestarter"` | `{"title", "artist", "playing", "progress"}` |
| `chart` | `[3, 2, 4, 6]` | `{"kind": "bar" / "line", "values", "compare", "labels", "unit"}` (60 values) |
| `timer` | `540` | `{"seconds", "label"}`: the hub counts and says when it is done |
| `image` | `"data:image/jpeg;base64,..."` | `{"src", "alt"}` (JPEG, PNG or WebP, at most 2 MB) |
| `video` | `"doorbell"` | `{"camera"}`: a camera's live picture |
| `qr` | `"WIFI:T:WPA;S:Guests;P:...;;"` | `{"value", "label"}` |
| `buttons` | `["Talk", "Open", "Ignore"]` | `{"items": [{"id", "label"}]}` (at most 3; the first stands out) |

Big blocks (`image`, `video`, `chart`, `timer`, `media`, `qr`, `table`): one of each and at most two in a panel.

Icons: music, package, bolt, home, light, thermo, door, camera, calendar, mail, chat, pc, phone, check, alert, info,
sun, cloud, rain, snow, wind, drop, battery, wifi, lock, timer, cart, car, person, star, fan, plug, globe,
chip, memory, disk. An unknown name
is `info`.

## Rules

1. **Content only.** No colours, fonts, places, sizes or HTML. Unknown fields are ignored.
2. **Words, not objects.** Where text goes, an object a sender made up (`{"title": .., "text": ..}`) is shown by its
   words (title first, then the rest, joined by " · "), never as JSON; a list item object is its line and a detail
   under it. A `where` that is not one is told back.
3. **Short.** Title 40, text 280, a list item 120 characters; 12 list items, 60 chart values, 3 buttons (24
   characters each), an image of 2 MB.
4. **In the user's language.** A device knows it from ADP (`aurora.language`).
5. **One reply panel.** A new reply panel takes the old one's place. At most 3 kept panels at the side (the rest are
   in the sheet); one popup at a time, the next ones wait; `warn` and `bad` popups go first and do not wait for
   Aurora to finish speaking.
6. **Update, do not resend.** Send the same `id` again when something changes, at most once a second. A timer counts
   by itself.
7. **Buttons are words.** On Aurora's own panel a button is the user saying its label. On another sender's panel a
   button or a toggle goes back to that sender as an action.
8. **What is shown is not read back.** A panel's content never goes to the language model.
9. **The sender is named.** Aurora's panels say "Aurora"; others carry the device's or the plugin's name. Nobody can
   look like Aurora.
10. **Mistakes are told.** A block that breaks a rule is left out and the sender gets the reasons
   (`{"ok": true, "key": "...", "errors": ["blocks[2]: at most two big blocks per panel ..."]}`); the rest is shown.
11. **The user decides.** Every panel can be closed (✕ or by voice) and pinned ("Pin" keeps it at the side). A panel
   the user closed stays closed to its sender's updates (`{"ok": false, "closed": true}`) until the sender hides it
   itself, or for 10 minutes: then it may show it again.

Aurora itself uses the `screen` tool (`hub/app/builtin/core.py`): when the user asks to see something, or when a
timer, steps, a list or numbers are clearer to see than to hear. It says briefly that it is on the screen and does not
read it out, and it opens no panel for what one sentence says.

## The pages and the hub

- `GET /api/hub/live` has `panels` (long form, newest last, each with `key`, `kind`, `where`, `own`, `sender`,
  `left_s` for a popup and `left` / `running` / `done` for a timer) and `confirm` (a question waiting for yes).
  An image of more than 24 KB is not in it: its `src` is `/api/hub/panel_image?key=...&v=...`, fetched with the
  page's key; `v` changes with the picture (the pages ask for `live` four times a second).
- `POST /api/hub/panel` `{op: press | hide | pin | touch | timer, key, button, on, action, seconds}`.

## Widgets on the home screen

The home screen is a grid the user divides (4x6 for a phone, 8x5, 12x6 for a TV) and fills with widgets, like a
phone's home screen: drag to move, six sizes to choose from, a gallery to add more, a background theme (lava,
aurora, stars, mist, dusk, plain). Each screen keeps its own layout (`hub/app/home.py`, `/api/hub/home`).

| Size | Cells |
|---|---|
| `xs` | 2 x 1 (one row: a line) |
| `s` | 2 x 2 |
| `w` | 4 x 1 (a strip: its blocks side by side) |
| `m` | 4 x 2 |
| `l` | 4 x 4 |
| `xl` | 6 x 4 |

Aurora's own widgets: clock, today (schedules and what waits), jobs, devices, camera, chat. A plugin or a device adds
its own by sending a panel with `"widget": true` and, for each size it offers, the blocks it shows there:

```json
{"id": "weather", "title": "Weather", "icon": "cloud", "widget": true,
 "sizes": {"s": [0], "m": [0, 1], "l": [0, 1, 2]},
 "blocks": [{"stat": ["Now", "12°", "clear"]}, {"tiles": [["sun", "Tomorrow", "14°"], ["rain", "Fri", "11°"]]},
            {"chart": [11, 12, 14, 13, 11]}]}
```

In the one-row sizes (`xs`, `w`) the blocks stand side by side and text keeps to one line: list a few small ones
there (a title and the buttons, a tiles block).

**Content.** While editing the home screen each widget has a content button: a switch per part, and what is off is
hidden on that screen (the layout item keeps `"hide": [part ids]`). A widget names its parts with `parts`, a part
being a block or one tile of a tiles block:

```json
"parts": [{"id": "cpu", "label": "Processor", "block": 0, "item": 0}, {"id": "chart", "label": "Chart", "block": 1}]
```

Give stable ids (a tile that is not there now keeps its id): a part hidden once stays hidden when the blocks change.
Without `parts` the page offers each block, and each tile, by its place. Aurora's own widgets have their own parts
(the clock's date, finished jobs, devices that are off, ...).

A widget panel is not shown by itself: it waits in the gallery until the user places it. Send it again with the same
id to update it (at most once a second). In the plugin kit: `p.widget("weather", "Weather", blocks, sizes, parts=...)`.

## Drawn cards (Aurora's own)

For a card of things the user asks to see (a parcel on its way, a trip, a day's plan) Aurora's screen tool has
`op: "draw"`, and it is the default there: the user need not ask for it to look nice. Live or pressed things (timers,
media, toggles, buttons, a list to tick) and short notices stay plain blocks. The hub does not leave it to the
model alone: a kept or pinned `show` of such a card (only still blocks, enough words) is drawn too, from its blocks.
A card drawn before with the same data gets its picture at once; a picture whose card was closed or shown anew while
it was being drawn is dropped. The plain panel shows at
once, and a picture drawn for it (an SVG) replaces its blocks a few seconds later. Only Aurora can do this; a
plugin or a device cannot send an SVG. The picture passes gates (`hub/app/artgate.py`):

1. **Data in, a picture out.** The designer is a model call of its own, with no tools, that sees only the data
   Aurora passes (strings and numbers, addresses and mail addresses taken out), never the mail or page they came from.
2. **Rebuilt from an allow list.** Shapes, text, gradients, clip paths, filters. No scripts, events, links, images,
   foreign objects, style sheets, entities or outside resources (`url(...)` only to its own ids).
3. **Only the data's words.** Every text in the picture must be one of the data's strings (or part of one, a number,
   a sign); any other text is dropped, so a drawn card cannot say "enter your password".
4. **Shown as an image.** The screen shows it with `<img>`, where an SVG runs and loads nothing; the hub serves it
   with `Content-Security-Policy: default-src 'none'; sandbox`.

If the picture does not pass, the plain card stays. `DESIGN_MODEL` (the hub's environment) picks the designer's
model; the assistant's model otherwise.

## A script's own panel

A saved-task script (`pc/taskscripts.py`) shows a panel the same way with a `show` step and the runner fills it again
after every step: `{"do": "show", "title": "Arc Vault token", "blocks": [{"count": "accounts"}, {"items": "accounts"}]}`.
`items` is the `each` loop over that list, every item marked done ✓, failed ✗, skipped – (a `check` that was not so)
or running ▶ with a note (its time, the step that stopped it, the step running now); `count` is a bar of how many are
finished. Other blocks may use the script's `{inputs}` and `{saved}` values, never a secret one. The panel goes two
minutes after the run (`"stay": true`: when the user closes it); `{"do": "hide"}` takes it off earlier.

## Who sends

| Sender | How | Named on the panel |
|---|---|---|
| Aurora | the `screen` tool | "Aurora" |
| A hub plugin | `p.show(panel)` / `p.hide(id)` in the plugin kit (host requests `aurora/show`, `aurora/hide`); `@p.on_action` gets its presses | the plugin's name |
| An Aurora PC plugin | the same `p.show` / `p.hide` / `@p.on_action`; Aurora PC sends it over its ADP channel | "PC name · plugin" |
| An ADP device | `Device.show(panel)` / `Device.hide(id)` with the `show` scope ([adp-v1.md](adp-v1.md) §7.2); presses come to `Device.on_action` | the device's name |

A device's or plugin's panels leave the screen when it is unpaired or removed.

Coming next: cameras' live pictures for the `video` block.
