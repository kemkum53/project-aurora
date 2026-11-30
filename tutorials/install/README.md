# Installing Aurora

Every home has one **hub**: Aurora's brain. Install it first, on a computer that is on whenever you use Aurora (a
Raspberry Pi, a small server, or your only PC). When the hub stops, Aurora stops: the phone, the satellites and the
other PCs cannot reach it.

| The hub's computer | Docker | Without Docker (a service) |
|---|---|---|
| Linux (Raspberry Pi, a server, a desktop) | `./install.sh --docker` | `./install.sh --service` (systemd) |
| Windows | `AuroraSetup.exe` > Docker Desktop | `AuroraSetup.exe` > Windows service (recommended) |
| macOS | `./install.sh --docker` | work in progress |

**Aurora PC** is Aurora using a computer: its apps, sites, sound, notifications and AI agents.
- **On the hub's own computer,** the hub install offers it in the same go and pairs it without a code.
- **Every other computer** installs it on its own (below).

<p align="center">
  <img src="../../docs/images/settings-services.webp" alt="The hub settings: its services" width="49%">
  <img src="../../docs/images/pc-connection.webp" alt="Aurora PC paired with the hub" width="49%">
</p>
<p align="center"><sub>After the install: the hub’s services in its settings (left), Aurora PC paired with the hub (right).</sub></p>

| | Windows | Linux (Ubuntu/GNOME first) | macOS |
|---|---|---|---|
| Install | `AuroraSetup.exe` > "Only this PC" | `pc/install/install.sh`, as the desktop's user | in progress |
| Sites, apps, sound and media, notifications, lock/sleep | yes | yes | |
| The browser extension, AI agents (Claude Code, Codex) | yes | yes | |
| Seeing the screen, the mouse and keyboard | yes | in progress | |
| The admin helper (approving UAC, typing on the lock screen) | yes | not on Linux | |

At the end, every install shows the hub's address and a one-time **setup code**. Open the address and enter the
code. The setup wizard then asks for the assistant's name, a language model and, optionally, Home Assistant.

## Linux

```sh
git clone <this repository> aurora && cd aurora
./install.sh                # asks: Docker or service, the address, language, memory, voice, HTTPS
./install.sh --update       # later: new code; settings, memory and devices stay
./install.sh --uninstall    # asks whether to keep the data (--purge deletes it without asking)
```

| | Docker | Service |
|---|---|---|
| Needs | Docker with the Compose plugin | Python 3.11+, systemd (python3-venv and ffmpeg are installed if missing) |
| The code | this folder | `/opt/aurora` |
| The data | `state/`, `memory/`, `tls/` in this folder | `/var/lib/aurora` (the `aurora` user only) |
| Web search | SearXNG (or DuckDuckGo if you leave it out) | DuckDuckGo |
| The log | `docker compose logs hub` | `journalctl -u aurora-hub -f` |

### Aurora PC on Linux

On the hub's own desktop, `./install.sh` asks at the end whether to install Aurora PC there too (`--pc` says yes up
front), and pairs it without a code. On any other Linux desktop:

```sh
pc/install/install.sh                       # as the user who signs in to the desktop (it asks for sudo once)
pc/install/install.sh --uninstall [--purge] # --purge also removes its settings and the device key
```

- **System packages:** it installs what is missing, with sudo. These are the microphone's PortAudio, the tray icon's
  AppIndicator and PyGObject, `notify-send`, `playerctl`, `xdg-utils`, `curl` and `xz-utils`.
- **The settings page:** it builds it with Node.js. Without Node.js 20 or newer on the system, it fetches Node.js for
  the build and removes it afterwards.
- **Where things go:** the code and Python in `~/.local/lib/aurora-pc`; settings, the device key, plugins and logs
  in `~/.local/share/aurora-pc`.
- **Starting:** it starts at sign-in (`~/.config/autostart/aurora-pc.desktop`). "Aurora PC" in the app grid opens its
  page at `http://127.0.0.1:8790/`.
- **Pairing:** on its page, open Connection, find the hub and pair.

What it uses on the desktop:
- `xdg-open` for sites and files;
- `gtk-launch` with the desktop's own app list;
- `playerctl` for the media keys of any MPRIS player;
- `wpctl` (PipeWire) or `pactl` (PulseAudio) for the volume;
- `notify-send`, `loginctl` and `systemctl` for notifications, lock and sleep.

## Windows

Build the setup with `install\windows\build.ps1` (needs Inno Setup 6) and run `AuroraSetup-<version>.exe`. It asks:
1. **What to install:** the hub and this PC, only the hub, or only this PC.
2. **How the hub runs:** a Windows service or Docker Desktop (see below).
3. **Options:** long-term memory, spoken replies, HTTPS, Aurora's language.

While it installs, the page lists the steps (the runtime, Python, the packages, the files, the start, pairing)
with the time the current one has taken and the last lines of its log. The first install downloads a few hundred
MB; Aurora PC on a computer with an NVIDIA card adds about 2 GB of CUDA libraries for speech recognition. When a
step fails, the last page says which and why, with a button that opens the log.

