<p align="center">
  <picture>
    <source media="(prefers-color-scheme: light)" srcset="logo/banner/light/banner-1280.png">
    <img alt="Project Aurora" src="logo/banner/dark/banner-1280.png" width="760">
  </picture>
</p>

# Project Aurora

A home assistant you talk to, built from one brain and any number of devices.

<p align="center">

https://github.com/user-attachments/assets/d0bd669a-cc23-4894-8daa-844b03c144fb

</p>

<p align="center">
  <img src="docs/images/hud-lights.webp" width="49%" alt="The home screen: the living room's lights and music after a spoken request">
  <img src="docs/images/hud-parcels.webp" width="49%" alt="The home screen: parcels from the user's mail in a card">
  <img src="docs/images/hud-pc-job.webp" width="49%" alt="A job running in the PC's browser in the background, its steps on the home screen">
  <img src="docs/images/hud-morning.webp" width="49%" alt="The morning summary">
</p>
<p align="center"><sub>The hub's home screen on any browser, tablet or TV. Sample data; the interface speaks English and Turkish.</sub></p>

- **Hub** (`hub/`) is the brain. It runs in Docker on a small home server; a Raspberry Pi is enough. It
  understands what you say, remembers, plans, keeps secrets away from the language model, and uses the
  tools of whatever devices and plugins are connected. It has no device of its own.
- **Aurora PC** (`pc/`) lets it use a Windows computer: sites, apps, the screen, and agents that work like
  a person.
- **The phone app** (`phone/`, Flutter) brings the HUD, notifications, push-to-talk and phone events.
- **Any other device** can join through the Aurora Device Protocol (`packages/adp`, [docs/adp-v1.md](docs/adp-v1.md)).
  It pairs once with a six-digit code, then talks to the hub over mutual TLS and lends it its tools. A camera,
  a voice satellite or a coffee machine bridge is a small program around `adp.Device`; see
  `packages/adp/examples/demo_device.py`.
- **A voice satellite** you can build (`devices/satellite`): an ESP32-S3 smart speaker from common hobby parts,
  with the wake word on the device, a 3D-printed case and its firmware. See [devices/satellite](devices/satellite).
- **Plugins.** Everything a device or the hub can do is a plugin: a folder with `plugin.json` and an MCP
  server. Any existing MCP server can be added as a plugin. See [docs/PLUGINS.md](docs/PLUGINS.md).

```mermaid
flowchart LR
  subgraph home["Your home network"]
    hub["<b>Hub</b><br/>brain, memory, vault,<br/>schedules, plugins"]
    pc["Aurora PC<br/>apps, browser, screen"]
    phone["Phone app"]
    sat["Voice satellite<br/>(ESP32)"]
    cam["Camera"]
    screen["Screens<br/>(the HUD in a browser)"]
    ha["Home Assistant"]
  end
  you((You)) -- "Hey Jarvis…" --> sat & pc & phone
  pc & phone & sat & cam <-- "ADP: mutual TLS" --> hub
  screen <-- HTTPS --> hub
  hub --> ha
  hub -- "OpenAI-compatible API" --> llm[("Language model")]
```

Status: in daily use by its author and still changing quickly. Expect rough edges. Aurora speaks and shows its
pages in English and Turkish; a language is one folder of JSON files (`packages/lang/locales`).

| Part | Status |
|---|---|
| Hub on a Raspberry Pi in Docker | in daily use |
| Hub on Windows (`AuroraSetup.exe`, a service or Docker Desktop) | tested on a clean Windows |
| Hub on Linux as a service (`install.sh --service`) | tested in a Debian container, not yet on a real Pi |
| Aurora PC on Windows | in daily use |
| Aurora PC on Linux (Ubuntu/GNOME) | experimental: tested in a container, no screen tools yet |
| Aurora PC on macOS | not yet |
| Phone app | experimental: Android emulator only; iOS untested |
| Voice satellite (`devices/satellite`, ESP32-S3) | in daily use (one unit) |
| Your own devices (`packages/adp`) | the protocol is stable; `packages/adp/examples` has a demo device |

Aurora is for one home. Keep its ports on the home network: do not forward them on the router, and reach home
from outside through a VPN (WireGuard, Tailscale). See [SECURITY.md](SECURITY.md) for what it protects against.

## Try it first (no hardware)

A demo runs the real hub with a made-up home (lights, music, heating, mail, parcels, a calendar) on your computer:
Docker and a language model of your own (any OpenAI-compatible endpoint, or Ollama with no key) are all it needs.

```sh
git clone https://github.com/kemkum53/project-aurora && cd project-aurora
cp demo/.env.example demo/.env      # put your model in it
docker compose -f demo/docker-compose.yml up --build
```

