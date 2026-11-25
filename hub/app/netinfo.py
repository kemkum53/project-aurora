"""The home network as the hub's computer sees it: the neighbour (ARP) table and the default route. On Linux
from /proc/net (the Docker image runs on the host network, so these are the host's); on Windows from `arp -a`
and `route print` (an install without Docker). Only addresses and MACs are read: the words around them differ
by Windows language, so only their shapes are matched.
"""

import os
import re
import socket
import subprocess

_WIN = os.name == "nt"
_NO_WINDOW = 0x08000000                     # CREATE_NO_WINDOW: no console flashes on the user's screen
_IP = r"(\d{1,3}(?:\.\d{1,3}){3})"
_MAC = r"([0-9a-fA-F]{2}(?:[-:][0-9a-fA-F]{2}){5})"


def _run(args):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=10, errors="replace",
                              creationflags=_NO_WINDOW if _WIN else 0).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def neighbours():
    """{ip: mac (lower case, colons)} of the complete entries of the neighbour table."""
    out = {}
    if _WIN:
        for ip, mac in re.findall(rf"^\s*{_IP}\s+{_MAC}\s", _run(["arp", "-a"]), re.M):
            mac = mac.replace("-", ":").lower()
            if mac != "ff:ff:ff:ff:ff:ff" and not ip.startswith(("224.", "239.", "255.")):
                out[ip] = mac
        return out
    try:
        with open("/proc/net/arp", encoding="ascii") as f:
            for line in f.readlines()[1:]:
                ip, _hw, flags, mac = line.split()[:4]
                if int(flags, 16) & 0x2:
                    out[ip] = mac.lower()
    except (OSError, ValueError):
        pass
    return out


def gateway():
    """The home router's address (the default route), or None."""
    if _WIN:
        m = re.search(rf"^\s*0\.0\.0\.0\s+0\.0\.0\.0\s+{_IP}\s", _run(["route", "print", "-4", "0.0.0.0"]), re.M)
        return m.group(1) if m else None
    try:
        with open("/proc/net/route", encoding="ascii") as f:
            for line in f.readlines()[1:]:
                parts = line.split()
                if parts[1] == "00000000" and int(parts[3], 16) & 0x2:
                    return socket.inet_ntoa(int(parts[2], 16).to_bytes(4, "little"))
    except (OSError, ValueError, IndexError):
        pass
    return None
