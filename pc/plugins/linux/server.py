"""Linux plugin (Ubuntu/GNOME first): sites and searches in the browser, apps, media keys and the volume, notifications,
lock / sleep / shut down. The same `action` tool and action names as the Windows plugin, so the hub's skills and
the assistant's habits are the same on both. Seeing the screen and using the mouse and keyboard are in progress on
Linux (Wayland lets no program do them without the desktop's own permission).

Standard tools only: xdg-open, gtk-launch, playerctl (MPRIS players), wpctl (PipeWire) or pactl (PulseAudio),
notify-send, loginctl and systemctl.
"""

import configparser
import os
import pathlib
import re
import shutil
import subprocess
import threading
import urllib.parse

import lang
from aurora_plugin import Plugin, unmask

p = Plugin("linux")
S = p.settings

ACTIONS = ["open_url", "search", "youtube", "launch", "volume_up", "volume_down", "mute", "play_pause", "next",
           "previous", "notify", "lock", "sleep", "shutdown", "cancel_shutdown"]
NEEDS = {**{a: "browser" for a in ("open_url", "search", "youtube")}, "launch": "apps",
         **{a: "media" for a in ("volume_up", "volume_down", "mute", "play_pause", "next", "previous")},
         "notify": "notify", **{a: "power" for a in ("lock", "sleep", "shutdown", "cancel_shutdown")}}


def _run(args, timeout=10):
    """A command's result: (ok, its output or the reason it failed)."""
    if not shutil.which(args[0]):
        return False, f"{args[0]} is not installed"
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout, errors="replace")
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)
    return r.returncode == 0, (r.stdout or r.stderr).strip()


def _detached(args):
    """Start a program that keeps running after the tool answers (a browser, an app)."""
    subprocess.Popen(args, start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)


def open_url(url, browser=None):
    if browser and shutil.which(browser):
        _detached([browser, url])
    elif shutil.which("xdg-open"):
        _detached(["xdg-open", url])
    else:
        return {"error": "xdg-open is not installed (xdg-utils)"}
    return {"ok": True, "url": url}


# apps: the desktop's own list (.desktop files), the same the app grid shows ---------------------------------------

