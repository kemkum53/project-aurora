# Aurora PC plugins (standard v1)

Aurora PC is the app that lets the Aurora hub use a computer. Install it on every PC Aurora
should control; each PC has its own id, its own plugins and its own settings. Everything the app
can do on a PC comes from plugins, including the built-in ones (windows or linux, agents, browser).
The ones not every PC needs are not shipped with the app: they are in the repository's `store/pc` (obs, steam)
to add later (Plugins > Add plugin > a zip file, or copy the folder into the user's plugins folder).

A plugin is an MCP server plus a small manifest. The app starts the plugins that are switched on,
offers their tools to the hub over the PC's ADP channel (mutual TLS, docs/adp-v1.md), passes every
result through the privacy filter, and tells the hub which PC it is. The hub then uses the PC's tools like
any other ability.

## Folder

```
<plugin id>/
  plugin.json        manifest (below)
  server.py          the MCP server (any command works, see "server")
  skills/<name>/SKILL.md        optional: how the main assistant should use this plugin
  agent-skills/<name>/SKILL.md  optional: how a PC agent (agents plugin) uses the app behind it
  locales/<code>/<id>.json      optional: its texts in other languages, the sections of a language pack
                                ("messages" for what lang.t says, "ui" for its card and settings); merged
                                into Aurora's packs, so a plugin's texts stay with the plugin
  README.md          optional
```

Built-in plugins live in `~/.aurora/app/plugins`, the user's own in `~/.aurora/plugins` (same id
replaces a built-in one). The app finds new folders when it starts or when "Rescan" is used.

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
  "slow": ["search"],
  "capabilities": ["media", "input"],
  "tools": {"click_song": ["input"]},
  "icon": "plug",
  "features": [
    {"id": "play", "title": "Play music", "tools": ["play", "pause", "search"], "examples": ["Play a song", "Pause"]},
    {"id": "pick", "title": "Pick a song", "tools": ["click_song"]}
  ],
  "uses": [],
  "settings": {
    "type": "object",
    "properties": {
      "device": {"type": "string", "title": "Device", "default": "This PC"},
      "volume_step": {"type": "integer", "title": "Volume step", "minimum": 1, "maximum": 50, "default": 10}
    }
  }
}
```

| Field | |
|---|---|
| `id` | lower-case letters and digits only (`[a-z][a-z0-9]*`). Tool names become `<id>_<tool>`. |
| `name`, `version` | shown in the app. |
| `summary` | one line for the user, in their language, shown in the app. |
| `description` | what the plugin is for, for the assistant (English is fine). |
| `server` | `command` and `args`, run in the plugin folder. `"python"` means the app's own Python, which has the SDK (`aurora_plugin`) on its path. Any other MCP stdio server works, for example `{"command": "uvx", "args": ["some-mcp-server"]}`. |
| `expose` | `always`: the tools are in every request of the main assistant. `skill`: only after the assistant loads one of the plugin's skills (for large or rarely used plugins). Default `skill`. |
| `slow` | tool names (without the id) that take seconds; the assistant says "On it." while they run. |
| `offer` | for an MCP server someone else wrote: the only tool names (without the id) the assistant gets; the rest stay hidden. |
| `read_only` | for an MCP server someone else wrote: tool names (without the id) that only read. They run without asking (risk low), like a tool with the MCP annotation `readOnlyHint`; every other tool of such a server asks first. |
| `capabilities` | every capability (below) the plugin uses; the app shows them on the plugin and under Capabilities. |
| `tools` | `{tool: [capability, ...]}`: tools the app hides and refuses while one of these capabilities is off. Finer checks (one action of a tool) the plugin makes itself with `p.can(capability)`. |
| `provides_agent` | `{"title", "tool", "kinds"}`: this plugin can take work from the agents plugin (`kinds` of `do`, `research`, `project`; a coding-chat app's plugin can take `project` work into its own chat). It is then a choice next to Claude Code and Codex, and `tool` gets `kind`, `goal`, `project`, `label`. |
| `script_tools` | `{tool: {"secret"?: [arg, ...], "assistant"?: bool}}`: tools that saved-task scripts may use as a step (`{"do": "plugin", "plugin": "<id>", "tool": "<tool>", "args": {...}}`, see "Steps for saved-task scripts" below). `secret`: the arguments that may take a script's secret value (a password the script copied); no other argument may. These tools are kept from the assistant unless `"assistant": true`. |
| `custom_capabilities` | `{id: {"title", "summary", "risk"?}}`: new switches for things no standard capability covers; `risk` (`low`, `medium`, `high`, default low) is how carefully the hub treats a tool that needs it. |
| `icon` | the card's icon on the hub: `pc`, `camera`, `home`, `globe`, `cloud`, `screen`, `mouse`, `rec`, `bolt`, `eye`, `shield`, `brain`, `box`, `pin`, `clock`, `power`, `mail`, `plug` (default). |
| `features` | the plugin's tools in groups, for people: each a card row on the hub's Capabilities page with its own switch (switched off, the assistant does not get those tools). `title` and `examples` in the user's language; `tools` without the id. Tools in no group go to one more row, "Other"; without `features` the plugin is one row listing its tools by their titles. See "Features" below. |
| `uses` | ids of plugins whose settings and folder this one needs, and whose tools it may call (`p.call_tool`). |
| `settings` | JSON Schema of the plugin's settings. The app draws the form from it: `string`, `integer`, `number`, `boolean`, `enum`, `array` of strings. `title` is the label, `default` the starting value. |

## Features

What the user sees of a plugin, an MCP server or a device on the hub's Capabilities page (and later in the
market) is its features: groups of tools with a title, a few example uses and a switch. The same
description serves every kind of add-on:

| Add-on | Where its features are written |
|---|---|
| Aurora PC plugin, hub plugin | `features` in its `plugin.json` |
| any MCP server added on the hub | `features` in its entry in `mcp.json` (the market's package for a known server ships it) |
| a device with its own MCP server (camera, PC) | the MCP resource `aurora://features`, JSON list of the same objects |

