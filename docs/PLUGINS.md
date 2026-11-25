# Aurora plugins (standard v1)

This is the reference: every field, what a plugin receives, and the protocol. The step-by-step guide, an
example to copy (`tutorials/plugins/hello`) and a tool to try a plugin without a hub (`tutorials/plugins/try.py`)
are in [tutorials/plugins](../tutorials/plugins). Plugins that do not come with Aurora are in [store/](../store).

A plugin is an MCP server (the [Model Context Protocol](https://modelcontextprotocol.io), over stdio) plus a
small manifest, `plugin.json`. One standard serves two places:

- **The hub** (the Pi): plugins for the whole home (mail, a web service, a home system). The hub starts the
  plugins that are switched on and offers their tools to the assistant.
- **Aurora PC**: plugins that use a computer (windows, the screen, apps). The app offers every plugin's tools
  to the hub over its ADP channel (docs/adp-v1.md), filters every result for privacy and tells the hub which PC
  it is. The PC's own extras (capabilities, privacy, agent skills) are in [pc/PLUGINS.md](../pc/PLUGINS.md),
  which ships in the app's folder.

What comes with Aurora is not a plugin: the services (speech, voice, memory, web search) and the core.

## Folder

```
<plugin id>/
  plugin.json                   the manifest (below)
  server.py                     the MCP server (any command works, see "server")
  skills/<name>/SKILL.md        optional: how the assistant should use the plugin
  agent-skills/<name>/SKILL.md  optional, PC: how a PC agent uses the app behind it
  README.md                     optional
```

| | The user's plugins | Found |
|---|---|---|
| Hub | `/state/plugins/<id>` (on the Pi: `~/aurora/state/plugins`) | at start, and at once when installed from Settings |
| PC | `%LOCALAPPDATA%\Aurora\plugins\<id>` | at start, and with "Rescan" |

## plugin.json

```json
{
  "id": "spotify",
  "name": "Spotify",
  "version": "1.0.0",
  "summary": "Play, pause and pick songs in Spotify.",
  "description": "Play, pause and pick music in the Spotify desktop app.",
  "server": {"command": "python", "args": ["server.py"]},
  "expose": "always",
  "context": true,
  "slow": ["search"],
  "icon": "plug",
  "features": [
    {"id": "play", "title": "Playing music", "tools": ["play", "pause", "search"], "examples": ["Play a song", "Pause"]}
  ],
  "settings": {
    "type": "object",
    "properties": {
      "device": {"type": "string", "title": "Device", "default": "This PC"},
      "volume_step": {"type": "integer", "title": "Volume step", "minimum": 1, "maximum": 50, "default": 10}
    }
  }
}
```

| Field | | Where |
|---|---|---|
| `id` | Lower-case letters and digits only (`[a-z][a-z0-9]*`), unique. | both |
| `runs_on` | Where it runs: `["hub"]`, `["pc"]` or both (left out: both). The hub and Aurora PC neither load nor install a plugin that is not for them, and say where it belongs. A plugin that uses the computer (its windows, a program on it) is `["pc"]`; one that uses the hub's own modules (the vault, like mail) is `["hub"]`. When the hub and a PC are on one computer and both run the same plugin, the assistant gets its tools once, the hub's. | both |
| `name`, `version` | Shown to the user. | both |
| `summary` | One line for the user. | both |
| `description` | What the plugin is for, for the assistant (English is fine). | both |
| `server` | `command` and `args`, run in the plugin folder. `"python"` means the host's own Python, which has the SDK (`aurora_plugin`) on its path. Any other MCP stdio server works, e.g. `{"command": "uvx", "args": ["some-mcp-server"]}`. Or `url` (and `headers`) for an MCP server already running on the network (streamable HTTP). | both |
| `expose` | `always`: the tools are in every request. `skill`: only when one of the plugin's skills fits the conversation (for many or rarely used tools). Default: `always` on the hub, `skill` on a PC. | both |
| `context` | `true`: the plugin's `aurora://context` text goes into every request. | both |
| `slow` | Tool names that take seconds; the assistant says "On it" while they run. | both |
| `icon` | The card's icon: `pc`, `camera`, `home`, `globe`, `cloud`, `screen`, `mouse`, `rec`, `bolt`, `eye`, `shield`, `brain`, `box`, `pin`, `clock`, `power`, `mail`, `plug` (default). | both |
| `features` | The tools in groups, for people (see "Features"). | both |
| `category` | `home`: a home system; it is also listed under Settings › Home. | hub |
| `settings` | The settings, as JSON Schema; the Settings window is drawn from it (below). | both |
| `capabilities`, `tools`, `custom_capabilities` | Capability switches (pc/PLUGINS.md). | PC |
| `uses` | Ids of plugins whose settings and folder this one needs. | PC |
| `systems` | The operating systems it runs on: `windows`, `linux`, `macos`. Left out: every system. Aurora PC does not load a plugin for another system (the built-in `windows` and `linux` plugins). | PC |

### Settings

| In `settings.properties` | Drawn as | The plugin gets |
|---|---|---|
| `"type": "string"` | a text field | a string |
| `"type": "string", "format": "password"` | a password field: the page never gets a saved value back; left empty, the saved one stays | the password |
| `"enum": [...]` | a dropdown | one of the values |
| `"type": "integer"` / `"number"` | a number with − and + | a number |
| `"type": "boolean"` | a checkbox | `true` / `false` |
| `"type": "array"` of `"object"` (`items.properties`, `add_title`) | rows with an add button; passwords in a row as above, matched by the row's first other field | a list of objects |
| `"type": "array"` of strings | PC: a comma-separated field. Hub: not drawn yet (use objects). | a list of strings |

`title` is the label, `default` the first value. The plugin gets the settings with the defaults filled in, and
is restarted when they change. On the hub they are kept in `/state/plugins.json` (mode 600), not in the
plugin's folder: installing a plugin again keeps them, and removing it deletes them.

## Features

What the user sees of a plugin, an MCP server or a device on the home screen's Capabilities page is its
features: groups of tools with a title, a few example uses and a switch.

| Add-on | Where its features are written |
|---|---|
| a hub or PC plugin | `features` in its `plugin.json` |
| any MCP server added on the hub | `features` in its entry in `mcp.json` |
| a device with its own MCP server (camera, PC) | the MCP resource `aurora://features`, a JSON list of the same objects |

```json
{"id": "move", "title": "Camera movement", "tools": ["turn", "preset", "find_me"],
 "examples": ["Turn left, turn right", "Look at the saved positions"], "available": true, "note": ""}
```

`available: false` with a `note` shows a group the device cannot do now. Tools in no group go to an "Other"
row. A server with no description at all is one card listing its tools. A skill can carry `title:` in its
header; the card lists it as a guide.

## How a plugin runs

The host starts each switched-on plugin once and keeps it running; a tool call is a request on its stdin.
Code at the top of the server runs once. A change of settings restarts it. A change of its code is loaded when
it is switched off and on. A crashed plugin is started again at the next call. On the hub, calls to one plugin
go one at a time.

### What the server gets

| Environment variable | | Where |
|---|---|---|
| `AURORA_PLUGIN_ID` | the plugin id | both |
| `AURORA_PLUGIN_SETTINGS` | its settings as JSON, defaults filled in | both |
| `AURORA_HOME` | the user's Aurora folder (state, logs) | PC |
| `AURORA_APP` | the app folder | PC |
| `AURORA_PC_ID` | this PC's id | PC |
| `AURORA_USES` | `{id: {"dir", "settings"}}` of the plugins in `uses` | PC |
| `AURORA_PLUGINS` | `{id: dir}` of every plugin switched on | PC |

On the hub the plugin also has the hub's environment (its language in `LANGUAGE`, the home location in
`HOME_LAT`, `HOME_LON`).

## What the server can do

Standard MCP over stdio, one JSON-RPC message per line: `initialize`, `tools/list`, `tools/call`,
`resources/list`, `resources/read`, `ping`. Answer each request with its id. Write nothing else to stdout;
log to stderr.

Aurora's additions, all optional:

| | | Hub | PC |
|---|---|---|---|
| **Context** | the resource `aurora://context`: a few lines the assistant always knows (running work, the current song). Keep it short: it is in every request. Needs `"context": true`. | yes | yes |
| **Spoken result** | a result `{"say": "..."}` is spoken as it is ("Music stopped."), without another round to word it. | yes | yes |
| **Confirmation** | for actions that must not run on a misheard word: without `"confirmed": true` in the arguments, answer `{"needs_confirmation": true, "say": "<one short question>"}`. Aurora asks the user and, on yes, calls again with `"confirmed": true`. | yes | yes |
| **Notifications** | `aurora/announce` `{"text", "result"?, "task"?}`: say something later (a long job finished). `aurora/task` `{"task", "kind", "goal"}`: a job started in the background. `aurora/progress` `{"task", ...}`: steps of a running job. | not yet | yes |

### Privacy

The host masks secrets in every text result before the assistant sees it: values in the vault, and on a PC
also passwords, codes, IBANs and cards. These become `«secret:NAME»`. A PC also withholds private zones and
paints over secrets in images. A PC plugin that types text gets secrets as labels; `aurora_plugin.unmask(text)`
gives the real value, and works only on that PC.

## Python SDK

`aurora_plugin` is on the path of every plugin started with `"python"`, the same file on the hub and on Aurora PC
(`packages/plugin/aurora_plugin.py`). `p.host()` and what uses it are answered by the app that runs the plugin,
the hub or Aurora PC, with the same rules:
- `get_secret(name)` and `put_secret(name, value)`: the plugin's own secrets in Aurora's vault, stored as
  `<plugin id>_<name>`. They are removed with the plugin, and on the hub a PC desktop task never gets them typed.
- `save_settings({...})`: some of its own settings (names from its manifest), kept like its card's.
- `call_tool(plugin, name, args)`: a tool of a plugin named in its `uses`.

Without an app around (`tutorials/plugins/try.py`) they raise `RuntimeError` at once.

```python
from aurora_plugin import Plugin

p = Plugin()

@p.tool("Pause or resume the music.")
def play_pause():
    press_media_key()
    return {"say": "OK."}

@p.tool("Search and play a song.", {"query": {"type": "string"}}, required=["query"])
def play(query):
    ...
    return {"ok": True, "playing": title}

p.context = lambda: f"Spotify is playing: {current_title()}" if playing() else ""
p.run()
```

- `@p.tool(description, properties, required, name)` adds a tool. The description and properties may be
  functions; they are read at every `tools/list`.
- A tool returns a dict or list (sent as JSON), a string, `("image", mime, base64)` or
  `("content", [MCP content items])`. An exception becomes an error result.
- `p.settings` is the settings. `p.context` is the context text.
- PC only: `p.can("power")` (is a capability on), `p.announce(text, result, task)`, `p.uses("<id>")`,
  `p.set_waits([...])`, `p.call_tool(plugin, name, args)`, `p.save_settings({...})` (pc/PLUGINS.md).

## Installing a plugin

| | Hub: Settings › Plugins › Add | PC: Aurora PC › Add plugin |
|---|---|---|
| Zip file | a zip of the folder (`plugin.json` at its top or one folder down) | same |
| GitHub / Git | a repository with `plugin.json` at its top, or one folder of it (`…/tree/<branch>/<folder>`) | a repository with `plugin.json` at its top |
| MCP server | an existing one, by address (streamable HTTP) or by a command that exists in the hub | an existing one, by its command line (`uvx some-mcp`, `npx -y some-mcp`) |
| New plugin | a starting folder with `plugin.json` and a `server.py` | same |

A plugin someone adds arrives switched off: it is someone's code running in the home. On a PC you can also
copy the folder into the plugins folder and press "Rescan".

## Any MCP server, as it is

A plugin does not need the SDK. Any MCP stdio server works with a `plugin.json` around it, and any running MCP
server works by its address. The other way round, Aurora plugins are MCP servers too: other MCP clients can use
their tools, without Aurora's additions (the settings window, skills, context).