Then open http://localhost:8090/aurora?k=aurora-demo and type "dim the living room to 30%". More in [demo/](demo).

<p align="center"><img src="docs/images/demo-home.webp" width="80%" alt="The demo's home screen: lights, music, the calendar, climate and parcels of a made-up home"></p>

## Install

Everyone installs the **hub** first, on the computer that will be Aurora's home: a Raspberry Pi, a server, or
your only PC. It can run in Docker or as a service without Docker.

| The hub's computer | How | Docker | Service (no Docker) |
|---|---|---|---|
| Linux (Raspberry Pi, a server, a desktop) | `./install.sh` from a copy of this repository | `--docker` | `--service` (systemd) |
| Windows | `AuroraSetup.exe` from the [Releases](../../releases) page | Docker Desktop | a Windows service |
| macOS | `./install.sh --docker` | yes | work in progress |

```sh
git clone <this repository> aurora && cd aurora
./install.sh                # asks: Docker or service, the address, language, memory, voice, HTTPS
./install.sh --update       # later: new code; settings, memory and devices stay
./install.sh --uninstall    # asks whether to keep the data
```

- **Docker:** the hub and its services (memory, the Piper voice, SearXNG search) are containers. Settings are
  in `aurora.conf`, data in `state/`, `memory/` and `tls/` next to it.
- **Service:** the hub runs as `aurora-hub` (systemd) from `/opt/aurora`, its data is in `/var/lib/aurora`. Memory
  and voice run as its own child processes; web search uses DuckDuckGo (SearXNG needs Docker).

Step by step, with the Windows network settings and what Docker Desktop cannot do:
[tutorials/install](tutorials/install).

At the end it prints the address and the one-time setup code (also in the hub's log). Open
`https://<server>:8443` (or `http://<server>:8090` when you chose no HTTPS) and enter it. With HTTPS the hub has
this one port, for HTTPS and plain HTTP. The setup wizard then asks for:
- the assistant's name
- a language model (any OpenAI-compatible endpoint)
- optionally, Home Assistant

<p align="center">
  <img src="docs/images/settings-overview.webp" width="49%" alt="The hub's settings: overview">
  <img src="docs/images/pc-overview.webp" width="49%" alt="Aurora PC's page: overview">
</p>
<p align="center"><sub>The hub's settings (left) and Aurora PC's page (right).</sub></p>

Then add devices. A new device asks the hub to pair. Compare the six-digit code on the device's own page
with the one in **Settings > Devices**, and approve it there.

### A PC

Aurora PC lets the hub use a computer: Windows, and Linux desktops (Ubuntu/GNOME first, without the screen tools
yet; macOS is in progress). On Linux run `pc/install/install.sh` as the desktop's user (see
[tutorials/install](tutorials/install)). On Windows run `AuroraSetup.exe` from the Releases page. It is not code
signed yet, so Windows SmartScreen asks first: **More info > Run anyway**. It offers:
- **The hub and this PC:** one computer for everything. The PC pairs with the hub by itself, no code to compare.
- **Only this PC:** for every other computer. Open Aurora PC from the Start menu, find the hub in **Connection**
  and pair.

Plugins and capabilities can be switched on and off on Aurora PC's page: seeing the screen, PowerShell, power, and
so on.

The setup shows each step with its time and the log's last lines. Settings > Apps then lists **Aurora Hub** and
**Aurora PC**, each removed on its own.

Without the wizard: `AuroraSetup.exe /VERYSILENT /ROLE=both|hub|pc /MODE=service|docker /AURORALANG=en|tr`
(also `/NOMEMORY`, `/NOVOICE`, `/NOHTTPS`). To build it yourself: `install/windows/build.ps1` (Node.js, uv and
Inno Setup 6.7).

### What it needs

