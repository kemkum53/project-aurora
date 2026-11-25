"""One task at a time on the mouse and keyboard: a Claude Code hook for the agent's tasks.

Several tasks may run at once (a deploy, a WhatsApp message, music). Reading the screen, PowerShell,
files and the web are fine in parallel, but two tasks clicking and typing at the same time break
each other. The first task that uses an input tool (Click, Type, ...) takes the lock and keeps it
until it ends (Stop hook) or has not used an input tool for LEASE_S; others wait in their
PreToolUse hook.

    ui_lock.py acquire   PreToolUse, matcher mcp__windows__.*
    ui_lock.py release   Stop and SessionEnd
"""
import json
import os
import pathlib
import sys
import time

def _home():
    """The same as common.aurora_home (this hook runs alone, without the app's modules). The user's Aurora folder: %LOCALAPPDATA%\\Aurora;
    $AURORA_HOME overrides it."""
    if os.environ.get("AURORA_HOME"):
        return pathlib.Path(os.environ["AURORA_HOME"])
    return pathlib.Path(os.environ.get("LOCALAPPDATA") or pathlib.Path.home() / "AppData" / "Local") / "Aurora"


HOME = _home()
LOCK = HOME / "ui.lock"
GUARD = HOME / "ui.lock.guard"
LEASE_S = 120.0          # an owner that has not touched the input for this long loses the lock
MAX_WAIT_S = 840.0       # below the hook timeout (900 s): then go ahead rather than fail the task
INPUT_TOOLS = {"Click", "Type", "Scroll", "Shortcut", "App", "Move", "Drag", "Clipboard", "MultiSelect",
               "MultiEdit", "Key",
               "click", "type", "key", "focus", "tab", "tray"}            # the desk tools (desk_mcp.py)


def _guarded(fn):
    """Run fn() while holding a short file guard, so two hooks do not both take the lock."""
    deadline = time.time() + 5
    while True:
        try:
            fd = os.open(GUARD, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            try:
                if time.time() - GUARD.stat().st_mtime > 10:     # a hook died holding it
                    GUARD.unlink()
                    continue
            except OSError:
                pass
            if time.time() > deadline:
                return fn()
            time.sleep(0.05)
    try:
        return fn()
    finally:
        os.close(fd)
        try:
            GUARD.unlink()
        except OSError:
            pass


def _read():
    try:
        return json.loads(LOCK.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def acquire(session):
    start, waited_logged = time.time(), False
    while True:
        def take():
            cur = _read()
            if cur is None or cur.get("session") == session or time.time() - cur.get("at", 0) > LEASE_S:
                LOCK.write_text(json.dumps({"session": session, "at": time.time()}), encoding="utf-8")
                return True
            return False
        if _guarded(take):
            return
        if not waited_logged:
            waited_logged = True
            print("Another task is using the mouse and keyboard; waiting for it.", file=sys.stderr)
        if time.time() - start > MAX_WAIT_S:
            return
        time.sleep(1.0)


def release(session):
    def drop():
        cur = _read()
        if cur and cur.get("session") == session:
            LOCK.unlink(missing_ok=True)
    _guarded(drop)


def main():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return
    session = str(event.get("session_id") or "")
    if sys.argv[1:] == ["acquire"]:
        tool = str(event.get("tool_name") or "").rsplit("__", 1)[-1]
        if tool in INPUT_TOOLS and session:
            acquire(session)
    elif sys.argv[1:] == ["release"] and session:
        release(session)


if __name__ == "__main__":
    main()