The last page shows the address and the setup code, and opens the setup in the browser.

**Uninstalling:** Settings > Apps lists **Aurora Hub** and **Aurora PC** separately. Removing the hub asks whether
to keep Aurora's data; removing the PC keeps its settings in your user folder. When the last of the two is gone,
the setup's own files go too.

### A Windows service or Docker Desktop?

| | Windows service (recommended) | Docker Desktop |
|---|---|---|
| Needs | nothing else | Docker Desktop, installed and running |
| Runs | at boot, before anyone signs in (account `LocalService`) | only while a user is signed in and Docker Desktop runs |
| Finds the phone on the Wi-Fi (at home or away) | yes | **no** |
| Wakes PCs (Wake-on-LAN) | yes | **no** |
| Web search | DuckDuckGo | DuckDuckGo |
| The data | `%ProgramData%\Aurora\hub` (administrators only) | Docker volumes `aurora-state`, `aurora-tls`, `aurora-memory`, ... |

**Why Docker Desktop cannot do two things.** Docker Desktop runs its containers in a small virtual machine behind its
own network. The hub's ports are published to Windows, so the phone, devices and PCs still reach the hub. But the hub
cannot see the home network itself:
- It cannot look for the phone on the Wi-Fi.
- It cannot send the broadcast that wakes a PC.

If you need either, choose the Windows service. On Linux, Docker uses the host's network and has neither limit.

**Docker Desktop must start with Windows.** In Docker Desktop's Settings > General, turn on "Start Docker Desktop
when you sign in". The hub then starts again by itself (`restart: unless-stopped`), but only after a user has signed
in.

### Network access

Other devices must reach the hub over the home network. What the setup does, and what you may have to do:

1. **The network must be "Private".** The setup opens the hub's ports in the Windows firewall for private networks
   only. If Windows treats your home network as "Public", phones and devices cannot connect.
   - **To change it:** Settings > Network & internet > Wi-Fi (or Ethernet) > your network > Network profile type >
     Private.
   - **To check it in PowerShell:** `Get-NetConnectionProfile` shows `NetworkCategory`.
2. **The firewall.**
   - **Windows service:** the setup adds the rule "Aurora hub" for TCP 8090 and 8443 (the web) and 8097 (devices).
     It allows only the hub's own Python.
   - **Another firewall** (from an antivirus) needs the same ports opened by hand.
   - **Docker Desktop:** Windows may ask once whether Docker Desktop may use the network. Allow it on private
     networks.
3. **A fixed address.** The phone, the devices and the HTTPS certificate use the hub's address on the home network.
   In your router, reserve the computer's address ("DHCP reservation", by its MAC address), so it does not change.
   - **If it changed anyway (Windows service):**
     1. As an administrator, delete `server.crt` and `server.key` in `%ProgramData%\Aurora\hub\tls`.
     2. Run the setup again. It makes a new certificate for the new address.
     3. Trust the new certificate on the phone (step 5).
4. **Free ports.** The setup stops with a message if another program already listens on the hub's port (8443 or
   8090) or on 8097, and names that program. Stop that program, or choose the other HTTPS option: with HTTPS the
   web is on 8443, without it on 8090.
5. **HTTPS on the phone.** The phone app's microphone needs HTTPS.
   - On each phone, open `http://<hub address>:8443/aurora-ca.crt` once and trust that certificate. On an iPhone,
     Settings > General > About > Certificate Trust Settings.
   - The certificate comes from the hub's own home CA. It is made on the hub; no outside service is involved.
6. **Sleep.** A sleeping computer is an absent hub. If this computer is Aurora's hub, set its sleep to "Never"
   (Settings > System > Power), at least while plugged in.

### When the hub does not start

In PowerShell **as administrator**:

```powershell
irm https://raw.githubusercontent.com/kemkum53/project-aurora/main/install/windows/diagnose.ps1 | iex
```

It changes nothing. It writes `aurora-diagnose.txt` on the desktop: the computer (CPU, graphics card), the setup's
log, the service, the ports, the hub's and its services' last log lines, Windows' crash records for the hub's
Python, and Docker's state. Send that file with your question. It has no keys or passwords.

When the hub runs but something does not work, its **Settings > Problems** page says what, with a code
([docs/errors.md](../../docs/errors.md)), and **Download diagnostics** there gives the same kind of file.

### Where things are (Windows service)

| What | Where |
|---|---|
| The service | "Aurora hub" (`AuroraHub`) in `services.msc` |
| The code and Python | `C:\Program Files\Aurora Hub` |
| Settings, devices, the vault, memory | `%ProgramData%\Aurora\hub` (administrators only) |
| The hub's log | `%ProgramData%\Aurora\hub\state\logs\hub.log` (the service wrapper's: `%ProgramData%\Aurora\hub\logs`) |
| The setup's log | `%ProgramData%\Aurora\hub-install.log` |
| Aurora PC | `C:\Program Files\Aurora PC`; the user's part in `%LOCALAPPDATA%\Aurora` |
