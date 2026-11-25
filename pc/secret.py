"""Type a vault secret into the focused field without it ever appearing in a task's output.

    python secret.py type wifi_password        (or «secret:wifi_password»)

The value comes from the hub (only this PC may ask) and goes straight to the keyboard as Unicode
key events; nothing is printed except "typed" or an error. Aurora tasks see secrets only as labels.
"""

import ctypes
import ctypes.wintypes as wt
import json

from common import aurora_home
import sys
import time
import urllib.request

class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("pad", ctypes.c_byte * 32)]
    _anonymous_ = ("u",)
    _fields_ = [("type", wt.DWORD), ("u", _U)]


def type_unicode(text):
    send = ctypes.windll.user32.SendInput
    for ch in text:
        data = ch.encode("utf-16-le")                         # two units for characters outside the BMP
        for unit in [int.from_bytes(data[i:i + 2], "little") for i in range(0, len(data), 2)]:
            for flags in (0x0004, 0x0004 | 0x0002):          # KEYEVENTF_UNICODE, then key up
                inp = INPUT(type=1)
                inp.ki = KEYBDINPUT(0, unit, flags, 0, None)
                send(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
        time.sleep(0.01)


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # non-ASCII in error texts on a cp1252 console
    except (AttributeError, ValueError):
        pass
    if len(sys.argv) == 3 and sys.argv[1] == "approve":
        # The administrator prompt (UAC), pressed Yes by the elevated helper when it names this app.
        import elevated
        out = elevated.ask("approve", expect=sys.argv[2])
        print("approved" if out.get("ok") else f"not approved: {out.get('error')}")
        sys.exit(0 if out.get("ok") else 1)
    if len(sys.argv) != 3 or sys.argv[1] != "type":
        sys.exit("usage: secret.py type <name> | approve <app name>")
    name = sys.argv[2].replace("«secret:", "").strip("» ")
    import elevated
    if elevated.foreground_elevated():
        # Keys from here do not reach a window with higher rights: the elevated helper types it.
        out = elevated.ask("type", name=name)
        if not out.get("ok"):
            sys.exit(f"secret {name}: the window has administrator rights and {out.get('error')}")
        print(f"typed {name}")
        return
    import broker
    try:
        # The hub decides by the secret's own setting: typed at once, asked out loud first, or never.
        value = broker.secret(name, purpose="type", window=broker.front_title())
    except broker.BrokerError as e:
        sys.exit(f"secret {name}: not available ({e})")
    type_unicode(value)
    print(f"typed {name}")


if __name__ == "__main__":
    main()
