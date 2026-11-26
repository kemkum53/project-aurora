# ADP v1: Aurora Device Protocol

Status: **draft**, 2026-11-17; voice, settings and updates added 2026-11-18.

Implemented in `packages/adp`: pairing, channel, tools, events, ask, notify, two-way unpair, renewal.
Not yet: voice (§7.4), settings (§7.5), updates (§13), streams (§6.5), `progress`/`cancel` on the device
side, mDNS, Level 2 (`adp-v1-level2.md`).

ADP is the one way anything connects to Aurora: the camera, the voice satellite, a phone app, Aurora PC, or
a coffee machine bridge someone writes at home. A device stays its own system, with its own page, its own
settings and its own security. ADP is only the door it opens to Aurora: who it is, what it lets Aurora
use, and what Aurora lets it do.

The reference implementation is the Python package `adp` (`pip install aurora-adp`, `import adp`).
Other implementations follow this document, for example the ESP32 C library for the voice satellite.

## 1. Goals and rules

1. **Nothing joins without the user.** A device is paired once. The user compares a six-digit code shown on
   the device's own page with the code on Aurora's admin page, and approves it there.
2. **Every byte is encrypted and both sides are proven.** TLS 1.3 with certificates on both sides (mTLS).
   The hub signs the device certificates, and the device pins the hub's authority.
3. **The device dials the hub.** A device never listens on the network for Aurora. One long-lived WebSocket
   carries everything, so nothing on the LAN can talk to a device's ADP side.
4. **Aurora's brain decides.** Devices never talk to each other. Every command comes from the hub, every
   result and event goes to the hub.
5. **Least privilege in both directions.**
   - Aurora can only call what the device declares in its manifest and the user allowed.
   - The device can only send what the user granted it.
6. **Either side can end it.** Unpairing from Aurora or from the device clears both sides.
7. **Small devices can do it.** An ESP32-S3 can run the whole protocol. A device too small for TLS joins
   through a bridge that speaks ADP.
8. **Portable.** Nothing in the core depends on Windows. Platform specifics (key storage) are behind small
   interfaces with Windows, macOS and Linux backends.

ADP does **not** decide how a device protects its own page or settings; that is its owner's choice. Data a
device sends is untrusted input for the brain. Prompt injection is handled by the hub, outside this
protocol (see §11).

## 2. Levels

| Level | Who | What |
|---|---|---|
| **1: Device** (this document) | Every device | Identity, pairing, channel, manifest, tools, events, streams, scopes, unpairing |
| **2: Trusted host** (reserved, later) | Aurora PC only | Signed tickets for privileged actions (elevated helper, unlock), sealed secrets, desktop tasks |

A Level 1 device can never get Level 2 scopes. The hub grants them only to a device whose manifest says
`"level": 2`, on the user's explicit approval, and only to first-party builds. The Level 2 details live in
`adp-v1-level2.md`. This document only reserves the names (§7.3).

## 3. Roles and keys

| Key | Owner | Kind | Use |
|---|---|---|---|
| Device key | Device, never leaves it | ECDSA P-256 | TLS client auth, signing unpair messages |
| Hub device CA | Hub | ECDSA P-256 | Signs device certificates and the hub's ADP server certificate |
| Hub ticket key | Hub | Ed25519 | Level 2 tickets only |

P-256 is chosen over Ed25519 for TLS because every TLS stack has it, including mbedTLS on the ESP32 and the
browsers.

The hub device CA is separate from the CA behind the hub's web page certificate, so replacing one never
touches the other.

- **Device certificate:** subject `CN=<device_id>`. A SAN URI `adp:device/<device_id>` and an extension
  carry the device kind. It is valid for 365 days and renewed over the channel after 240 days (§8.4).
- **Hub ADP server certificate:** signed by the hub device CA. Devices check the chain against the pinned
  CA, not the hostname, so the hub can change IP (LAN, Tailscale) without breaking anything.

**Key storage** (the `adp.store` backends):

| Platform | Backend |
|---|---|
| Windows | DPAPI-protected file (user scope) |
| macOS | Keychain |
| Linux | File mode 0600 in the app's data folder (Secret Service when available) |
| ESP32 | NVS encrypted partition, or the flash encryption key |

## 4. Transport

- **Pairing:** WSS `wss://<hub>:8097/adp/v1/pair` (subprotocol `adp.v1`, no client certificate yet). It is
  a WebSocket, not HTTP POST: one library on every device, and the device learns about the approval at
  once. The port defaults to 8097 (`ADP_PORT`, set in docker compose) and listens on the LAN and Tailscale
  interfaces only.