```json
{"id": "move", "title": "Camera movement", "tools": ["turn", "preset", "find_me"],
 "examples": ["Turn right, left", "Look at saved positions"], "available": true, "note": ""}
```

`available: false` with a `note` shows a group the device cannot do now ("this camera does not move").
`domains` (instead of `examples`) lists the device names of those domains from the server's live context,
for a home system that knows the user's devices (Home Assistant). A server with no description at all is
one card listing its tools by their MCP `title`, else their names.

A skill can carry `title:` in its frontmatter: the card lists it as a guide in the user's language.

## Capabilities

The user switches these on and off in the app (Capabilities); all are on by default. A switch takes
effect at once: the app re-reads the tool lists (a tool's schema may follow the switches, for
example an action list without the switched-off actions) and tells the hub.

| id | | id | |
|---|---|---|---|
| `screen` | seeing the screen, screenshots | `shell` | PowerShell and command lines |
| `input` | mouse, keyboard, clipboard | `files` | writing and deleting files |
| `browser` | opening sites, searches, tabs | `system` | the Windows registry |
| `apps` | starting apps, windows, processes | `power` | lock, sleep, shut down |
| `media` | volume and media keys | `web` | web search and reading pages (agents) |
| `notify` | Windows notifications | `messages` | sending messages or mail (a rule for agents) |

