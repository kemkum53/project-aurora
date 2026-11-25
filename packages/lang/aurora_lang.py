"""Language packs for Aurora.

The code is written in English. Everything that depends on the user's language lives in data files, one per
language, in the folder `locales/<code>/` next to this module (one JSON file per part of Aurora: base.json,
hub.json, pc.json, ui.json (the settings page); they are merged):

    {
      "code": "xx", "name": "<native name>", "english": "<the language's English name>",
      "lower": {"I": "<dotless i>"},           # letters whose lower case differs from Unicode's default
      "ascii": {"<letter>": "<ascii>"},         # letters folded away when matching loosely
      "words": {"yes": [...], ...},             # word lists, added to the English ones
      "patterns": {"secret_keyword": [...]},    # regex fragments, added to the English ones
      "lists": {"months": [...], ...},          # ordered lists that replace the English ones
      "messages": {"The computer did not start": "<translation>", ...}
    }

`en.json` is the base: it holds the English words, patterns and lists. Another language adds its words and
patterns to the English ones (people mix in English words such as "ok"), replaces lists, and translates
messages. A message missing from a pack is said in English. Placeholders such as {why} stay as they are.

    import aurora_lang
    L = aurora_lang.get(config_language)
    L.t("The computer did not start: {why}", why=...)   # the message in the user's language, formatted
    L.words("yes"), L.pattern("secret_keyword")          # English plus the user's language
    L.lower(text), L.fold(text)                          # the language's lower case; loose matching form
"""

import json
import pathlib
import re
import threading
import unicodedata

LOCALES = pathlib.Path(__file__).resolve().parent / "locales"
# More `locales/` folders merged into the packs after Aurora's own files: a plugin's texts live with the plugin
# (its spoken messages, its card and settings), not in Aurora's packs (add_locales).
EXTRA = []
_cache = {}
_lock = threading.Lock()


def add_locales(path):
    """A plugin's own `locales/<code>/*.json` (same sections as a pack: messages, ui, ...) from now on."""
    path = pathlib.Path(path)
    with _lock:
        if path.is_dir() and path not in EXTRA:
            EXTRA.append(path)
            _cache.clear()


def _read(code):
    """A pack is a folder `locales/<code>/` of JSON files (base.json, hub.json, pc.json, ...), merged section
    by section, so each part of Aurora keeps its own file; the plugins' own folders (EXTRA) come after."""
    out = {}
    for path in [f for root in (LOCALES, *EXTRA) for f in sorted((root / code).glob("*.json"))]:
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for k, v in d.items():
            if isinstance(v, dict):
                out.setdefault(k, {}).update(v)
            else:
                out[k] = v
    return out


def available():
    """{code: native name} of every pack on disk."""
    return {p.name: _read(p.name).get("name") or p.name for p in sorted(LOCALES.iterdir()) if p.is_dir()}


class Language:
    def __init__(self, code, data, base):
        self.code = code
        self.name = data.get("name") or code
        self.english = data.get("english") or self.name      # for prompts to the model: "answer in Turkish"
        # the default Piper voice for spoken replies (https://github.com/rhasspy/piper voices); "" = the server's own
        self.voice = data.get("voice") or ""
        self._data, self._base = data, base
        self._lower = str.maketrans(data.get("lower") or {})
        self._ascii = str.maketrans({**(base.get("ascii") or {}), **(data.get("ascii") or {})})

    def t(self, text, **kw):
        """A message in this language (the English text is the key), formatted with kw."""
        out = (self._data.get("messages") or {}).get(text) or text
        return out.format(**kw) if kw else out

    def ui(self):
        """The settings page's texts in this language ({English: translation}; ui.json in the pack)."""
        return dict(self._data.get("ui") or {})

    def words(self, key):
        """The English words for key plus this language's."""
        seen, out = set(), []
        for w in (self._base.get("words") or {}).get(key, []) + (self._data.get("words") or {}).get(key, []):
            if w not in seen:
                seen.add(w)
                out.append(w)
        return out

    def pattern(self, key):
        """The regex fragments for key (English plus this language's), joined into one alternation."""
        parts = (self._base.get("patterns") or {}).get(key, []) + (self._data.get("patterns") or {}).get(key, [])
        return "|".join(f"(?:{p})" for p in parts) if parts else r"(?!x)x"

    def patterns(self, key):
        """The same fragments as a list (for callers that compile them one by one)."""
        return (self._base.get("patterns") or {}).get(key, []) + (self._data.get("patterns") or {}).get(key, [])

    def list(self, key):
        """An ordered list (month names, weekdays): this language's, or the English one."""
        return (self._data.get("lists") or {}).get(key) or (self._base.get("lists") or {}).get(key) or []

    def maps(self):
        """The lower-case and ASCII-folding maps as plain {letter: letter} dicts, for code that cannot import
        this module (a browser extension folds the same way with them)."""
        return {"lower": {chr(k): v for k, v in self._lower.items()},
                "ascii": {chr(k): v for k, v in self._ascii.items()}}

    def lower(self, text):
        """Lower case the way this language writes it (some languages lower "I" differently)."""
        return (text or "").translate(self._lower).lower()

    def fold(self, text):
        """Loose matching form: this language's lower case, then accents and special letters folded to ASCII
        ("Café" and "cafe" match)."""
        s = self.lower(text).translate(self._ascii)
        return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def get(code=None):
    """The language for a code such as "tr" or "tr-TR"; unknown codes give English."""
    code = (code or "en").split("-")[0].split("_")[0].lower()
    with _lock:
        if code not in _cache:
            base = _read("en")
            data = base if code == "en" else _read(code)
            _cache[code] = Language(code if data else "en", data or base, base)
        return _cache[code]


def words_regex(words):
    """A regex matching any of the words as whole words (longest first, so phrases win)."""
    ws = sorted({w for w in words if w}, key=len, reverse=True)
    return r"\b(?:" + "|".join(re.escape(w) for w in ws) + r")\b" if ws else r"(?!x)x"