| | Minimum | Better |
|---|---|---|
| The hub | 4 CPU cores, 4 GB RAM (a Raspberry Pi 5 works), 10 GB free disk | 8 GB RAM, an SSD |
| The hub with Aurora PC on one Windows computer | a 4-core CPU from the last 6-8 years, 8 GB RAM, 15 GB free disk | 16 GB RAM |
| A graphics card | not needed: speech recognition runs on the CPU | an NVIDIA card with 6 GB or more for the large Whisper model |
| A language model | an API key (OpenRouter's free models work, with a daily limit) | a paid key, or your own server (Ollama) |

An NVIDIA card with 4 GB (a GTX 1650) gets the small Whisper model; a card that cannot run it falls back to the CPU
by itself (see [docs/errors.md](docs/errors.md), AUR-202). The first install downloads Python and its packages: a
few hundred MB, and about 2 GB more for Aurora PC with an NVIDIA card.

### When something goes wrong

The hub's **Settings > Problems** lists what went wrong, each with a code (AUR-xxx) and what to do; every code is
explained in [docs/errors.md](docs/errors.md). **Download diagnostics** there gives one text file with what someone
helping you needs (keys and passwords masked). On Windows, when the hub does not start at all:
`install/windows/diagnose.ps1` ([tutorials/install](tutorials/install#when-the-hub-does-not-start)).

| Code | In short |
|---|---|
| AUR-1xx | The hub itself: 101 stopped and was started again, 102 could not start |
| AUR-2xx | Speech recognition: 201 could not load, 202 the graphics card failed so it runs on the CPU, 203 not installed |
| AUR-3xx | Services: 301 memory keeps stopping, 302 voice keeps stopping, 303 a service is not installed |
| AUR-4xx | The language model: 401 key refused, 402 limit used up, 403 cannot be reached, 404 answered with an error, 405 not set up |

Opening an issue? Pick **Problem** and give the code; attaching the diagnostics file helps most.

## Layout

```
hub/app/            brain.py (the assistant), hub.py (devices, conversation), adpbridge.py (ADP),
                    mcphost.py (MCP client, plugin host), web.py (API, HUD, settings, setup),
                    builtin/ (memory, schedules, location, vault, Home Assistant),
                    plugins/ (built in: web search), static/ (icons, the service worker)
pc/                 Aurora PC (Windows, Linux): agent.py (the app), system.py (what differs), adplink.py, browserlink.py,
                    plugins/ (built in: windows or linux, agents, browser: the extension for Zen, Firefox, Chrome,
                    Edge and Brave), install/ (installer), voices/ (the voice pack)
store/              plugins that do not come with Aurora, to add later: pc/ (obs, steam), hub/ (mail)
install/windows/    AuroraSetup.exe: the hub (service or Docker Desktop), this PC, or both; install.sh is Linux's
web/                the React pages: Aurora PC's page, the hub's home screen and settings
phone/              the Flutter phone app
devices/satellite/  the ESP32-S3 voice satellite: firmware, parts, wiring, the printable case
packages/adp/       the Aurora Device Protocol (Python package aurora-adp)
packages/plugin/    aurora_plugin.py, the kit for plugins in Python (hub and PC)
packages/lang/      language packs
packages/stt/       shared speech-to-text helper
packages/wakewords/ Aurora's own "Hey Aurora" wake word, in every device's format (in development)
docs/               ARCHITECTURE.md (start here), PLUGINS.md, SCREEN.md (panels), adp-v1.md (the protocol), VOICE-ENGINES.md
tutorials/          step by step: your own wake word, voice, device and plugin
tools/              tests and probes; wakeword/ and voice/ train the models
```

## Make it your own

[`tutorials/`](tutorials) has step-by-step guides. You can train a wake word ("Hey Nova") or a voice and add
it on Settings > Voice without code. You can also build a device (a satellite, a camera, a sensor) that pairs
with Aurora and gets the wake word's model from the hub.

## Tests

Most tests are plain scripts that print `ok`/`FAIL` lines and end with `all passed`:

```sh
python tools/test_hub.py                       # likewise test_vault, test_mail, test_mcp, ...
(cd pc && python ../tools/test_taskscripts.py) # the PC tests that import pc/ modules run from pc/
(cd packages/adp && python -m pytest tests)
(cd web && npm ci && npm run typecheck)
```

GitHub Actions runs the same on every push (`.github/workflows/tests.yml`).

## Contributing and security

See [CONTRIBUTING.md](CONTRIBUTING.md). Please report security problems privately, as described in
[SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE). `hub/app/static/marked.min.js` (MIT) keeps its own licence.

**Wake word:** Aurora wakes to **Hey Jarvis** by default. Its own "Hey Aurora" ships too, but it is still in
development: it misses too often in a real, noisy room. We recommend Hey Jarvis, Alexa, Hey Mycroft or Hey
Rhasspy for everyday use; see [packages/wakewords](packages/wakewords/README.md).

The "Hey Aurora" wake word models in `packages/wakewords` are **CC BY-NC-SA 4.0**, not MIT: they learned from
openWakeWord's and microWakeWord's non-commercial negative data. Using them at home is fine; a commercial
product needs another wake word (any openWakeWord model can be chosen in the settings) or a model trained on
openly licensed data. See [packages/wakewords/README.md](packages/wakewords/README.md#license).

Sysinternals Autologon is not included. Aurora PC downloads it from Microsoft when the user turns on
automatic sign-in, and checks its signature.