A plugin that needs a switch no standard capability covers declares it in `custom_capabilities`
(the obs plugin's `recording`).

## What the server gets

Environment variables when the app starts it:

| | |
|---|---|
| `AURORA_PLUGIN_ID` | the plugin id |
| `AURORA_PLUGIN_SETTINGS` | its settings as JSON (defaults filled in). The process is restarted when they change. |
| `AURORA_USES` | JSON `{id: {"dir": ..., "settings": {...}}}` for the plugins in `uses` |
| `AURORA_HOME` | `~/.aurora` (state, logs) |
| `AURORA_APP` | the app folder |
| `AURORA_PC_ID` | this PC's id |
| `AURORA_PLUGINS` | JSON `{id: dir}` of every plugin switched on |

The switched-off capabilities are in `~/.aurora/config.json` (`capabilities`); the SDK reads them
live with `p.can("screen")`.

## What the server can do

Standard MCP over stdio (one JSON-RPC message per line): `initialize`, `tools/list`, `tools/call`.
Requests may arrive in parallel; answer each with its id.

Aurora additions, all optional:

- **Context**: a resource `aurora://context` (`resources/list`, `resources/read`): a few lines the
  assistant should always know from this plugin (running work, the current song). Keep it short:
  it is in every request.
- **Spoken result**: a tool result that is JSON with `"say": "..."` is spoken as the result of an
  action ("Music stopped."), so the assistant does not need another round to word it.
- **Confirmation**: for actions that must not run on a misheard word (shut down, delete, send to
  many people): when called without `"confirmed": true`, answer
  `{"needs_confirmation": true, "say": "<one short question>"}`. The hub asks the user and,
  on "yes", calls the same tool again with `"confirmed": true` added.
- **Notifications** from the server to the app (JSON-RPC without id):
  - `aurora/announce` `{"text", "result"?, "task"?, "summarize"?}`: say something to the user later (a long
    job finished). `text` is one or two spoken sentences, `result` the full outcome for the
    assistant's memory, `task` the id returned when the job started. `summarize: true`: a long `result`
    (an agent's reply) is said by the hub's model in a sentence or two instead of `text`.
  - `aurora/task` `{"task", "kind", "goal"}`: a job started in the background; the assistant lists
    it as running work until its announce comes.
  - `aurora/progress` `{"task", ...}`: steps of a running job for the Aurora screen.
  - `aurora/waits` `{"waits": [...]}`: what the plugin waits for from the user now (replaces its last list;
    `[]` when nothing), shown under "waiting for you" on the hub and the phone. Each wait: `id` (the plugin's
    own), `kind` (`question`, `approval`, `secret`, ...), `text`, `app` (where it is answered: "Dev Chat") and,
    when it can be answered from the phone, `reply`: a tool of this plugin that takes `id` and `answer`.
    The text's "Options: a, b." become buttons. A plugin that stops loses its waits.
- **Requests** from the server to the app (JSON-RPC with an id, answered on the server's stdin):
  - `aurora/call_tool` `{"plugin", "name", "arguments", "timeout"?}`: a tool of another running plugin that
    is named in this one's `uses`, with the same switched-off checks as the assistant's calls; the answer is
    that tool's MCP result. The tool a plugin offers in `provides_agent` may be called by any plugin (the agents
    plugin hands work to it).
  - `aurora/show` (a panel, [docs/SCREEN.md](../docs/SCREEN.md)) / `aurora/hide` `{"id"}`: a panel on Aurora's
    home screen in the plugin's name (`p.show(panel)`, `p.hide(id)`); a button pressed on it comes back as the host's
    request `aurora/action` `{"panel", "button", "label"}` (`@p.on_action`).
  - `aurora/secret_get` `{"name"}` / `aurora/secret_put` `{"name", "value"}`: the plugin's own secrets in
    Aurora's vault, stored as `<plugin id>_<name>` and removed with the plugin (a plugin keeps
    its sign-in to another app there). `secret_get` answers `{"value": null}` when there is none and an error while the PC is not
    connected to Aurora.
  - `aurora/call_tool` with `"secret_args": [...]` and `aurora/script_tools` are the agents plugin's: it runs
    saved-task scripts, whose plugin steps go to the `script_tools` of other plugins (below).
- **Tools added later**: the notification `notifications/tools/list_changed` makes the app read `tools/list`
  again (a plugin that wraps another app's MCP server adds its tools once that app runs).
  - `aurora/save_settings` `{"settings": {...}}`: keep some of this plugin's own settings (names from its
    manifest), as its card would; the agents plugin keeps the agent the user chose as the default this way.

## Steps for saved-task scripts

A saved-task script (the agents plugin's `script_save`, `pc/taskscripts.py`) runs fixed steps without the model.
A plugin can add steps of its own: list the tools in `script_tools` and a script calls them with

```json
{"do": "plugin", "plugin": "steam", "tool": "sign_in", "args": {"login": "{_id}", "password": "{_pw}"}, "timeout": 90}
```

- `args` may use the script's inputs and saved values; a secret value (`{_name}`, kept by a `copy` step) only in
  an argument the tool lists in `secret`. The app checks that on every call, so a script cannot hand a password to
  another tool or say it.
- The step fails (and `on_fail` decides what happens) when the tool reports an error; `save: name` keeps the
  tool's result for later steps (`{name.field}`). A result with `"detail"` shows that text in the run's trace.
- A script tool may run up to 300 s.
- `store/pc/steam` is a complete example (Steam signed in as another account, in the background).

## Privacy

Plugins do not have to do anything for it: the app masks secrets in every text result (passwords,
codes, IBANs, cards and every value in the vault become `«secret:NAME»`), withholds results from
private zones (people, chats, windows the user marked), and paints over secrets in images with OCR.
A plugin that types text receives secrets as labels; to type the real value it calls
`aurora_plugin.unmask(text)`, which asks the hub and only works on this PC.

## Python SDK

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

`p.settings` holds the settings, `p.can("power")` tells whether a capability is on,
`p.announce(text, result, task, summarize=False)` sends a notification, `p.set_waits([...])` lists what
the plugin waits for from the user, `p.uses("<id>")` gives another plugin's folder and settings,
`p.save_settings({...})` keeps some of its own settings (a choice the user made by voice),
`p.get_secret(name)` / `p.put_secret(name, value)` keep its own secrets in the vault, `p.tools_changed()` tells
the app about tools added after the start, and `p.call_tool("<id>", "<tool>", {...})` calls a tool of a plugin in
`uses` (its structured result, or its text decoded when it is JSON). A tool's description or properties may be functions; they are read at every
`tools/list`.

## Installing a plugin

In the Aurora PC app (Start menu > Aurora PC, or http://127.0.0.1:8790) > Add plugin:

- **Zip file**: a zip of the plugin folder (plugin.json at its top or one folder down).
- **Git address**: a repository with plugin.json at its top (or one folder down).
- **MCP server**: any existing MCP server by its command line (`uvx some-mcp`, `npx -y some-mcp`);
  the app writes the plugin.json.
- **New plugin**: a starting folder with plugin.json and a server.py that uses the SDK.

Or copy the folder into `~/.aurora/plugins` and press "Rescan". A new plugin is off until the
user switches it on: it is someone else's code running on the PC. The hub sees the tools at once.

## Any MCP server, as it is

A plugin does not have to be written for Aurora: any MCP server becomes one (`mcpimport.py`), one run as a
command (stdio) or one at an address (remote, `mcpremote.py`).

- **Paste** on Add plugin what the server's README gives: the `{"mcpServers": {...}}` JSON (Claude Desktop,
  Cursor, Windsurf, Claude Code), VS Code's `{"servers": {...}}`, a `"name": {...}` fragment, or the command line.
- **Pick** from "MCP servers on this PC": the servers already set up in Claude Desktop, Cursor, VS Code,
  Windsurf and Claude Code on this PC (Claude Code's per-project servers too). Ones a plugin already runs are marked.
- The plugin gets a `plugin.json` written for it (`"imported"`). It is switched on at once, since the user chose it.
- **Remote servers**: `{"url": …, "type": "http"}` (Streamable HTTP: session id kept, a forgotten session started
  again) or `"type": "sse"` (the old HTTP+SSE transport), with `headers` and Claude Code's `headersHelper` (a command
  that prints the headers, run at each start).
- **Sign-in (OAuth, `mcpoauth.py`)**: a remote server with no key of its own that answers 401 is marked
  `"auth": "oauth"` in plugin.json and shows "Sign-in needed" with a "Sign in" button. That finds its authorization
  server (WWW-Authenticate `resource_metadata`, RFC 9728 / 8414 / OpenID well-knowns, else /authorize /token
  /register at its origin), registers Aurora PC as a public client (RFC 7591), and opens the sign-in page in the
  browser (PKCE S256, state, `resource`). The browser comes back to `http://127.0.0.1:<port>/oauth/callback`; the
  tokens, client and endpoints go to the vault as `<plugin>_oauth`. An expired or refused token is refreshed by
  itself (and the message sent again); when that fails the plugin asks for a sign-in again. A server that does not
  allow registration (it wants a client set up by hand) says so.
- `npx`, `uvx`, `node` and `docker` are found as a shell finds them; a missing one is reported ("Node.js must be installed").
- **Risk** comes from the server's MCP tool annotations: `readOnlyHint` → low, allowed; otherwise it asks first
  (`destructiveHint` → high). A tool without annotations asks first too. The user can change it per tool in Aurora.
- **The assistant finds it through a skill**: a server without its own `skills/` gets one written from its MCP
  `instructions` and its tool list, so its tools reach the model only when a request is about it.
- **Keys live in Aurora's vault, not on the PC.** On adding, every header value and every env value that is a key
  (its name says KEY/TOKEN/SECRET/PASS/AUTH…, or it looks random) goes to the hub's vault as `<plugin>_<key>`
  (ADP `request` op `secret_put`); `plugin.json` keeps `«secret:<name>»` (`"Bearer «secret:…»"` for a header). Paths,
  URLs and switches stay as they are. A placeholder the README left (`<YOUR_KEY>`, `""`, `${input:…}`) is "missing":
  the plugin shows "key needed" and its card has a field for it (`/api/mcp/key`); the page only ever learns
  whether the vault has a key, never its value.
- **When the server starts** the keys are asked from the hub once (`secret`, purpose `mcp <plugin>`) and kept in
  memory for this run: a restart of the server does not ask again. Keys put from the PC are "allow" in the vault; set
  one to "ask" there and Aurora asks out loud before the server starts. Hub not reachable: the plugin is "Waiting for
  Aurora" and starts as soon as the PC connects.
- **On Aurora's card** every plugin has its switch (`plugin:<id>`) and its simple settings (`plugin:<id>:<key>`);
  keys are not there (the settings channel logs what changes).
- **Removing a plugin removes its keys** (and its sign-in) from the vault (ADP `secret_delete`; the hub only deletes
  keys this PC put itself). Hub not reachable: remembered in config.json (`vault_forget`) and done when it is.
