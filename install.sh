#!/usr/bin/env bash
# Install the Aurora hub on Linux (a Raspberry Pi, a server, a desktop). Run it from a copy of the repository:
#
#   ./install.sh                 asks everything
#   ./install.sh --docker        the hub and its services in Docker (docker compose)
#   ./install.sh --service       the hub as a systemd service, without Docker (needs sudo)
#   ./install.sh --update        new code for the installed hub (either way); settings and data stay
#   ./install.sh --uninstall     remove it (asks whether to keep the data; --purge deletes it without asking)
#
# Questions can be answered up front: --address IP --language tr --https|--no-https --memory|--no-memory
# --voice|--no-voice --search|--no-search (Docker only) --pc|--no-pc (Aurora PC on this desktop too)
# --yes (take the defaults, ask nothing).
# Windows has its own setup (AuroraSetup.exe); macOS can run the hub with --docker.
set -euo pipefail
REPO="$(cd "$(dirname "$0")" && pwd)"
PIPED=0; [[ $0 == bash || $0 == -bash || $0 == sh ]] && PIPED=1     # curl ... | bash: answers come from the terminal
cd "$REPO"

# where a service install puts things
OPT=/opt/aurora                  # the code (app/) and its Python (venv/)
DATA=/var/lib/aurora             # state/, tls/, memory/ (paths.py: AURORA_DATA)
ETC=/etc/aurora                  # aurora.conf: the settings read at start
UNIT=/etc/systemd/system/aurora-hub.service
SVC_USER=aurora

MODE="" ACTION=install YES=0 PURGE="" PC="" ADDRESS="" LANGUAGE="" HTTPS="" MEMORY="" VOICE="" SEARCH=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --docker) MODE=docker ;;
    --service) MODE=service ;;
    --update) ACTION=update ;;
    --uninstall) ACTION=uninstall ;;
    --configure-only) ACTION=configure ;;
    --yes|-y) YES=1 ;;
    --purge) PURGE=y ;;
    --pc) PC=y ;;            --no-pc) PC=n ;;
    --address) ADDRESS="$2"; shift ;;
    --language) LANGUAGE="$2"; shift ;;
    --https) HTTPS=y ;;      --no-https) HTTPS=n ;;
    --memory) MEMORY=y ;;    --no-memory) MEMORY=n ;;
    --voice) VOICE=y ;;      --no-voice) VOICE=n ;;
    --search) SEARCH=y ;;    --no-search) SEARCH=n ;;
    -h|--help) sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown option: $1 (see --help)"; exit 2 ;;
  esac
  shift
done

# ---- helpers -----------------------------------------------------------------------------------------------
say() { printf '\n\033[1;35m%s\033[0m\n' "$*"; }
die() { printf '\033[1;31m%s\033[0m\n' "$*" >&2; exit 1; }
tty_read() {   # stdin when it is a terminal or a pipe of answers; the terminal when the script came through a pipe
  local __v=""
  if [[ -t 0 ]]; then read -r __v || true
  elif [[ $PIPED == 1 ]] && { : </dev/tty; } 2>/dev/null; then read -r __v </dev/tty || true
  else read -r __v || true; fi
  echo "$__v"
}
ask() {        # ask <question> <default>
  if [[ $YES == 1 ]]; then echo "$2"; return; fi
  printf '%s [%s]: ' "$1" "$2" >&2; local a; a=$(tty_read); echo "${a:-$2}"
}
yes_no() {     # yes_no <question> <default y|n> [preset y|n]
  local a="${3:-}"
  if [[ -z $a ]]; then
    if [[ $YES == 1 ]]; then a=$2; else printf '%s [%s]: ' "$1" "$2" >&2; a=$(tty_read); a=${a:-$2}; fi
  fi
  [[ "${a,,}" == y* ]]
}
choose() {     # choose <question> <default> <option>... -> the chosen option
  local q=$1 d=$2; shift 2
  if [[ $YES == 1 ]]; then echo "$d"; return; fi
  local i=1 o; for o in "$@"; do printf '  %d) %s\n' "$i" "$o" >&2; i=$((i + 1)); done
  printf '%s [%s]: ' "$q" "$d" >&2; local a; a=$(tty_read); a=${a:-$d}
  if [[ $a =~ ^[0-9]+$ ]] && ((a >= 1 && a <= $#)); then echo "${!a}"; else echo "$a"; fi
}
sudo_() { if [[ $EUID == 0 ]]; then "$@"; else sudo "$@"; fi; }
have() { command -v "$1" >/dev/null 2>&1; }
free_port() {   # the first port from $1 up that nothing on this computer listens on
  local p=$1
  while (exec 3<>"/dev/tcp/127.0.0.1/$p") 2>/dev/null; do p=$((p + 1)); done
  echo "$p"
}
os_name() { uname -s; }

ip_guess() {
  if have ip; then ip route get 1.1.1.1 2>/dev/null | awk '{for (i=1;i<NF;i++) if ($i=="src") print $(i+1)}' | head -n1
  elif have ipconfig; then ipconfig getifaddr en0 2>/dev/null || true; fi
}

installed_mode() {   # what is installed already: service | docker | ""
  if [[ -f $UNIT ]]; then echo service
  elif [[ -f $REPO/aurora.conf ]]; then echo docker
  else echo ""; fi
}

voice_for() { case "$1" in tr) echo tr_TR-dfki-medium ;; *) echo en_US-lessac-medium ;; esac; }

