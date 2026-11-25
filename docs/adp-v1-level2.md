# ADP v1 Level 2: Aurora PC

Status: **draft**, 2026-11-18. Builds on `adp-v1.md` (Level 1); read that first.

Level 2 is what a first-party desktop app needs beyond a Level 1 device: desktop tasks that report back,
the hub's privacy filter, the hub's memory, and secrets typed on the user's behalf. Aurora PC is the only
Level 2 device. It runs on Windows today, macOS and Linux later, so nothing here is Windows-only except the
parts marked as such.

## 1. What changes for Aurora PC

Today Aurora PC and the hub trust each other with one shared key, the hub token:
- Aurora PC listens on the LAN (`/mcp`, `/pair`, `/hello`, `/remote/capability`).
- Five processes on the PC read the hub token from disk and call the hub's HTTP API with it:
  - the agent
  - `secret.py`
  - `mcp_privacy.py`
  - `aurora_plugin.py` (the plugin kit's `unmask`)
  - the elevated helper

  So any program running as the user can read every vault secret.

After Level 2:

| Today | Level 2 |
|---|---|
| PC listens on 8790 on the LAN | **Listens on 127.0.0.1 only** (its own page). Nothing on the LAN reaches it. |
| Hub token on disk, sent with every call | **No hub token on the PC.** Its identity is the ADP device key (DPAPI on Windows, Keychain on macOS, 0600 file or Secret Service on Linux). |
| `/api/hub/seen` heartbeat every 20 s | The channel itself. Settings come as `config`. |
| `/api/hub/events` long poll (40 s) | `say`, `hush` and `config` pushed at once over the channel |
| `/api/hub/wake`, `/ask`, `/phase` | `wake`, `ask`, `phase` (Level 1 voice, `adp-v1.md` §7.4) |
| `/api/hub/announce`, `/task`, `/agent` | `notify` and `task_update` (§3) |
| `/api/hub/redact` | `request` op `redact` (§3) |
| `/api/hub/memory/mcp`, `/api/hub/mcp/<name>` | `request` op `mcp` (§3) |
| `/api/hub/secret` (pull any secret by name) | **Gone.** Secrets come only inside a hub call or as a ticket the hub issues for one use (§4). |
| `/api/hub/vault` (secret names) | `request` op `vault_names` (names only, never values) |
| Hub calls `/mcp` on the PC | `call` over the channel |

The old endpoints are removed when Aurora PC moves: no side-by-side period (decision 2026-11-18).

## 2. The local broker

Only the agent process holds the ADP channel. The other processes on the PC go through it:
- the MCP plugin servers
- `mcp_privacy.py`
- `secret.py`
- desktop tasks (Claude Code, Codex and others)
- the elevated helper

| | |
|---|---|
| Endpoint | `http://127.0.0.1:8790/local/v1/<op>` on the agent's own port, loopback only |
| Auth | `Authorization: Bearer <local key>` |
| Local key | 32 random bytes made at every agent start, written to `~/.aurora/local.key` (user-only ACL / 0600). Never sent off the machine and worth nothing elsewhere. |
| What it allows | Exactly the Level 2 scopes the hub granted this PC, relayed over the channel. The hub still checks every request. |

The broker adds nothing: it cannot reach an op the hub did not grant to the device. Its purpose is that no
process on the PC ever holds a credential the hub accepts. A stolen `local.key` is useless off the PC and
after the next restart.

Desktop tasks reach the hub's memory and built-in MCP servers through the broker as plain MCP over HTTP:
`http://127.0.0.1:8790/local/v1/mcp/<server>`. The agent writes that address into the task's MCP
configuration.

## 3. Level 2 scopes and messages

| Scope | Lets the PC | Message |
|---|---|---|
| `task` | report desktop tasks: started, progress steps, finished with a result to announce | `task_update` |
| `redact` | have text masked by the hub's vault before a task sees it | `request` op `redact` |
| `mcp:<server>` | reach a hub MCP server (`mcp:memory`; the built-ins by name) | `request` op `mcp` |
| `vault_names` | list secret names, for the PC page's pickers | `request` op `vault_names` |
| `secret:use` | ask for a ticket to type one secret (§4); keep a key the user gave on the device (a plugin's API key) in the vault under a name the device chooses, so the device never stores it | `request` ops `secret`, `secret_put` (`{"name", "value"}`), `secret_delete` (`{"names"}`: only the ones this device put) |
| `ticket:elevate` | receive tickets for the elevated helper (§4) | inside `call` / `reply` |
| `ticket:unlock` | receive tickets for signing in on the lock screen (§4) | inside `call` |

**`request` / `reply`** (device → hub, then hub → device): the generic Level 2 round trip.

```json
{"t": "request", "id": "…", "op": "redact", "args": {"text": "…"}}
{"t": "reply", "re": "…", "ok": true, "data": {"text": "…"}}
{"t": "reply", "re": "…", "ok": false, "error": {"code": "denied", "message": "…"}}
```

The hub refuses an op whose scope the device lacks, and any op from a Level 1 device.

**`task_update`** (device → hub, scope `task`):
`{"t": "task_update", "task": "<id>", "state": "started|progress|done|failed|stopped", …}`:
- `started`: `kind` (`do`, `research`, `project`, …) and `goal`
- `progress`: `agent`, the live steps shown on the HUD's AJAN panel (`state`, `events`, `summary`, …)
- `done`, `failed`, `stopped`: `text` (said to the user), `result`, `show`, `announce` (default true),
  `summarize` (a long `result` is said by the hub's model in a sentence or two instead of `text`)
This replaces the `aurora/task`, `aurora/progress` and `aurora/announce` relays. A finished task's
`announce` goes through the hub's normal announcement rules: held while the user talks, spoken where the
user wants.

## 4. Secrets and tickets

**Rule:** the PC never pulls a secret by name. A secret reaches the PC only in one of two ways:

1. **Inside a hub call.**
   - The brain writes a vault label (`«secret:wifi»`) into a tool's arguments.
   - The hub, not the PC, resolves it: the `call` carries `secrets: {"wifi": <sealed>}` next to the
     arguments, which keep the label.
   - The PC unseals it only at the moment the tool types or uses it.

   This replaces `aurora_plugin.unmask`'s fetch.
2. **As a ticket the PC asked for, decided by the hub.**
   - A desktop task runs `secret.py type wifi`. That is the PC asking: `request` op `secret` with
     `{name, purpose: "type", window: "<title of the focused window>", task: "<id>"}`.
   - The hub applies the secret's own setting in the vault (Aurora > Vault):
     - **PC tasks may type it**: answered at once.
     - **Ask me** (the default for new secrets): Aurora asks out loud or on the phone ("A task wants to type the wifi password
       into this window. Do you approve?"), and the answer decides.
     - **Never.**

     Every use is logged with the task and the window.

**Sealed:** ECIES on P-256 to the device key. Ephemeral ECDH, then HKDF-SHA256 (info `adp-v1-seal`), then
AES-256-GCM, with the device id and request id as associated data. A secret is never in clear text in the
hub's logs, the message logs or the PC's logs.

**Tickets for the elevated helper.** The helper runs with administrator rights, so it trusts nothing that
comes from the user's session. It acts only on a ticket:
- signed by the hub with the ticket key (Ed25519, `adp-v1.md` §3)
- for one action: `elevate` (press Yes on a named UAC prompt), `type` (type a sealed secret into an
  elevated window), `unlock` (sign in on the lock screen)
- for this PC's device id
- with an expiry of 60 s and a nonce the helper remembers

The helper gets the hub's ticket public key at install time, into a folder only administrators can write
(§6). User-level malware that talks to the helper directly has no ticket and gets nothing; that closes the
open audit item about the helper. A ticket for `type` or `unlock` carries the secret sealed to a key only
the helper holds, made at install time; the hub learned that key's public half at pairing (the manifest
field `helper_key`).

**Who triggers a ticket.**
- `elevate`: a tool call from the brain, or a task's request (scope `ticket:elevate`). It is a `risk:
  high` action, so the hub asks first unless the user set it to allow.
- `unlock`: the hub itself, when a request needs the desktop and the PC reports it is locked. The lock-screen
  password is never on the PC outside a ticket.

## 5. Settings: which side owns what

A setting lives on the side it is about, and the other side shows it (decision 2026-11-18):

| Setting | Owner | Shown on |
|---|---|---|
| Tool permission allow / ask / deny (the brain's side) | Aurora | Aurora's device card |
| A PC tool's own confirmation or switch-off (the PC's side) | Aurora PC | PC page, and read-only on Aurora's card |
| Mic on/off, speaker on/off, wake word, threshold, follow-up window, max command, end silence | Aurora PC | PC page and Aurora's card (`settings` / `config`) |
| Capabilities (screen, input, power, files, …) | Aurora PC | PC page and Aurora's card |
| Whether Aurora takes this device's voice (`listen`), whether it may speak here | Aurora (scope and routing) | Aurora's card, and read-only on the PC page |
| A secret's use from the PC | Aurora | Aurora > Vault |

The effective permission of a tool is the stricter of the two sides. If the PC says "ask" and Aurora says
"allow", the user is asked.

**Defaults** for Aurora PC's tools:
- reading the screen or files: allow
- clicks and typing: allow
- power (shutdown, sleep, restart, log off): ask
- starting a desktop task: allow
- elevated helper actions: ask

## 5a. Services for the hub: speech recognition

A device can do work for the hub that is not a tool for the assistant. It declares such a service as an ordinary
tool with `_meta["aurora/service"]`; the hub calls it with `call` like any tool, but never lists it to the brain.

Speech recognition (2026-11-18) is the first one. Aurora PC offers it when its engine (`packages/stt`,
faster-whisper) is loaded and the user left "Recognise speech for Aurora" on:

```json
{"name": "stt_transcribe", "risk": "low",
 "inputSchema": {"type": "object", "properties": {"audio": {"type": "string"}, "language": {"type": "string"},
                 "hotwords": {"type": "string"}}, "required": ["audio"]},
 "_meta": {"aurora/service": "stt",
           "aurora/stt": {"device": "cuda", "model": "large-v3-turbo", "gpu": "NVIDIA GeForce RTX 3060 Ti",
                          "label": "RTX 3060 Ti · large-v3-turbo"}}}
```

- `audio`: 16 kHz mono s16le, base64 (30 s is about 1.3 MB, inside the 4 MB message limit). The answer is one
  text item.
- The hub chooses where speech is recognised (setting `stt_where`: `auto` = a device that offers it on a GPU, else
  the hub; `hub`; or a device id) and falls back to its own engine when the device fails or is off.
- The device's own microphone is recognised on the device. It asks the hub for the language and the hotwords
  with the Level 2 request `stt_hints` (scope `listen`): `{"language": "en", "hotwords": "Aurora Alex ..."}`.
- No port is opened for this: the PC's Wyoming server on 10300 is gone. A device on the hub's own machine that
  speaks Wyoming (the camera arm) uses the hub's loopback relay on 127.0.0.1:10310.

## 6. The app: installed, in the tray, updated from the hub

Aurora PC becomes an installed app with a tray icon, not a folder of scripts. Its layout is the same on
every OS:

| What | Windows | macOS | Linux |
|---|---|---|---|
| Program (read-only to the user) | `C:\Program Files\Aurora PC\` | `/Applications/Aurora PC.app` | `/opt/aurora-pc/` |
| Elevated helper and ticket key | in the program folder, admin-only ACL | privileged helper (SMJobBless) | polkit-run helper in `/opt` |
| User data (config, logs, device key, plugins, venv) | `%LOCALAPPDATA%\Aurora\` | `~/Library/Application Support/Aurora/` | `~/.local/share/aurora-pc/` |
| Start at sign-in | Scheduled task / Run key | LaunchAgent | systemd `--user` unit / XDG autostart |
| Tray | pystray | pystray (menu bar) | pystray (AppIndicator) |
| Installer | Inno Setup (`.exe`) | `.pkg` | `.deb`, `.rpm`, AppImage |

Contents:
- an embedded Python runtime plus the app's code and wheels
- not a single frozen executable: plugins are separate Python and MCP processes and need a real interpreter

The program folder can no longer be written by the user. That alone closes the audit item "the SYSTEM task
runs code from a user-writable folder".

**Tray menu.**
- Status: connected, offline or pairing, with the code
- Open Aurora PC (the local page)
- Microphone on/off
- Pause Aurora for 1 h
- Updates
- Quit

**Updates** (§7 of `adp-v1.md`):
1. The hub offers an update over the channel.
2. The app downloads it from the hub.
3. The app checks the publisher's signature, then installs it:
   - automatically when no task runs and the user is idle (setting: automatic / ask / off)
   - never while a task is running

## 7. Migration (the order of work)

1. **`adp` package.** Add:
   - Level 1 voice and settings (`adp-v1.md` §6.3–6.4, §7.4)
   - tools from another source (MCP schemas, a list that changes)
   - device-side confirmation
   - `request` / `reply`, sealing, update messages
2. **Hub.**
   - ADP devices take part in wake arbitration, announcements, hush and phase like satellites.
   - The output and input device lists are built from manifests; `announce_on` and `speak_reply` take
     their choices from them.
   - Level 2 ops; vault settings per secret; tickets.
3. **Aurora PC.**
   - The ADP device replaces `hub_call` and the inbound endpoints.
   - The local broker.
   - Pairing on its own page.
   - CSRF on its local page.
   - Settings move to the PC page and Aurora's card.
4. **The elevated helper on tickets** (needs the installed layout, step 5).
5. **The installer and tray app**, Windows first; the update flow.
6. **Removal** of the hub token, `/api/hub/secret`, `/api/hub/seen` for PCs, and `/pair` and `/mcp` on the PC.