- **Channel:** WSS `wss://<hub>:8097/adp/v1/channel` with WebSocket subprotocol `adp.v1`, with a client
  certificate. The hub refuses any connection whose certificate it did not sign or has revoked.
- **TLS version:** TLS 1.3, or TLS 1.2 with ECDHE-ECDSA and an AEAD cipher only (AES-GCM, ChaCha20-Poly1305)
  (decision 2026-11-20). The ESP32 Arduino core ships mbedTLS without TLS 1.3; 1.2 with these suites keeps
  forward secrecy. Devices built on Python still use 1.3.
- **Frames:**
  - Text frames carry one JSON message each (§6).
  - Binary frames carry stream data: a 4-byte big-endian stream id followed by the payload.
- **Liveness:** WebSocket ping every 20 s from the device. The hub drops the connection after 60 s without
  traffic.
- **Reconnect:** the device reconnects with exponential backoff (1 s up to 60 s, with jitter) and resumes
  the TLS session when it can.
- **Discovery (optional):** the hub announces `_aurora-adp._tcp` over mDNS with TXT
  `id=<hub_id> fp=<first 16 hex of the CA fingerprint>`. A device may also take the address typed by the
  user.

## 5. Pairing

```
Device (its own page)                         Hub                         Admin page
────────────────────────────────────          ───────────────────         ─────────────────
1. user types or picks the hub address
2. makes its device key (once)
3. WSS /pair, notes the hub's TLS cert ─pair_request─►
   {device_key, kind, name, ui, nonce_d}          stores as pending
                                     ◄──pair_answer── {pair_id, hub_ca, nonce_h, hub_name}
4. both compute CODE = SAS(...)                    CODE                ──► "Camera (living room) wants to
   page shows "482 913"                                                     join • 482 913"
                                                                         5. user compares, picks scopes,
                                                                            [Approve]
6. pair_poll every 2 s, signed with ──pair_poll───►  approved?
   the device key                    ◄──pair_status── {device_id, cert, scopes}
7. pins hub_ca, stores cert, opens the channel ─────────────────────────────► "connected"
```

**Framing.** In this document, `a ‖ b ‖ …` means every part prefixed with its length as 4 bytes, big
endian. Strings are UTF-8 and integers are 8-byte big-endian signed. So `("ab","c")` and `("a","bc")`
never collide. Implementation: `adp.crypto.frame`.

**The code.** `SAS = int(SHA-256("adp-v1-sas" ‖ hub_ca_der ‖ device_pub_der ‖ nonce_d ‖ nonce_h)) mod
10^6`, zero-padded to six digits. Keys are SubjectPublicKeyInfo DER, and binary fields in JSON are base64url
without padding.

- The code covers the hub authority as the device saw it and the device key as the hub saw it.
- A man in the middle who swaps either one makes the two screens show different codes, unless it can try many
  nonces: the hub sends its nonce after it has seen the device's, with no commitment first, so an attacker on
  the home network who sits between the device and the hub while it pairs can search for a nonce that gives
  the same code (about a million tries). Known limit of v1, accepted for a home network (SECURITY.md);
  a commitment to nonce_h in `pair_answer` is planned for v2.
- Nonces are 16 random bytes. The hub keeps a pending request for 10 minutes, and keeps at most 5 pending
  per source address.

**Messages on `/pair`:**
- `{"t":"pair_request","body":{v, kind, name, ui, sw, level, wants, key, nonce}}`
- `{"t":"pair_answer","body":{v, pair_id, hub_ca, nonce, hub_name, expires}}`
- `{"t":"pair_poll","sig":…}`
- `{"t":"pair_status","body":{status: pending|approved|rejected, device_id, scopes, cert}}`
- `{"t":"error","code","message"}`

The device checks that the TLS certificate the hub showed was issued by the `hub_ca` in the answer.

**Polling (step 6).** `sig` is the base64url ECDSA signature of `"adp-v1-poll" ‖ pair_id ‖ unix-minute`,
made with the device key. The hub accepts the current minute ±1. Nobody else can collect the
certificate, and an approved certificate is handed out once.

**Approval.** Approving happens only on the admin page, behind the admin login. The hub API refuses an
approval made with any device credential.

**Device ids.** The hub assigns them: lowercase, `[a-z][a-z0-9-]{0,31}`, unique, for example `camera`,
`satellite-living-room`, `pc`. The user may rename the display name. The id is permanent for this pairing.

