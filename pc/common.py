"""Small helpers Aurora PC's own modules share. Plugins have their own kit (packages/plugin/aurora_plugin.py)."""

import os
import pathlib
import re


def aurora_home():
    """The user's Aurora PC folder: %LOCALAPPDATA%\\Aurora on Windows, ~/.local/share/aurora-pc on Linux (the hub
    installed for a user is ~/.local/share/aurora: both may be on one computer); $AURORA_HOME overrides it."""
    if os.environ.get("AURORA_HOME"):
        return pathlib.Path(os.environ["AURORA_HOME"])
    if os.name == "nt":
        return pathlib.Path(os.environ.get("LOCALAPPDATA") or pathlib.Path.home() / "AppData" / "Local") / "Aurora"
    return pathlib.Path(os.environ.get("XDG_DATA_HOME") or pathlib.Path.home() / ".local" / "share") / "aurora-pc"


def ps_quote(text, limit=None):
    """Text for inside a PowerShell '...' string. PowerShell also ends a string at the curly quotes
    U+2018-U+201B, so escaping only the ASCII ' let text break out of the string (security audit,
    2026-11-17). Cut before escaping: a cut doubled quote would end the string too."""
    s = str(text if text is not None else "")
    if limit:
        s = s[:limit]
    s = re.sub("[‘’‚‛]", "'", s)
    return s.replace("'", "''")
