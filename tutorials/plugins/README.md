# Your own plugin

A plugin gives Aurora new tools.
- **What you write:** one folder with two files, `plugin.json` (who it is) and `server.py` (its tools).
- **What `server.py` uses:** a tool is a Python function with a decorator. The kit, `aurora_plugin`, is already
  on the path when Aurora starts your plugin.

Aurora ships its core and the services it recommends (speech, voice, memory, web search). Everything else is a
plugin that a home adds if it wants it. The ones we made are in [`store/`](../../store), for example mail.

What is in this folder:
- [hello](hello/): an example that greets people and counts words. Copy it to start your own.
- [try.py](try.py): runs a plugin on your computer, without a hub.

The full reference is [docs/PLUGINS.md](../../docs/PLUGINS.md): every field and the protocol. The PC's
additions are in [pc/PLUGINS.md](../../pc/PLUGINS.md).

---

## What a plugin is

A plugin is a folder:

```
hello/
  plugin.json             who it is, how to start it, its settings (the settings window is drawn from it)
  server.py               its tools
  skills/hello/SKILL.md   optional: when and how the assistant should use them
```

It is an MCP server (the [Model Context Protocol](https://modelcontextprotocol.io), the open standard Claude
Desktop, Cursor and VS Code use too) with a small manifest. `plugin.json` and the settings are Aurora's
additions; the protocol between Aurora and `server.py` is plain MCP over stdio.

**Where it runs.** On the **hub** (the Pi), a plugin does things for the whole home: mail, a web service, a
home system. On a **PC** (Aurora PC), a plugin can use that computer: windows, the screen, apps. The standard is
the same; the PC adds capabilities and privacy switches ([pc/PLUGINS.md](../../pc/PLUGINS.md)).

## How it runs

- When the hub starts, it starts each switched-on plugin's `server.py` as its own process and keeps it
  running. A tool call is one JSON line on the process's stdin; the answer is one line on its stdout. There are
  no ports and no network.
- **Code at the top of `server.py` runs once,** at start (open a connection, read the settings). Tool
  functions run at every call, in the same process, so a cache or an open connection stays between calls.
- **When the settings change,** the hub restarts the process with the new ones.
- **When you change the code,** the running process keeps the old code. Switch the plugin off and on (or
  restart the hub) to load it.
- If it crashes, the next call starts it again.
- Calls to one plugin go one at a time: a slow tool makes that plugin's other tools wait. Other plugins do
  not wait.
- An idle plugin sleeps on its stdin and uses no CPU. It needs a few tens of MB of memory.

## Write one in five steps

**1. Copy the example.**

```
cp -r tutorials/plugins/hello my-plugins/weather
```

**2. Fill in `plugin.json`.**

```json
{
  "id": "weather",
  "name": "Weather",
  "version": "0.1.0",
  "runs_on": ["hub", "pc"],
  "summary": "The weather anywhere",
  "description": "Current weather and the forecast for a city.",
  "server": {"command": "python", "args": ["server.py"]},
  "expose": "always",
  "settings": {"type": "object", "properties": {
    "units": {"type": "string", "title": "Units", "enum": ["metric", "imperial"], "default": "metric"}
  }}
}
```

- `id`: lower-case letters and digits only. It must be unique.
- `runs_on`: where it can run. A weather plugin needs only the internet, so both the hub and a PC. One that drives a program on the computer is `["pc"]`; one that needs the hub's own modules is `["hub"]`. Aurora refuses to install a plugin where it cannot run.
- `summary`: shown to the user. `description`: for the assistant, English is fine.

**3. Write the tools in `server.py`.**

```python
import json, urllib.parse, urllib.request
from aurora_plugin import Plugin

p = Plugin()
UNITS = p.settings.get("units", "metric")

@p.tool("The current weather in a city.",
        {"city": {"type": "string", "description": "the city, e.g. Ankara"}}, required=["city"])
def weather(city):
    q = urllib.parse.quote(city)
    geo = json.load(urllib.request.urlopen(f"https://geocoding-api.open-meteo.com/v1/search?name={q}&count=1"))
    place = geo["results"][0]
    unit = "&temperature_unit=fahrenheit" if UNITS == "imperial" else ""
    now = json.load(urllib.request.urlopen(
        f"https://api.open-meteo.com/v1/forecast?latitude={place['latitude']}&longitude={place['longitude']}&current=temperature_2m{unit}"))
    return {"city": place["name"], "temperature": now["current"]["temperature_2m"]}

p.run()
```

- The **description** is what the assistant reads to choose the tool. Say plainly what it does and when.
- **Parameters** are JSON Schema.
- **Return** a dict or a list (the assistant gets it as JSON and words the answer) or a string. Return
  `{"say": "..."}` to have that sentence spoken as it is ("Lights off."). An exception becomes an error result.
- **Never `print()`:** stdout is the protocol. Log with `print(..., file=sys.stderr)`; the hub writes it to
  its log.
- The plugin runs with the hub's Python: the standard library and what the hub has installed.

**4. Try it on your computer,** without a hub:

```
python tutorials/plugins/try.py my-plugins/weather
python tutorials/plugins/try.py my-plugins/weather weather '{"city": "Ankara"}'
python tutorials/plugins/try.py my-plugins/weather weather '{"city": "Ankara"}' --settings '{"units": "imperial"}'
```

It starts the plugin as the hub does, lists its tools, calls one and shows the result and anything it wrote
to stderr.

**5. Install it on the hub.** In Settings › Plugins › Add:

- **Zip file:** zip the folder and drop it.
- **GitHub:** a repository with `plugin.json` at its top, or one folder of it:
  `https://github.com/<user>/<repo>/tree/main/weather`.
- **New plugin:** makes a starting folder on the hub, in `/state/plugins/<id>`, to edit there.

A plugin you add arrives **switched off**, because it is someone's code running on the hub. Turn it on under
Plugins, then fill in its Settings. Installing a folder again over the old one keeps its settings; it is
switched off again.

## Settings: from `plugin.json` to the window

<p align="center"><img src="../../docs/images/pc-plugins.webp" alt="Aurora PC’s Plugins page: built-in plugins and your own" width="80%"></p>

You describe the settings; the hub draws the Settings window from the description. When the user saves them,
the plugin is restarted with them in `p.settings`.

| In `settings.properties` | In the window | In `p.settings` |
|---|---|---|
| `{"type": "string"}` | a text field | `"text"` |
| `{"type": "string", "format": "password"}` | a password field; the page never gets the saved value back, and left empty it keeps the saved one | `"the password"` |
| `{"type": "string", "enum": ["a", "b"]}` | a dropdown | `"a"` |
| `{"type": "integer"}` / `{"type": "number"}` | a number with − and + | `3` |
| `{"type": "boolean"}` | a checkbox | `true` |
| `{"type": "array", "items": {"type": "object", "properties": {...}}, "add_title": "Add account"}` | rows with an "Add account" button, each row the fields of `items` (passwords too) | `[{"address": "...", "password": "..."}]` |

- `title` is the label and `default` the first value; `p.settings` always has the defaults filled in.
- Saved settings live on the hub in `/state/plugins.json` (readable only by the hub), not in the plugin's
  folder. Updating the plugin keeps them; removing it deletes them.
- On the hub, a list of plain strings is not drawn yet. Use a list of objects with one field.

## Telling the assistant how to use it

- `"expose": "always"`: the tools are offered in every request. This is fine for a few small tools.
- `"expose": "skill"`: the tools are offered only when the plugin's skill fits the conversation. Use it for
  many or rarely needed tools; mail does this. The skill is `skills/<name>/SKILL.md`:

  ```markdown
  ---
  name: weather
  title: Weather
  description: the weather and the forecast for a city
  mcp: weather
  ---
  - "What's the weather in X": call `weather` with the city; answer in one sentence.
  ```

  `description` is what the assistant matches the conversation against. The text below the header is how to
  use the tools.
- `"context": true` with `p.context = lambda: "..."`: a line the assistant always knows ("2 unread
  important mails"). Keep it short; it goes into every request.
- `"slow": ["tool"]`: tools that take seconds; the assistant says "On it" first.
- `"features"`: the tools in groups with examples, as cards on the home screen's Capabilities page.
- **Confirmation:** for something that must not run on a misheard word, answer
  `{"needs_confirmation": true, "say": "Delete all 40?"}` when the call has no `"confirmed": true`. Aurora
  asks the user and, on yes, calls again with `"confirmed": true`.

## Editing an installed plugin

- **To try a change quickly,** edit it on the hub: `~/aurora/state/plugins/<id>/` on the Pi (owned by root:
  use `sudo`). Then switch the plugin off and on in Settings › Plugins.
- **To keep a change,** edit it in your own copy (this repository, or your own) and install it again from a zip
  or GitHub. The settings stay.