## 6. Messages

Every text frame is one JSON object:

```json
{"t": "call", "id": "01JD3K...", "exp": 1794920000, ...}
```

| Field | Meaning |
|---|---|
| `t` | message type (below) |
| `id` | sender-unique id (ULID recommended); replies carry it as `re` |
| `exp` | optional unix time after which the receiver must ignore it (commands queued during an outage do not fire late) |

Unknown fields are ignored. Unknown types are answered with `error` code `unsupported`.

### 6.1 Session

| Type | Direction | Body |
|---|---|---|
| `hello` | device → hub | `versions: [1]`, `sw: "camera-arm 3.2"`, `manifest_hash`, `settings` (current values, §7.5), optional `name` (the user renamed the device on it, ≤ 40 chars) |
| `welcome` | hub → device | `version: 1`, `device_id`, `scopes: [...]`, `time`, `need_manifest: bool` |
| `manifest` | device → hub | the manifest (§7). Sent after `welcome` when asked, and whenever it changes |

### 6.2 Tools (hub → device)

| Type | Direction | Body |
|---|---|---|
| `call` | hub → device | `tool`, `args`, `exp`, `confirmed` (true only when the user said yes to this call in the conversation), Level 2: `secrets`. The device refuses tools not in its manifest, and a tool it marks `confirm` without `confirmed` (`needs_confirmation`). |
| `result` | device → hub | `re`, `ok: bool`, `content` (MCP content list: text, image, …), or `error` |
| `progress` | device → hub | `re`, `text` or `pct`; optional, keeps a long call alive |
| `cancel` | hub → device | `re`; the device stops the call if it can |
| `read` | hub → device | `uri`: one of the manifest's `resources` (`aurora://context` for every prompt, `aurora://state` for Aurora's screen); answered with `result` (text content) |

### 6.3 Device → hub

| Type | Needs scope | Body |
|---|---|---|
| `event` | `event:<name>` | `name`, `data` (as declared in the manifest) |
| `ask` | `ask` (typed), `listen` (`via: voice`) | `text`, optional `lang`, `via` (`voice`, `typed`), `followup` (heard without the wake word right after a reply), `session` (from `granted`), `speak` (wants the answer as audio), `audio` (only `via: voice` on a device with `stt: hub`: the recorded request, 16 kHz mono pcm16, base64, instead of `text`; it needs the `session` of a granted `wake`, and the `answer` then carries `heard`, what the hub recognised). A user request (a satellite's speech, a phone's typed question). The hub answers with `answer`. Aurora has one user: the request needs no person, and where it came from is the device id of the channel (from its certificate, never from the message). |
| `notify` | `notify` | `title`, `text`; something the device wants the user told (Aurora decides where and whether) |
| `wake` | `listen` | `score` (0–1), `level` (dB), `active` (the user is at this device now), `barge` (optional, `true`: heard while this device was speaking; it has stopped its own speech already, §7.4). The hub arbitrates between devices that heard the same wake word and answers `granted` (§7.4). |
| `phase` | `listen` | `phase`: `listening`, `thinking`, `speaking`, `idle`; shown on Aurora's HUD |
| `settings` | none | `values`: the device's settings after a change on its own page or after a `config` (§7.5) |

### 6.4 Hub → device