wait_setup_code() {  # wait_setup_code <state dir> <web address> [sudo]
  local f="$1/setup_code.txt" i
  for i in $(seq 1 90); do
    if ${3:+sudo_} test -s "$f" 2>/dev/null; then break; fi
    sleep 2
  done
  echo
  if ${3:+sudo_} test -s "$f" 2>/dev/null; then
    say "Aurora is running. Open $2 and enter the setup code: $(${3:+sudo_} cat "$f")"
  else
    say "Aurora is starting. Open $2; the setup code is in the hub's log."
  fi
}

pair_local() {   # pair_local <state dir>: approve Aurora PC's pairing request on this computer's hub (no code)
  local token
  token=$(sudo_ cat "$1/aurora.json" 2>/dev/null | python3 -c 'import json,sys; print(json.load(sys.stdin).get("hub_token",""))' 2>/dev/null)
  [[ -n $token ]] || { echo "The hub's key was not found: approve this PC on Settings > Devices."; return; }
  python3 - "$token" "$(hostname)" <<'EOF'
import json, socket, sys, time, urllib.request
token, host = sys.argv[1], sys.argv[2].lower()
def call(path, body=None):
    for base in ("http://127.0.0.1:8443", "http://127.0.0.1:8090"):
        try:
            req = urllib.request.Request(base + path, json.dumps(body).encode() if body is not None else None,
                                         {"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=10) as r:
                return json.load(r)
        except OSError:
            continue
    return None
own = {"127.0.0.1", "::1"}
try:
    own |= {a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None)}
except OSError:
    pass
for _ in range(60):
    st = call("/api/hub/adp") or {}
    mine = [r for r in st.get("pending") or [] if r.get("kind") == "pc" and r.get("state") == "pending"
            and r.get("age_s", 999) < 600 and (r.get("source") in own or str(r.get("name", "")).lower() == host)]
    if len(mine) > 1:
        sys.exit(print("More than one PC asks to pair: approve this one on Settings > Devices."))
    if mine:
        r = call("/api/hub/adp/approve", {"pair_id": mine[0]["pair_id"]}) or {}
        sys.exit(print(f"This PC is paired with the hub as {r['device_id']}." if r.get("ok") else
                       f"Pairing: {r.get('error') or 'no answer'}: approve it on Settings > Devices."))
    time.sleep(2)
print("Aurora PC did not ask to pair yet: approve it on Settings > Devices when it does.")
EOF
}

pc_step() {    # pc_step <the hub's state dir>
  echo
  if [[ $(os_name) != Linux || -z ${DISPLAY:-}${WAYLAND_DISPLAY:-} || $EUID == 0 ]]; then
    echo "Aurora PC (Aurora using a computer: its apps, sound, notifications) runs on Windows and on a Linux desktop."
    echo "On Windows: AuroraSetup.exe > 'Only this PC'. On a Linux desktop, as its user: pc/install/install.sh"
    return
  fi
  yes_no "Install Aurora PC on this computer too (apps, sound, notifications; the screen tools are Windows only)?" y "${PC:-}" || return 0
  "$REPO/pc/install/install.sh" --pair-hub 127.0.0.1 && pair_local "$1"
}

# ---- questions shared by both ways -------------------------------------------------------------------------
questions() {
  say "Aurora hub setup"
  ADDRESS=${ADDRESS:-$(ask "This machine's address on the home network" "$(ip_guess || true)")}
  [[ -n $ADDRESS ]] || ADDRESS=127.0.0.1
  LANGUAGE=${LANGUAGE:-$(ask "Language (en, tr)" "en")}
  yes_no "Long-term memory (notes)?" y "$MEMORY" && MEMORY=y || MEMORY=n
  yes_no "Spoken replies (Piper voice, about 150 MB; without it text only)?" y "$VOICE" && VOICE=y || VOICE=n
  if [[ $MODE == docker ]]; then
    yes_no "Web search with SearXNG (without it: DuckDuckGo)?" y "$SEARCH" && SEARCH=y || SEARCH=n
  fi
  yes_no "HTTPS on the home network (the phone's microphone needs it)?" y "$HTTPS" && HTTPS=y || HTTPS=n
  TZ_NAME=$(cat /etc/timezone 2>/dev/null || timedatectl show -p Timezone --value 2>/dev/null || echo UTC)
}

web_address() { if [[ $HTTPS == y ]]; then echo "https://$ADDRESS:8443"; else echo "http://$ADDRESS:8090"; fi; }

# ---- Docker --------------------------------------------------------------------------------------------------
docker_config() {
  local profiles=() p
  [[ $MEMORY == y ]] && profiles+=(memory)
  [[ $SEARCH == y ]] && profiles+=(search)
  [[ $VOICE == y ]] && profiles+=(voice)
  p=$(IFS=,; echo "${profiles[*]-}")
  local search_port=8080
  # another SearXNG (or anything) may already have 8080: then the next free port, and the hub is told
  [[ $SEARCH == y ]] && search_port=$(free_port 8080)
  if [[ -f aurora.conf ]]; then cp aurora.conf "aurora.conf.bak-$(date +%Y%m%d%H%M%S)"; fi
  cat > aurora.conf <<EOF
# Aurora settings for docker compose (written by install.sh $(date -Iseconds)).
# Change the services here, then: ./install.sh --update
AURORA_MODE=docker
COMPOSE_PROJECT_NAME=aurora
COMPOSE_PROFILES=${p}
HUB_URL=$(web_address | sed 's#^https://#http://#')
TZ=${TZ_NAME}
LANGUAGE=${LANGUAGE}
SEARCH_PORT=${search_port}
SEARXNG=http://127.0.0.1:${search_port}
PIPER_VOICE=$(voice_for "$LANGUAGE")
# Optional fallback speech recognition (add whisper to COMPOSE_PROFILES): the hub has its own.
WHISPER_MODEL=base-int8
EOF
  chmod 600 aurora.conf
  ln -sf aurora.conf .env
  mkdir -p state memory memory-config tls voice
  if [[ $SEARCH == y && ! -f searxng/settings.yml ]]; then
    mkdir -p searxng
    cat > searxng/settings.yml <<EOF
use_default_settings: true
server:
  secret_key: "$(head -c 32 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 40)"
  limiter: false
  bind_address: "0.0.0.0"
search:
  formats: [html, json]
EOF
  fi
}

docker_firstrun() {   # the vault key and the certificate, made inside the hub's image (no Python needed here)
  local args=(python3 firstrun.py --tls /tls)
  [[ $HTTPS == y ]] && args+=(--https "$ADDRESS")
  docker run --rm -v "$REPO/tls:/tls" aurora-hub "${args[@]}" >/dev/null
}

docker_install() {
  have docker || die "Docker is not installed. Install it (https://docs.docker.com/engine/install/) or use --service."
  docker compose version >/dev/null 2>&1 || die "The Docker Compose plugin is missing (docker compose)."
  questions
  docker_config
  [[ $ACTION == configure ]] && { say "aurora.conf written. Start with: docker compose up -d"; return; }
  say "Building the hub (a few minutes on a Raspberry Pi)"
  docker compose build hub
  docker_firstrun
  docker compose up -d --remove-orphans
  wait_setup_code "$REPO/state" "$(web_address)" sudo
  pc_step "$REPO/state"
}

docker_update() {
  if [[ -d .git ]]; then git pull --ff-only; fi
  docker compose pull --ignore-buildable --quiet
  docker compose build --pull hub
  docker compose up -d --remove-orphans
  docker image prune -f >/dev/null
  say "Aurora is up to date."
}

docker_uninstall() {
  docker compose down --remove-orphans || true
  if yes_no "Delete Aurora's data too (settings, memory, devices, the vault)?" n "$PURGE"; then
    sudo_ rm -rf state memory memory-config tls voice searxng aurora.conf .env
    say "Aurora and its data are removed."
  else
    say "Aurora is stopped; its data stays in $REPO (state, memory, tls)."
  fi
}

# ---- service (systemd, no Docker) --------------------------------------------------------------------------
service_packages() {
  local need=()
  have python3 || need+=(python3)
  python3 -c 'import venv, ensurepip' 2>/dev/null || need+=(python3-venv)
  have ffmpeg || need+=(ffmpeg)
  have curl || need+=(curl)
  have xz || need+=(xz-utils)                                    # the Node.js download for the pages
  compgen -G "/usr/lib/*/libatomic.so.1" >/dev/null || need+=(libatomic1)
  if ((${#need[@]})); then
    say "Installing ${need[*]}"
    if have apt-get; then sudo_ apt-get update -qq && sudo_ apt-get install -y -qq --no-install-recommends "${need[@]}"
    elif have dnf; then sudo_ dnf install -y "${need[@]/python3-venv/python3}"
    elif have pacman; then sudo_ pacman -S --noconfirm "${need[@]/python3-venv/python}"
    else die "Install these first: ${need[*]}"; fi
  fi
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || die "Python 3.11 or newer is needed."
}

build_web() {        # the hub's pages (web/, React) into web/dist/{hud,settings}; Node.js 20+ is fetched when missing
  local node_tmp="" arch ver
  if ! { have node && [[ $(node -p 'process.versions.node.split(".")[0]') -ge 20 ]]; }; then
    arch=$(uname -m); case "$arch" in x86_64) arch=x64 ;; aarch64) arch=arm64 ;; armv7l) arch=armv7l ;; esac
    node_tmp=$(mktemp -d)
    say "Fetching Node.js to build the hub's pages (removed afterwards)"
    ver=$(curl -fsSL https://nodejs.org/dist/index.json |
      python3 -c "import json,sys; print(next(r['version'] for r in json.load(sys.stdin) if r['lts']))")
    curl -fsSL "https://nodejs.org/dist/$ver/node-$ver-linux-$arch.tar.xz" | tar -xJ -C "$node_tmp" --strip-components=1
    export PATH="$node_tmp/bin:$PATH"
  fi
  say "Building the hub's pages"
  (cd "$REPO/web" && { [[ -d node_modules ]] || npm ci --no-audit --no-fund --loglevel=error; } && npm run --silent build:hub)
  [[ -z $node_tmp ]] || rm -rf "$node_tmp"
}

service_code() {      # the same layout as the Docker image's /app
  local app=$OPT/app
  sudo_ mkdir -p "$app"
  sudo_ rm -rf "$app.new" && sudo_ mkdir -p "$app.new"
  sudo_ cp -r "$REPO/hub/app/." "$app.new/"
  sudo_ cp -r "$REPO/packages/adp/adp" "$app.new/adp"
  sudo_ cp "$REPO/packages/stt/aurora_stt.py" "$REPO/packages/plugin/aurora_plugin.py" \
    "$REPO/packages/lang/aurora_lang.py" "$app.new/"
  sudo_ cp -r "$REPO/packages/lang/locales" "$app.new/locales"
  sudo_ mkdir -p "$app.new/wakewords"
  sudo_ cp "$REPO"/packages/wakewords/*.onnx "$REPO"/packages/wakewords/*.tflite "$REPO"/packages/wakewords/*.json \
    "$app.new/wakewords/" 2>/dev/null || true
  if [[ -f $REPO/web/dist/hud/index.html && -f $REPO/web/dist/settings/index.html ]]; then
    sudo_ mkdir -p "$app.new/web"
    sudo_ cp -r "$REPO/web/dist/hud" "$REPO/web/dist/settings" "$app.new/web/"
  fi
  sudo_ find "$app.new" -name __pycache__ -prune -exec rm -rf {} +
  sudo_ rm -rf "$app.old" && sudo_ mv "$app" "$app.old" && sudo_ mv "$app.new" "$app" && sudo_ rm -rf "$app.old"
}

service_python() {
  local req=(cryptography websockets pillow "faster-whisper>=1.1")
  [[ $MEMORY == y ]] && req+=("basic-memory>=1.0")
  [[ $VOICE == y ]] && req+=("wyoming-piper>=2.0")
  [[ -x $OPT/venv/bin/python ]] || sudo_ python3 -m venv "$OPT/venv"
  say "Installing Aurora's Python packages (several minutes on a Raspberry Pi)"
  sudo_ "$OPT/venv/bin/pip" install -q --upgrade pip
  sudo_ "$OPT/venv/bin/pip" install -q --upgrade "${req[@]}"
}

service_install() {
  [[ $(os_name) == Linux ]] || die "The service install is for Linux. On macOS use --docker; on Windows AuroraSetup.exe."
  have systemctl || die "systemd is needed for --service (or use --docker)."
  questions
  service_packages
  build_web
  id -u "$SVC_USER" >/dev/null 2>&1 || sudo_ useradd --system --home-dir "$DATA" --shell /usr/sbin/nologin "$SVC_USER"
  sudo_ mkdir -p "$DATA" "$ETC"
  service_code
  service_python
  local web; web=$(web_address)
  sudo_ tee "$ETC/aurora.conf" >/dev/null <<EOF
# Aurora hub settings read at start (written by install.sh $(date -Iseconds)). The rest is on Settings.
AURORA_MODE=service
AURORA_DATA=${DATA}
HUB_URL=$(echo "$web" | sed 's#^https://#http://#')
TZ=${TZ_NAME}
LANGUAGE=${LANGUAGE}
EOF
  sudo_ chmod 640 "$ETC/aurora.conf"
  sudo_ chgrp "$SVC_USER" "$ETC/aurora.conf"
  local args=(--tls "$DATA/tls"); [[ $HTTPS == y ]] && args+=(--https "$ADDRESS")
  sudo_ env AURORA_DATA="$DATA" "$OPT/venv/bin/python" "$OPT/app/firstrun.py" "${args[@]}" >/dev/null
  sudo_ chown -R "$SVC_USER:$SVC_USER" "$DATA"
  sudo_ chmod 750 "$DATA"
  sudo_ tee "$UNIT" >/dev/null <<EOF
[Unit]
Description=Aurora hub
After=network-online.target
Wants=network-online.target

[Service]
User=${SVC_USER}
EnvironmentFile=${ETC}/aurora.conf
WorkingDirectory=${OPT}/app
ExecStart=${OPT}/venv/bin/python main.py
Restart=always
RestartSec=5
# the services (memory, voice) are the hub's children: they stop with it
KillMode=control-group

[Install]
WantedBy=multi-user.target
EOF
  sudo_ systemctl daemon-reload
  sudo_ systemctl enable --now aurora-hub.service
  wait_setup_code "$DATA/state" "$web" sudo
  echo "Log: journalctl -u aurora-hub -f"
  pc_step "$DATA/state"
}

service_update() {
  if [[ -d .git ]]; then git pull --ff-only; fi
  # keep the choices made at install: memory and voice are installed when their programs are there
  MEMORY=n VOICE=n
  [[ -x $OPT/venv/bin/basic-memory ]] && MEMORY=y
  "$OPT/venv/bin/python" -c 'import wyoming_piper' 2>/dev/null && VOICE=y
  build_web
  service_code
  service_python
  sudo_ chown -R "$SVC_USER:$SVC_USER" "$DATA"
  sudo_ systemctl restart aurora-hub.service
  say "Aurora is up to date."
}

service_uninstall() {
  sudo_ systemctl disable --now aurora-hub.service 2>/dev/null || true
  sudo_ rm -f "$UNIT" && sudo_ systemctl daemon-reload
  sudo_ rm -rf "$OPT"
  if yes_no "Delete Aurora's data too (settings, memory, devices, the vault in $DATA)?" n "$PURGE"; then
    sudo_ rm -rf "$DATA" "$ETC"
    sudo_ userdel "$SVC_USER" 2>/dev/null || true
    say "Aurora and its data are removed."
  else
    say "Aurora is removed; its data stays in $DATA (a new install with --service picks it up)."
  fi
}

# ---- main --------------------------------------------------------------------------------------------------
case "$ACTION" in
  update|uninstall)
    MODE=${MODE:-$(installed_mode)}
    [[ -n $MODE ]] || die "No Aurora hub is installed here."
    "${MODE}_${ACTION}" ;;
  *)
    if [[ -z $MODE ]]; then
      [[ -n $(installed_mode) ]] && echo "Aurora is installed here already ($(installed_mode)); --update updates it."
      MODE=$(choose "How should the hub run? (1 Docker, 2 a service without Docker)" docker docker service)
    fi
    [[ $MODE == docker || $MODE == service ]] || die "Choose docker or service."
    "${MODE}_install" ;;
esac