def _app_dirs():
    home = pathlib.Path(os.environ.get("XDG_DATA_HOME") or pathlib.Path.home() / ".local" / "share")
    dirs = [home] + [pathlib.Path(d) for d in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")]
    dirs += [pathlib.Path("/var/lib/flatpak/exports/share"), home / "flatpak" / "exports" / "share"]
    return [d / "applications" for d in dirs]


def apps():
    """{name: desktop id} of the apps a user can start (hidden and NoDisplay ones left out)."""
    out = {}
    for d in _app_dirs():
        for f in sorted(d.glob("*.desktop")) if d.is_dir() else []:
            c = configparser.ConfigParser(interpolation=None, strict=False)
            try:
                c.read(f, encoding="utf-8")
                e = c["Desktop Entry"]
            except (configparser.Error, KeyError, UnicodeDecodeError):
                continue
            if e.get("Type", "Application") != "Application" or e.get("NoDisplay") == "true" or e.get("Hidden") == "true":
                continue
            code = lang.L().code
            name = e.get(f"Name[{code}]") or e.get("Name") or f.stem
            out.setdefault(name, f.name[:-len(".desktop")])
            generic = e.get(f"GenericName[{code}]") or e.get("GenericName")
            if generic:
                out.setdefault(generic, f.name[:-len(".desktop")])
    return out


def _fold(s):
    return lang.L().fold(s).replace(" ", "")


def launch(name):
    known = apps()
    want = _fold(name)
    hit = next((i for n, i in known.items() if _fold(n) == want), None) or \
        next((i for n, i in known.items() if want and want in _fold(n)), None)
    if hit and shutil.which("gtk-launch"):
        _detached(["gtk-launch", hit])
        return {"ok": True, "app": hit}
    exe = shutil.which(name.strip().lower())
    if exe:
        _detached([exe])
        return {"ok": True, "app": exe}
    return {"error": f"no app called {name!r} on this PC", "apps": sorted(known)[:40]}


# sound and media -------------------------------------------------------------------------------------------------

def volume(step):
    """step > 0 louder, < 0 quieter, 0 mute on/off (PipeWire's wpctl, else PulseAudio's pactl)."""
    if shutil.which("wpctl"):
        args = ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"] if step == 0 else \
            ["wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", f"{abs(step)}%{'+' if step > 0 else '-'}"]
    else:
        args = ["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"] if step == 0 else \
            ["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{'+' if step > 0 else '-'}{abs(step)}%"]
    ok, out = _run(args)
    if ok and step > 0 and args[0] == "pactl":      # pactl goes past 100 % (wpctl stops at -l 1.0): back to 100
        now = re.findall(r"(\d+)%", _run(["pactl", "get-sink-volume", "@DEFAULT_SINK@"])[1])
        if now and max(int(n) for n in now) > 100:
            _run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", "100%"])
    return {"ok": True} if ok else {"error": out or "the volume could not be changed"}


def media(key):
    ok, out = _run(["playerctl", {"play_pause": "play-pause"}.get(key, key)])
    if ok:
        return {"ok": True}
    if "No players found" in out:
        return {"error": "no music or video player is playing (playerctl finds none)"}
    return {"error": out or "playerctl failed"}


def notify(text):
    ok, out = _run(["notify-send", "--app-name=Aurora", "Aurora", text[:300]])
    return {"ok": True} if ok else {"error": out}


# power -------------------------------------------------------------------------------------------------------------

def lock():
    ok, out = _run(["loginctl", "lock-session"])
    if not ok:      # a session loginctl does not know (a container, some desktops): GNOME's own screen saver
        ok, out = _run(["gdbus", "call", "--session", "--dest", "org.gnome.ScreenSaver", "--object-path",
                        "/org/gnome/ScreenSaver", "--method", "org.gnome.ScreenSaver.Lock"])
    return {"ok": True} if ok else {"error": out}


def sleep():
    threading.Timer(2, lambda: _run(["systemctl", "suspend"])).start()     # after the answer has gone
    return {"ok": True}


def shutdown(minutes):
    ok, out = _run(["shutdown", "-h", f"+{max(1, minutes)}"]) if minutes else _run(["systemctl", "poweroff"])
    return {"ok": True, "in_s": max(1, minutes) * 60 if minutes else 0} if ok else {"error": out}


def allowed():
    return [a for a in ACTIONS if p.can(NEEDS[a])]


@p.tool("Quick action on this PC. Use it first when one fits exactly: open a site or search (with browser when "
        "named), start an app, media keys and the volume, a notification, lock, sleep, shut down. 'The PC's volume' "
        "is volume_up / volume_down. Anything else on the PC goes to an agent task.",
        lambda: {"action": {"type": "string", "enum": allowed()},
                 "value": {"type": "string", "description": "url, search words, app name, notification text, volume "
                                                            "steps or shutdown delay in minutes"},
                 "browser": {"type": "string", "description": "for open_url/search/youtube when the user names a "
                                                              "browser (firefox, chromium, google-chrome)"},
                 "confirmed": {"type": "boolean", "description": "only after the user said yes to the confirmation"}},
        required=["action"])
def action(action, value=None, browser=None, confirmed=False):
    v = unmask(str(value or ""))
    if action not in NEEDS:
        return {"error": f"unknown action {action!r}"}
    if not p.can(NEEDS[action]):
        return {"error": f"{action} is switched off on this PC (capability {NEEDS[action]})"}
    if action == "shutdown" and not confirmed:
        return {"needs_confirmation": True, "say": lang.t("Shall I shut down the PC?")}
    if action in ("volume_up", "volume_down"):
        steps = max(1, min(25, int(v) // 2)) if v.isdigit() else 5
        return volume((1 if action == "volume_up" else -1) * steps * 2)
    if action == "mute":
        return volume(0)
    if action in ("play_pause", "next", "previous"):
        return media(action)
    if action == "open_url":
        return open_url(v if re.match(r"^https?://", v) else "https://" + v, browser)
    if action in ("search", "youtube"):
        q = urllib.parse.quote_plus(v)
        return open_url(f"https://www.youtube.com/results?search_query={q}" if action == "youtube"
                        else f"https://www.google.com/search?q={q}", browser)
    if action == "launch":
        return launch(v)
    if action == "notify":
        return notify(v)
    if action == "lock":
        return lock()
    if action == "sleep":
        return sleep()
    if action == "shutdown":
        return shutdown(int(v) if v.isdigit() else 0)
    if action == "cancel_shutdown":
        ok, out = _run(["shutdown", "-c"])
        return {"ok": True} if ok else {"error": out}
    return {"error": f"unknown action {action!r}"}


p.run()
