"""The user's language for the hub (packages/lang): `lang.L()` is the aurora_lang.Language of the configured
language (config `language`), so messages, word lists and patterns follow a change in the settings."""

import os
import pathlib
import sys

try:
    import aurora_lang
except ImportError:                       # running from the repository: the package is not copied in
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "packages" / "lang"))
    import aurora_lang

import config

_built = {}


def L():
    # A plugin process has no settings loaded: it inherits the hub's environment (config puts LANGUAGE there).
    return aurora_lang.get(config.get("language") or os.environ.get("LANGUAGE") or "en")


def t(text, **kw):
    """A fixed message (spoken, announced, notified) in the user's language."""
    return L().t(text, **kw)


def built(key, make):
    """make(Language) -> something built from the pack's data (a compiled regex), cached per language code:
    the language can change at runtime, so nothing is frozen at import time."""
    lg = L()
    k = (lg.code, key)
    if k not in _built:
        _built[k] = make(lg)
    return _built[k]
