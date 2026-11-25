#!/usr/bin/env bash
# Aurora PC on Linux (Ubuntu/GNOME first), for the signed-in user. Run it from a copy of the repository:
#
#   pc/install/install.sh                       install or update, then start it
#   pc/install/install.sh --pair-hub 127.0.0.1  ... and ask that hub to pair at the first start (install.sh does this
#                                               when the hub is on the same computer; it approves the request itself)
#   pc/install/install.sh --uninstall [--purge] remove it (--purge: also its settings and the device key)
#
# The code and its Python go to ~/.local/lib/aurora-pc (app/, venv/); the user's part (settings, the device key,
# plugins, logs) is ~/.local/share/aurora-pc. It starts at sign-in (~/.config/autostart/aurora-pc.desktop).
# Needs sudo once for the system packages. Seeing the screen and the mouse and keyboard are not on Linux yet.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
LIB="$HOME/.local/lib/aurora-pc"
HOME_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/aurora-pc"
AUTOSTART="${XDG_CONFIG_HOME:-$HOME/.config}/autostart/aurora-pc.desktop"
NODE_MIN=20

ACTION=install PURGE=0 PAIR=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --uninstall) ACTION=uninstall ;;
    --purge) PURGE=1 ;;
    --pair-hub) PAIR="$2"; shift ;;
    -h|--help) sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown option: $1"; exit 2 ;;
  esac
  shift
done

say() { printf '\n\033[1;35m%s\033[0m\n' "$*"; }
die() { printf '\033[1;31m%s\033[0m\n' "$*" >&2; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }
[[ $EUID != 0 ]] || die "Run it as the user who will use Aurora on this desktop, not as root."
[[ $(uname -s) == Linux ]] || die "This is for Linux; Windows has AuroraSetup.exe (macOS is in progress)."

stop_app() {
  pkill -u "$(id -un)" -f "$LIB/app/run.py" 2>/dev/null || true
  pkill -u "$(id -un)" -f "$LIB/app/agent.py" 2>/dev/null || true
  sleep 1
}

if [[ $ACTION == uninstall ]]; then
  stop_app
  rm -rf "$LIB" "$AUTOSTART" "${XDG_DATA_HOME:-$HOME/.local/share}/applications/aurora-pc.desktop"
  if [[ $PURGE == 1 ]]; then rm -rf "$HOME_DIR"; say "Aurora PC and its settings are removed."
  else say "Aurora PC is removed; its settings stay in $HOME_DIR."; fi
  exit 0
fi