| Type | Body |
|---|---|
| `answer` | `re`, `text`, optional `audio` (the spoken answer, base64, in a format from the device's `audio.out.plays`), or `audio_follows: true` (a device with `audio.out.queue`: the voice comes after the text in `audio` messages) |
| `audio` | `re` (the `ask` of an `answer`, or the `id` of a `say`, that had `audio_follows`), `seq`, `audio` (one part, base64); the last one has `end: true` and no `audio`. Only to a device with `audio.out.queue`; it plays the parts one after another. |
| `granted` | `re` (the `wake`), `go: bool`, `session` (for the `ask` that follows) |
| `say` | `text`, optional `audio` or `audio_follows: true` (then `audio` messages with `re` = this message's `id`), `interim` (a few words while a request is still being worked on), `show` (a URL, if the device has a screen). Only to a device whose speaker is on and that the user lets Aurora speak on. |
| `hush` | stop speaking now and drop what was queued (the SUSTUR button, "sus", or the user interrupting by the wake word, §7.4). After it the hub sends no more `audio` parts of the speech that was playing; one with `end` may still come. |
| `phase` | `phase` as above: the hub's state for the device's lights (`thinking` while the brain works) |
| `config` | `values`: settings the user changed on Aurora's device card (§7.5) |
| `update` | an update offer (§13) |

### 6.5 Streams (audio, video)

- `stream_open` (either side): `stream`, the 4-byte id, `kind: audio|video|file`, `codec` (`pcm16`, `opus`,
  `mjpeg`, …), `rate`, plus `re` when it belongs to a call or an answer.
- Binary frames carry `[stream id][payload]`.
- `stream_close`: `stream`, optional `error`.
- Scopes: `stream:audio_in` (device → hub microphone audio), `stream:video_in`. Hub → device streams (spoken
  answers) need no scope; the device declares which codecs it can play.
- In v1, spoken answers and announcements travel in one piece (`audio` in `answer` and `say`), or, to a device
  with `audio.out.queue`, as the text first and the voice after it in sentence groups (`audio`, §6.4), and so does a
  recorded request (`audio` in `ask`, §6.3; the ESP32 satellite since 2026-11-20). Streams would let the hub
  start recognising before the user stops talking; they are not built yet.

### 6.6 Lifecycle

| Type | Direction | Body |
|---|---|---|
| `renew` | device → hub | `csr` (PEM) |
| `renewed` | hub → device | `cert` |
| `unpair` | either way | `reason`; signed by the sender's key in `sig` (§8) |
| `revoked` | hub → device | sent instead of `welcome` to a revoked device that connects |
| `error` | either way | `re`, `code`, `message` |

**Error codes:** `unsupported`, `bad_request`, `unknown_tool`, `denied` (scope or user permission),
`expired`, `busy`, `failed` (the tool ran and failed), `internal`, `version`.

## 7. Manifest

```json
{
  "level": 1,
  "kind": "camera",
  "name": "Living room camera",
  "sw": "camera-arm 3.2.0",
  "ui": "http://192.168.1.50:8091/",
  "place": "Living room",
  "tools": [
    {"name": "turn", "description": "Turn the camera", "inputSchema": {"type": "object", "properties": {
      "direction": {"enum": ["left", "right", "up", "down"]}, "degrees": {"type": "integer"}}},
     "risk": "low"},
    {"name": "siren", "description": "Sound the siren", "inputSchema": {"type": "object"},
     "risk": "high", "confirm": true}
  ],
  "events": [{"name": "motion", "description": "Motion in view", "schema": {"type": "object"}}],
  "audio": {
    "in":  {"wake": "local", "stt": "hub", "codecs": ["pcm16/16000"]},
    "out": {"plays": ["wav", "pcm16/16000"]}
  },
  "settings": {"type": "object", "properties": {
    "mic":     {"type": "boolean", "title": "Microphone"},
    "speaker": {"type": "boolean", "title": "Speaker"},
    "volume":  {"type": "integer", "minimum": 0, "maximum": 100, "title": "Volume"}}},
  "wants": ["event:motion", "stream:video_in", "notify", "listen"]
}
```

- **`tools`** use the MCP tool format, so a device's tools become the brain's tools unchanged.
- **`risk`** is `low` (look, read), `medium` (moves or changes something) or `high` (spends money, deletes,
  opens doors). The admin page uses it to suggest defaults: `high` tools start as "ask me first".
- **`wants`** lists the scopes the device asks for. The user grants all, some or none of them.
- **`ui`** is the device's own page. Aurora's device card links to it. Aurora never calls it.
- **`confirm`** (optional, per tool) is the device's own "ask me first": the device refuses the call unless
  `confirmed` is set. The owner sets it on the device's page. Aurora's card shows it but cannot lift it.
- **`place`** (optional) is where the device is ("Living room"). The brain uses it to tell devices apart ("the
  living room speaker").
- **`audio`** (optional) declares a microphone (`in`) and/or a speaker (`out`), see §7.4.
- **`resources`** (optional) lists texts Aurora may `read`: `[{"uri", "description"}]`. `aurora://context` is
  put into every prompt (keep it short); `aurora://skills` and `aurora://features` feed Aurora's skills and
  Capabilities pages.
- **`settings`** (optional) is a JSON Schema object of the device settings the device lets Aurora show and
  change on its card (§7.5). Leaving it out keeps all settings on the device's own page.

### 7.1 Hub → device permissions

Each tool is set per device on the admin page:
- **allow**: the default for `low`/`medium`
- **ask**: the brain must get the user's yes in the conversation first
- **deny**

The hub never offers a denied tool to the brain. The device's own `confirm` (§7) stacks on top: the effective
permission is the stricter of the hub's and the device's.

### 7.2 Device → hub scopes (Level 1)

| Scope | Lets the device |
|---|---|
| `ask` | send user requests to the brain |
| `event:<name>` | send that event |
| `notify` | ask Aurora to tell the user something |
| `listen` | be one of Aurora's microphones: `wake`, `phase`, spoken `ask` (§7.4) |
| `show` | put panels on Aurora's home screen: `request` ops `show` (a panel, [SCREEN.md](SCREEN.md)) and `hide` (`{id}`); a button pressed on one comes back as `{"t": "action", "panel", "button", "label"}` (`Device.on_action`). Level 2 devices may show without it |
| `stream:audio_in` | send microphone audio (devices whose speech the hub recognises) |
| `stream:video_in` | send video frames |
| `manage` | Aurora's own app (the phone app): `request` ops `live` (what the HUD shows: devices, tasks, waits, conversation, schedules), `agent_stop`, `mic` (a device's listening switch), `hush`, `forget` (the shared conversation) |

Without any scope, every paired device may make `request` op `ui` (`language`: its own interface language, empty = Aurora's): the texts of its interface from the language packs (`{language, choice, languages, strings}`). It holds nothing private; a device's interface language is the device's own setting, Aurora's language stays in Aurora's settings.

There is deliberately no scope to read the vault, call another device, or change Aurora's settings (`manage` sees the
HUD's state and its few buttons, not the settings).

### 7.3 Reserved for Level 2 (Aurora PC)

`task`, `redact`, `mcp:<server>`, `vault_names`, `secret:use`, `ticket:elevate`, `ticket:unlock`. They are
defined in `adp-v1-level2.md`.

### 7.4 Voice: microphones and speakers

A device that has a microphone or a speaker declares it in `audio`, and Aurora treats every such device as
one of its ears or mouths. No device kind is special: the PC, the camera, the ESP32 satellite and a phone
are all just devices with `audio`.

**`audio.in`** (a microphone):
- `wake`:
  - `local`: the device runs the wake word itself and sends `wake`.
  - `hub`: it streams audio and the hub listens. Not in v1.
- `stt`:
  - `local`: the device turns speech into text and sends `ask` with `via: voice`, like Aurora PC with its
    GPU.
  - `hub`: it sends the recorded command in `ask` (`audio`, §6.3) and the hub recognises it, like the ESP32
    satellite.
- `codecs`: what it can stream when `stt` is `hub`.
- `wake_formats` (optional): the wake word model formats it runs, best first (§7.4.1).
- `wake_words` (optional): the wake words it has built in and needs no file for (`hey_jarvis`, ...).
- `barge_in` (optional, `true`): it keeps listening for the wake word while it speaks, and the wake word stops its
  speech (see "Interrupting" below).

**`audio.out`** (a speaker):
- `plays`: the formats it can play (`wav` for a whole file, `pcm16/<rate>`, `opus`). The hub picks the
  first one it can make.
- `queue` (optional, `true`): it takes the text of an answer or announcement at once and its voice after it, in
  parts it plays one after another (`audio_follows`, `audio`, §6.4). The text shows (and a phone notifies) while
  the voice is still being made; the first sentence group plays while the rest is made. Without it, `answer`
  and `say` carry the whole audio (2026-11-23).

**Being a microphone needs the `listen` scope.** The user grants it on approval or later on the card
("Listen"). Without it the hub ignores `wake` and spoken `ask`.

**Being a speaker needs no scope**, because the device is only told things. The user's "Speak here"
switch on the card decides whether Aurora uses it.

**Switches on both sides** (decision 2026-11-18):
- **The device's own mic and speaker switches** are device settings (`mic`, `speaker`, §7.5).
  - They show and change both on its own page and on Aurora's card.
  - A device whose mic is off sends no `wake`; one whose speaker is off gets no `say`.
- **Aurora's `listen` grant and "Speak here"** are hub settings. The device's page shows them
  read-only; they come in `welcome` and `config` (`aurora_listen`, `aurora_speak`).
- **The wake word is one for every device** (decision 2026-11-20), chosen in Aurora's settings.
  - It comes as `wake_word` in `welcome`'s `aurora` and as `aurora_wake_word` in `config` when it changes.
  - It is not a device setting. A device that has no model for that word keeps its own and says so in its log.
  - The model files come from the hub (§7.4.1).
- **Aurora's language** comes the same way: `language` in `welcome`'s `aurora` (a code such as `en` or `tr`).
  A device that recognises speech itself (a phone) listens in it. A settings change restarts the hub, so
  devices get it again when they reconnect.

**What the hub does with them.**
1. **Wake arbitration.**
   - Several devices that hear the same wake word within 0.4 s each send `wake`.
   - One answers, chosen in this order:
     1. the device the user is using now (`active`), unless another heard them 15 dB clearer;
     2. the one that heard them clearest: `level` is the wake word's loudest moment in dB over that device's own
        room noise (0–60; a button press counts as 60);
     3. the higher `score`.
   - The winner gets `granted {go: true, session}`; the others get `go: false` and stop at once: no chime, no
     listening light, and a recording started beside the arbitration is dropped.
   - A report from another device up to 2.5 s after a winner is the same wake word (a camera's audio comes late)
     and gets `go: false`.
2. **The reply goes back where the user spoke.** An `answer` carries `audio` when the `ask` had `speak` and
   the device has a speaker that is on.
3. **Announcements** (a finished task, a reminder) go to the first of these that applies:
   1. the device the user named ("tell me on the camera when it is done")
   2. where the user spoke last, if it can speak
   3. the first device that can speak, in the user's order on Aurora's Devices page
   4. a phone notification
4. **The brain's choices are built from the devices.**
   - `announce_on` and `speak_reply` offer every device that can speak now, plus `phone`.
   - Each is named by id, name and place ("camera: Living room camera, Living room").
   - A new device with a speaker becomes choosable without a code change.
5. **`hush`** goes to every device that can speak.
6. **Interrupting (barge-in).** The user may cut Aurora off by saying the wake word while it speaks, as with a
   person.
   - A device with `audio.in.barge_in` keeps its wake word running while it plays. Its own voice reaches its
     microphone, so it uses a higher bar then (Aurora PC: the wake threshold + 0.15) or echo cancellation.
   - When it hears the wake word while speaking, it stops its own sound at once (it does not wait for the hub),
     sends `wake` with `barge: true`, and listens as after any wake word once `granted` says `go`.
   - A `wake` that wins while any device speaks (or that says `barge`) makes the hub send `hush` to every device
     and stop the speech still being made in parts. A task result held for later is kept.
   - A device without a wake word (a phone's talk button, a web page) interrupts the same way when the user
     starts talking: it stops its own sound and asks the hub to hush (Aurora's page: the hush route).

### 7.4.1 Wake word models

A wake word is a trained model, and each wake word engine has its own format. The hub keeps a word's model in
every format it was given, and each device takes the one it runs (decision 2026-11-24).

| Format | Engine | Files of a word `<n>` |
|---|---|---|
| `openwakeword` | openWakeWord in Python (Aurora PC) | `<n>.onnx` |
| `openwakeword_tflite` | wyoming-openwakeword, TensorFlow Lite (a camera) | `<n>.tflite` |
| `micro` | microWakeWord, int8 streaming (ESP32, ESPHome's `micro_wake_word`) | `<n>_micro.tflite`, `<n>_micro.json` |

All openWakeWord formats need openWakeWord's two shared feature models (`melspectrogram`, `embedding_model`).
The hub does not send those: the engine has them. `_micro.json` is microWakeWord's manifest in ESPHome's
format, with `micro.probability_cutoff`, `feature_step_size` and `tensor_arena_size`.

1. **The device says what it runs.** It lists `audio.in.wake_formats` (best first) and the words it has
   built in, `audio.in.wake_words`.
2. **The hub offers the model.** `welcome`'s `aurora` and every `config` that changes the word carry
   `wake_model`:

   ```json
   {"name": "hey_aurora", "format": "micro",
    "files": [{"name": "hey_aurora_micro.tflite", "sha256": "…", "size": 60880},
              {"name": "hey_aurora_micro.json", "sha256": "…", "size": 420}]}
   ```

   - The hub sends it for the first of the device's formats it has a file for.
   - It is `null` when the hub has no file in any of them, as for a ready model like `hey_jarvis` or a word
     added without that format. The device then uses the word if it has it built in, and otherwise keeps its
     old one.
   - When the welcome came before the manifest, the hub sends `config {aurora_wake_model}` once the manifest
     is in.
   - A changed file of the word in use comes again as `config`, with new hashes.
3. **The device fetches the files** with `request` op `wake_model`, `args {name, format}`. It needs the
   `listen` scope, at any level. The reply's `data` is `{name, format, files: [{name, sha256, data}]}`, where
   `data` is standard base64 with padding, as in `ask`'s `audio`. All files of one format together are at most 2 MB.
4. **The device checks and keeps them.** It checks each file against its `sha256` and keeps the files, for
   example in flash. On the next welcome it compares the hashes and skips the download when they are equal.
   Python devices use `adp.Device.wake_model(folder)`.
5. **The hub warns about gaps.** Settings > Voice shows, per device, when the chosen word has neither a
   built-in model nor a file in one of its formats. A device that lists no `wake_formats` is "unknown" and gets
   no warning.

Aurora's own "Hey Aurora" comes with the hub in all three formats (`packages/wakewords`). A word someone
trained is added on Settings > Voice with the files they have. No format is required, but the page names the
devices that will not hear the word. `tutorials/wake-word` is the whole path, and `tutorials/devices` is the
device side.

### 7.5 Settings

A device owns its settings. Aurora only shows the ones the device lists in `settings` and passes the user's
changes on.

1. The manifest has the schema. `hello` and the `settings` message carry the current values, so a change on
   the device's own page shows on Aurora's card at once.
2. A change on Aurora's card sends `config {values}` with only the changed keys.
   - The device checks them against its schema and applies what it accepts.
   - It answers with `settings`: the values it now has.
3. The hub keeps the last values it saw, so the card shows them while the device is offline. The card is
   read-only then: changes are not queued for later.

## 8. Unpairing, revocation and loss

1. **From Aurora.** The admin page revokes the device. The hub adds its certificate serial to the revoked
   list, sends `unpair` if the device is connected, and closes the channel.
2. **From the device.** The device's page or reset button calls `adp.unpair()`. If connected, it sends
   `unpair` signed with its key, and the hub revokes. Then it deletes its certificate and pinned CA and
   returns to the pairing state.
3. **Device offline when revoked.** At its next connection it gets `revoked` instead of `welcome`, clears
   itself and returns to pairing. Its `on_unpaired` callback runs.
4. **Device reset to factory or lost.** Its certificate simply never comes back. The admin page shows
   "last seen". An optional auto-revoke after N days unseen is off by default.
5. **Renewal.** After 240 of its 365 days the device sends `renew` with a CSR for the same key, and the hub
   answers `renewed`. A device unseen for a whole year needs pairing again.

`unpair` signature: `sig = base64 ECDSA-P256(SHA-256("adp-v1-unpair" ‖ device_id ‖ id ‖ exp))` with the
sender's key. For hub → device the hub CA key signs it. The device ignores an unsigned or wrongly signed
`unpair`.

## 9. The `adp` package

One package, two sides.

```python
import adp

# A device
dev = adp.Device(kind="camera", name="Living room camera", ui="http://192.168.1.50:8091/",
                 store=adp.store.default("aurora-camera"))

@dev.tool("Turn the camera", risk="medium")
def turn(direction: adp.Enum("left", "right", "up", "down"), degrees: int = 30):
    ...
    return "turned"                        # str, dict, bytes(image) or adp.Content list

dev.event("motion", "Motion in view")
dev.on_answer(lambda text, audio: ...)     # answers to this device's ask()
dev.on_unpaired(lambda: ...)

dev.status()        # "unpaired" | "pairing" (with .code) | "connected" | "offline"
dev.pair("aurora.local")                   # starts pairing; dev.status().code is what its page shows
dev.ask("turn on the light")               # needs the ask scope
dev.emit("motion", {"zone": "door"})
dev.unpair()
dev.run()                                  # or: await dev.serve() inside an asyncio app
```

- `adp.web.pairing_html(dev)` is a ready HTML fragment (address field, code, status, unpair button) that a
  device drops into its own page.

```python
# The hub (used by Aurora itself)
hub = adp.Hub(store=..., port=8097)
hub.on_pending(lambda req: ...)            # req.code, req.kind, req.name, req.wants
hub.approve(pair_id, scopes=[...], tools={"turn": "allow"})
hub.revoke(device_id)
await hub.call(device_id, "turn", {"direction": "left"}, timeout=20)
hub.on_event(lambda device_id, name, data: ...)
hub.on_ask(lambda device_id, text: ...)
```

**Dependencies.** Kept small: `cryptography` and `websockets`. The standard `ssl` module does the TLS. The
core is asyncio, with a thread-run wrapper for synchronous apps.

**Layout.** `packages/adp/` in this repository until v1 is stable, then its own repository and PyPI release.

## 10. Migration from today's arms

1. The hub runs `adp.Hub` next to today's `/api/hub/seen` arms.
2. Aurora PC moves first. Its tools travel over the channel, and the inbound `/mcp` and `/pair` ports close.
   It moves in one step, with no side-by-side period (`adp-v1-level2.md` §7).
3. Then the camera arm, then the voice satellite (ESP32 C library), then the phone and web clients.
4. The old arm endpoints and tokens are removed when nothing uses them.

**Interim hardening** while the migration runs:
- PowerShell quoting fixes (`ps_quote`; done 2026-11-17)
- the `probe` op removed (done)
- a CSRF token on Aurora PC's local page
- token comparison with `compare_digest`

## 11. Out of scope for v1, listed so they are not forgotten

- **Prompt injection:** text from devices, web pages and mail reaching the brain. This is handled in the
  hub: marking untrusted content, and the `ask` permission level for risky tools.
- **A compromised device acting within its own scopes.** Scopes limit the damage; they cannot prevent it.
- **Same-user malware on a PC using that PC's device key.** OS-protected key storage makes this harder;
  Level 2 tickets keep it from reaching privileged actions without the brain.
- **Multiple users with different rights on one hub.**

## 12. Decisions (review 2026-11-17)

1. **Its own port, 8097.**
   - On a separate port the hub can ask every connection for a client certificate without touching the web
     page. Browsers on 8443 would otherwise show a "choose a certificate" box.
   - The asyncio WebSocket server stays apart from the web server.
   - The only cost is one more port in the firewall and the Tailscale rules.
2. **One user.** Aurora serves one person. A request carries no identity; it is attributed to the device it
   came from (the certificate of the channel), so the brain knows "from the phone, typed" or "from the
   living room satellite, spoken".
3. **Pairing starts on the device only.** Aurora never starts pairing or scans for devices.
   - A device that asks to pair shows up under "waiting to pair" on Aurora's Devices page, with its code.
   - Devices that are not asking do not appear at all.
   - mDNS is only used by devices to find the hub.
4. **Spoken answers in one piece** (2026-11-18). `answer` and `say` carry the whole audio, as today.
   Streams come later with the camera and the ESP32.
5. **A setting lives on the side it is about** (2026-11-18).
   - A device's settings (mic, speaker, wake word, a tool's own confirmation) belong to the device and show
     on Aurora's card too.
   - Aurora's choices (scopes, tool permissions, where it speaks) belong to Aurora and show read-only on the
     device's page.
6. **Aurora PC replaces the old way at once** (2026-11-18). No hub token is kept for a transition; Level 2
   comes with it.
7. **Installed apps, updated from the hub** (2026-11-18).
   - Aurora PC is an installed tray app on Windows, macOS and Linux.
   - The hub updates itself from the host with `update.sh`, mailcow style (§13).

## 13. Updates

The publisher (this project) signs every release with an **ECDSA P-256 release key** that stays offline.
Its public key is built into every first-party app and into the hub. Neither a hub nor a mirror can make an
update that a device accepts: the hub only carries it.

**The release manifest** (`release.json` next to every release on the project's release page):

```json
{"product": "aurora-pc", "version": "1.4.0", "channel": "stable",
 "files": [{"platform": "windows-x64", "name": "AuroraPC-1.4.0-x64.exe", "sha256": "…", "size": 48211234}],
 "min_hub": "1.3.0", "notes": "…", "sig": "<base64url ECDSA over the canonical JSON without sig>"}
```

**Devices.**
1. The hub checks for releases once a day. It verifies the signature and downloads the files of the
   products it has paired.
2. It sends `update {product, version, notes, size, sha256, release}` to the devices running that product.
3. The device downloads the file from the hub over its mTLS connection (`GET /adp/v1/file/<sha256>`).
4. The device checks the signature and the hash itself, and installs when its own update setting says so.
5. After the restart it reports the new `sw` in `hello`.

Third-party devices may ignore `update`.

**The hub** updates like mailcow, with `./update.sh` on the host:
1. shows the new version and its notes
2. backs up `state/`
3. pulls the release (git tag or images)
4. runs the migrations
5. runs `docker compose up -d` and a health check, and says how to roll back

The admin page only shows that an update exists. The container never updates itself.

**What holds from now on, so updates stay easy later:**
- Every state file carries a `schema` version, and the hub migrates old files at start.
- Program and data are kept apart (`adp-v1-level2.md` §6).
- `sw` is a real version (`aurora-pc 1.4.0`).
