"""The user's language on Aurora PC (packages/lang). The language is Aurora's (the hub's setting): it comes
with the speech hints over ADP and is kept with set_code(); until then the PC uses English.

The plugins are separate processes: set_code() also writes the code to <app home>/language, and a process
that never set it (a plugin) reads it from there, so a change on the hub reaches them without a restart.

Windows' own names (a button called "Show Hidden Icons", a tab entry "Switch to tab") follow the language of
Windows, not Aurora's: `windows()` gives the pack of the Windows display language for those."""

import os
import pathlib
import sys

try:
    import aurora_lang
except ImportError:                       # running from the repository: the package is not copied in
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "packages" / "lang"))
    import aurora_lang

if os.environ.get("AURORA_PLUGIN_ID"):    # a plugin (started in its folder): its own texts, <plugin>/locales
    aurora_lang.add_locales(pathlib.Path.cwd() / "locales")

_code = None                              # set in this process; None: read the shared file
_shared = (None, "en")                    # (the file's mtime, its code)


def _file():
    try:
        from common import aurora_home
        return aurora_home() / "language"
    except Exception:                     # noqa: BLE001 - no app folder: English
        return None


def set_code(code, save=True):
    """Aurora's language from now on, in this process and (save) for the plugins."""
    global _code
    code = (str(code or "en")).strip() or "en"
    changed = code != _code
    _code = code
    if save and changed:
        path = _file()
        try:
            if path is not None and path.parent.is_dir() and (
                    not path.exists() or path.read_text(encoding="utf-8").strip() != code):
                path.write_text(code, encoding="utf-8")
        except OSError:
            pass


def code():
    global _shared
    if _code is not None:
        return _code
    path = _file()
    try:
        mtime = path.stat().st_mtime if path is not None else None
    except OSError:
        mtime = None
    if mtime != _shared[0]:
        try:
            _shared = (mtime, path.read_text(encoding="utf-8").strip() or "en") if mtime else (None, "en")
        except OSError:
            _shared = (None, "en")
    return _shared[1]


def ui(choice=""):
    """The settings page's own language: `choice` (this PC's setting) or, when empty, Aurora's. Its texts
    ({English: translation}) and the packs to choose from."""
    c = choice if choice in aurora_lang.available() else code()
    return {"language": c, "strings": aurora_lang.get(c).ui(), "choice": choice or "",
            "languages": aurora_lang.available()}


def L():
    return aurora_lang.get(code())


def t(text, **kw):
    return L().t(text, **kw)


def windows():
    """The pack for the desktop's display language (for the names the system shows on screen)."""
    try:
        import system
        name = system.ui_language()
    except (AttributeError, OSError):
        name = "en"
    return aurora_lang.get(name)