# 1. System packages -----------------------------------------------------------------------------------------------
need=()
python3 -c 'import venv, ensurepip' 2>/dev/null || need+=(python3-venv)
python3 -c 'import gi' 2>/dev/null || need+=(python3-gi)
compgen -G "/usr/lib/*/libportaudio.so.2" >/dev/null || need+=(libportaudio2)
compgen -G "/usr/lib/*/girepository-1.0/AyatanaAppIndicator3-0.1.typelib" >/dev/null || need+=(gir1.2-ayatanaappindicator3-0.1)
have notify-send || need+=(libnotify-bin)
have playerctl || need+=(playerctl)
have xdg-open || need+=(xdg-utils)
have curl || need+=(curl)
have xz || need+=(xz-utils)                                                     # the Node.js download (step 2)
compgen -G "/usr/lib/*/libatomic.so.1" >/dev/null || need+=(libatomic1)          # Node.js' own binary needs it
if ((${#need[@]})); then
  say "Installing ${need[*]} (sudo)"
  if have apt-get; then sudo apt-get update -qq && sudo apt-get install -y -qq --no-install-recommends "${need[@]}"
  else die "Install these first: ${need[*]} (the names are Ubuntu's)"; fi
fi
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || die "Python 3.11 or newer is needed."

# 2. The page (web/, React): built here; Node.js $NODE_MIN+ is fetched for the build when the system has none -------
node_ok() { have node && [[ $(node -p 'process.versions.node.split(".")[0]') -ge $NODE_MIN ]]; }
if [[ ! -f $REPO/web/dist/pc/index.html ]]; then
  NODE_TMP=""
  if ! node_ok; then
    arch=$(uname -m); case "$arch" in x86_64) arch=x64 ;; aarch64) arch=arm64 ;; esac
    NODE_TMP=$(mktemp -d)
    say "Fetching Node.js to build the page (removed afterwards)"
    ver=$(curl -fsSL https://nodejs.org/dist/index.json |
      python3 -c "import json,sys; print(next(r['version'] for r in json.load(sys.stdin) if r['lts']))")
    curl -fsSL "https://nodejs.org/dist/$ver/node-$ver-linux-$arch.tar.xz" | tar -xJ -C "$NODE_TMP" --strip-components=1
    export PATH="$NODE_TMP/bin:$PATH"
  fi
  say "Building Aurora PC's page"
  (cd "$REPO/web" && { [[ -d node_modules ]] || npm ci --no-audit --no-fund --loglevel=error; } && npm run --silent build:pc)
  [[ -z $NODE_TMP ]] || rm -rf "$NODE_TMP"
fi

# 3. Aurora PC's own Python and packages -----------------------------------------------------------------------------
stop_app
mkdir -p "$LIB"
# --system-site-packages: the tray icon uses the system's PyGObject (python3-gi), which pip cannot build easily
if ! { [[ -x $LIB/venv/bin/python ]] && "$LIB/venv/bin/python" -c 'import sys' 2>/dev/null; }; then
  rm -rf "$LIB/venv"
  python3 -m venv --system-site-packages "$LIB/venv"
fi
say "Installing Aurora PC's Python packages (several minutes the first time)"
"$LIB/venv/bin/pip" install -q --upgrade pip
"$LIB/venv/bin/pip" install -q -r "$REPO/pc/install/requirements-linux.txt"
"$LIB/venv/bin/pip" install -q --no-deps openwakeword==0.6.0     # see requirements-linux.txt

# 4. The code, laid out as on Windows (pc/install/build.ps1) --------------------------------------------------------
new="$LIB/app.new"
rm -rf "$new"; mkdir -p "$new"
cp "$REPO"/pc/*.py "$REPO/pc/PLUGINS.md" "$new/"
for d in plugins voices engines; do cp -r "$REPO/pc/$d" "$new/$d"; done
cp -r "$REPO/web/dist/pc" "$new/web"
cp -r "$REPO/packages/adp/adp" "$new/adp"
cp "$REPO/packages/stt/aurora_stt.py" "$REPO/packages/plugin/aurora_plugin.py" "$REPO/packages/lang/aurora_lang.py" "$new/"
cp -r "$REPO/packages/lang/locales" "$new/locales"
mkdir -p "$new/wakewords"
cp "$REPO"/packages/wakewords/*.onnx "$REPO"/packages/wakewords/*.json "$new/wakewords/" 2>/dev/null || true
sed -n 's/^VERSION = "\([^"]*\)".*/\1/p' "$REPO/pc/agent.py" > "$new/VERSION"
find "$new" -name __pycache__ -prune -exec rm -rf {} +
rm -rf "$LIB/app.old"
if [[ -d $LIB/app ]]; then mv "$LIB/app" "$LIB/app.old"; fi
mv "$new" "$LIB/app"
rm -rf "$LIB/app.old"

# 5. Start at sign-in, and now ---------------------------------------------------------------------------------------
mkdir -p "$(dirname "$AUTOSTART")" "$HOME_DIR"
cat > "$AUTOSTART" <<EOF
[Desktop Entry]
Type=Application
Name=Aurora PC
Comment=Aurora on this computer
Exec=$LIB/venv/bin/python $LIB/app/run.py
X-GNOME-Autostart-enabled=true
NoDisplay=true
EOF
if [[ -n $PAIR ]]; then        # read once by the app at its next start (agent.py: adp_pair_now)
  "$LIB/venv/bin/python" - "$HOME_DIR/config.json" "$PAIR" <<'EOF'
import json, pathlib, sys
p = pathlib.Path(sys.argv[1])
c = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
c["adp_pair_now"] = sys.argv[2]
p.write_text(json.dumps(c, indent=1, ensure_ascii=False), encoding="utf-8")
EOF
fi
if [[ -n ${DISPLAY:-}${WAYLAND_DISPLAY:-} ]]; then
  setsid "$LIB/venv/bin/python" "$LIB/app/run.py" >/dev/null 2>&1 < /dev/null &
  say "Aurora PC runs. Its page: http://127.0.0.1:8790/ (also 'Aurora PC' in the app grid)."
else
  say "Aurora PC is installed; it starts when you sign in to the desktop."
fi
[[ -n $PAIR ]] || echo "Pair it with your hub on its page: Connection."
