"""Aurora's settings: one file, /state/aurora.json, edited in the web interface (Settings, and the
setup wizard on first start).

On the first start the values come from the environment (an existing .env keeps working), after
that the file wins: every value is put back into the environment before the other modules are
imported, so they keep reading os.environ. Saving from the interface restarts the hub (Docker brings
it back), which is simpler than telling every module about a change.

The file holds keys (the LLM, Home Assistant): it is written with mode 600 and never sent to the
browser; the interface only learns whether a key is set.
"""

import json
import logging
import os
import pathlib
import secrets
import threading
import paths

log = logging.getLogger("config")

PATH = pathlib.Path(os.environ.get("AURORA_CONFIG") or paths.STATE / "aurora.json")
SECRET_KEYS = {"llm_key", "ha_token", "hub_token", "azure_tts_key", "elevenlabs_key", "google_tts_key"}

# Keys that take effect without a restart (only the interface reads them).
LIVE_KEYS = {"voice_volume", "ui_language", "router_model", "model_small", "model_big", "azure_tts_key", "azure_tts_region", "elevenlabs_key", "google_tts_key"}  # tts.py reads them per use

# key -> (environment variable, default)
FIELDS = {
    "assistant_name": ("ASSISTANT_NAME", "Aurora"),
    "user_name": ("USER_NAME", ""),
    "language": ("LANGUAGE", "en"),
    "ui_language": ("UI_LANGUAGE", ""),   # the settings page's own language; "" = the same as `language`
    "tts_voice": ("TTS_VOICE", ""),       # a Piper voice of that language; "" = the language pack's
    "llm_url": ("LLM_URL", ""),
    "llm_key": ("LLM_API_KEY", ""),
    "llm_model": ("LLM_MODEL", ""),
    # the router (router.py): a very small model picks the model of each message; empty: always llm_model
    "router_model": ("ROUTER_MODEL", ""),
    "model_small": ("MODEL_SMALL", ""),
    "model_big": ("MODEL_BIG", ""),
    "home_lat": ("HOME_LAT", ""),
    "home_lon": ("HOME_LON", ""),
    "ha_url": ("HA_URL", ""),
    "ha_token": ("HA_TOKEN", ""),
    "stt": ("STT", "127.0.0.1:10300"),
    "tts": ("TTS", "127.0.0.1:10200"),
    "searxng": ("SEARXNG", "http://127.0.0.1:8080"),
    "memory_url": ("MEMORY_URL", "http://127.0.0.1:8095/mcp"),
    "phone_ip": ("PHONE_IP", ""),
    "phone_mac": ("PHONE_MAC", ""),
    "hub_token": ("HUB_TOKEN", ""),
    "instructions": ("ASSISTANT_INSTRUCTIONS", ""),
    "llm_provider": ("LLM_PROVIDER", ""),
    "presence": ("PRESENCE", ""),
    # Hey Jarvis (a ready model, well tested) until Aurora's own word hears a real room well (packages/wakewords:
    # in development; it missed the user too often in the 1.1.0 test, 2026-11-29)
    "wake_word": ("WAKE_WORD", "hey_jarvis"),
    "push_contact": ("WEBPUSH_SUBJECT", ""),
    # cloud voices (tts.py), the user's own keys
    "azure_tts_key": ("AZURE_TTS_KEY", ""),
    "azure_tts_region": ("AZURE_TTS_REGION", ""),
    "elevenlabs_key": ("ELEVENLABS_API_KEY", ""),
    "google_tts_key": ("GOOGLE_TTS_KEY", ""),
    # Aurora's voice volume, 0..100 (the home screen's slider, hub.set_voice_volume): a device with its own volume
    # setting (the satellite) gets it as that setting, the others get the voice made this much quieter
    "voice_volume": ("VOICE_VOLUME", "100"),
    # Host names the hub is opened by besides its IP and its own names (web.host_allowed), comma separated
    "allowed_hosts": ("ALLOWED_HOSTS", ""),
}
# Services that come with the hub (docker compose): the hub uses them unless switched off here.
SERVICES = ("stt", "tts", "memory", "search")
# openWakeWord's ready models, on the PC (openwakeword package) and the camera (wyoming-openwakeword) alike;
# the hub has no files of them, a device has them built in (or not: its card says so).
# Aurora's own "Hey Aurora" comes in the image (packages/wakewords -> /app/wakewords). A word someone trained
# (tutorials/wake-word) is added on Settings > Voice, which puts its files into WAKE_DIR, one file set per format
# (docs/adp-v1.md §7.4.1): each device fetches the format it runs from the hub.
WAKE_WORDS = {"hey_jarvis": "Hey Jarvis", "alexa": "Alexa", "hey_mycroft": "Hey Mycroft", "hey_rhasspy": "Hey Rhasspy"}
WAKE_BUILTIN = pathlib.Path(__file__).resolve().parent / "wakewords"
WAKE_DIR = pathlib.Path(os.environ.get("AURORA_WAKE_DIR") or paths.STATE / "wakewords")
# format -> the files of a word <n> in it, the first one decides whether the word has that format
WAKE_FILES = {"openwakeword": ("{n}.onnx",), "openwakeword_tflite": ("{n}.tflite",),
              "micro": ("{n}_micro.tflite", "{n}_micro.json")}
WAKE_NAME = r"[a-z0-9][a-z0-9_]{0,39}"
WAKE_MAX = 2 * 1024 * 1024      # one file


def _wake_name(name):
    import re
    return bool(re.fullmatch(WAKE_NAME, name or "")) and not name.endswith("_micro")


def _wake_folder(name):
    """Where a word's files are: the user's WAKE_DIR wins over the image's own; None for no files."""
    for d in (WAKE_DIR, WAKE_BUILTIN):
        if any((d / pat[0].format(n=name)).is_file() for pat in WAKE_FILES.values()):
            return d
    return None


def wake_formats(name):
    """The formats the hub has a word's model in: {format: [paths]} (a format counts only with all its files)."""
    d = _wake_folder(name) if _wake_name(name) else None
    if d is None:
        return {}
    out = {}
    for fmt, pats in WAKE_FILES.items():
        paths = [d / p.format(n=name) for p in pats]
        if all(p.is_file() for p in paths):
            out[fmt] = paths
    return out


def wake_models(name):
    """For the ADP hub (adp.Hub.wake_models): {format: [(file name, bytes)]}."""
    return {fmt: [(p.name, p.read_bytes()) for p in paths] for fmt, paths in wake_formats(name).items()}


def _wake_label(d, name):
    try:
        return json.loads((d / f"{name}.json").read_text(encoding="utf-8")).get("label") or name
    except (OSError, ValueError):
        return name.replace("_", " ").title()


def _wake_names(d):
    if not d.is_dir():
        return []
    names = {f.name[:-len("_micro.tflite")] if f.name.endswith("_micro.tflite") else f.stem
             for f in d.iterdir() if f.suffix in (".onnx", ".tflite")}
    return sorted(n for n in names if _wake_name(n))


def wake_words():
    """The ready models first (the tested ones), then Aurora's own (in development) and the trained ones in
    WAKE_DIR: {model name: label}."""
    out = dict(WAKE_WORDS)
    out.update({n: _wake_label(WAKE_BUILTIN, n) for n in _wake_names(WAKE_BUILTIN)})
    out.update({n: _wake_label(WAKE_DIR, n) for n in _wake_names(WAKE_DIR)})
    return out


def wake_catalog():
    """Every word for Settings > Voice: [{"name", "label", "source" (own|ready|added), "formats": [...]}]."""
    own, added = set(_wake_names(WAKE_BUILTIN)), set(_wake_names(WAKE_DIR))
    return [{"name": n, "label": label, "formats": sorted(wake_formats(n)),
             "source": "added" if n in added else "own" if n in own else "ready"}
            for n, label in wake_words().items()]


def wake_save(name, label, files):
    """A trained word added on Settings > Voice. files: {file name: bytes}, named as in WAKE_FILES (hey_x.onnx,
    hey_x.tflite, hey_x_micro.tflite + hey_x_micro.json). Returns the formats it has now; ValueError when a
    name or a file is wrong. A format left out is not required: devices running it keep their own word."""
    if not _wake_name(name):
        raise ValueError("the name: lowercase letters, digits and _ (e.g. hey_nova), not ending in _micro")
    if name in WAKE_WORDS:
        raise ValueError(f"{name} is one of the ready models")
    allowed = {p.format(n=name) for pats in WAKE_FILES.values() for p in pats}
    for fname, raw in files.items():
        if fname not in allowed:
            raise ValueError(f"{fname}: expected one of {', '.join(sorted(allowed))}")
        if not raw or len(raw) > WAKE_MAX:
            raise ValueError(f"{fname}: empty or over {WAKE_MAX // 1024} KB")
        if fname.endswith(".json"):
            try:
                if not isinstance(json.loads(raw), dict):
                    raise ValueError
            except ValueError:
                raise ValueError(f"{fname}: not a JSON object (microWakeWord's manifest)") from None
        elif fname.endswith(".onnx") and not raw.startswith(b"\x08"):
            raise ValueError(f"{fname}: not an ONNX model")
        elif fname.endswith(".tflite") and raw[4:8] != b"TFL3":
            raise ValueError(f"{fname}: not a TensorFlow Lite model")
    if not files and name not in _wake_names(WAKE_DIR):
        raise ValueError("no model file")
    micro = [p.format(n=name) for p in WAKE_FILES["micro"]]
    if any(m in files for m in micro) and not all(m in files or (WAKE_DIR / m).is_file() for m in micro):
        raise ValueError("the micro model needs both files: _micro.tflite and _micro.json")
    WAKE_DIR.mkdir(parents=True, exist_ok=True)
    for fname, raw in files.items():
        tmp = WAKE_DIR / (fname + ".part")
        tmp.write_bytes(raw)
        tmp.replace(WAKE_DIR / fname)
    if label:
        (WAKE_DIR / f"{name}.json").write_text(json.dumps({"label": str(label)[:40]}), encoding="utf-8")
    return sorted(wake_formats(name))


def wake_remove(name):
    """Remove a word added on Settings > Voice (Aurora's own and the ready ones stay)."""
    if not _wake_name(name) or name not in _wake_names(WAKE_DIR):
        raise ValueError(f"{name} was not added here")
    for pats in WAKE_FILES.values():
        for p in pats:
            (WAKE_DIR / p.format(n=name)).unlink(missing_ok=True)
    (WAKE_DIR / f"{name}.json").unlink(missing_ok=True)

_lock = threading.Lock()
VALUES = {}


def load():
    """Read the file (or the environment on the first start), put every value into os.environ."""
    global VALUES
    first = not PATH.exists()
    data = {}
    if not first:
        try:
            data = json.loads(PATH.read_text(encoding="utf-8"))
        except ValueError as e:
            log.error("%s unreadable (%s): using the environment", PATH, e)
    values = {}
    for key, (env, default) in FIELDS.items():
        values[key] = data.get(key, os.environ.get(env, default)) if not first else os.environ.get(env, default)
    values["setup_done"] = data.get("setup_done", bool(values["llm_key"] and values["llm_model"]))
    for svc in SERVICES:
        values[f"use_{svc}"] = data.get(f"use_{svc}", True)
    if not values["presence"]:
        values["presence"] = "wifi" if (values["phone_ip"] or values["phone_mac"]) else "off"
    if not values["hub_token"]:
        values["hub_token"] = secrets.token_urlsafe(32)      # the key arms and the interface use
    VALUES = values
    if first or any(data.get(k) != v for k, v in values.items()):
        save()
    for key, (env, _) in FIELDS.items():
        if key in ("phone_ip", "phone_mac") and values.get("presence") == "off":
            os.environ.pop(env, None)          # presence switched off: the phone is not looked for
            continue
        if values.get(key) not in (None, ""):
            os.environ[env] = str(values[key])
    # Servers and plugins that need a switched-off service are not loaded (mcphost reads this).
    os.environ["AURORA_OFF_SERVICES"] = ",".join(s for s in SERVICES if values.get(f"use_{s}") is False)
    return values


def save():
    with _lock:
        PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(VALUES, indent=1, ensure_ascii=False), encoding="utf-8")
        os.chmod(tmp, 0o600)
        tmp.replace(PATH)


def get(key, default=None):
    v = VALUES.get(key)
    return default if v in (None, "") else v


def public():
    """For the interface: everything but the keys, which only say whether they are set."""
    out = {k: v for k, v in VALUES.items() if k not in SECRET_KEYS}
    out.update({f"{k}_set": bool(VALUES.get(k)) for k in SECRET_KEYS})
    return out


def update(changes):
    """Apply changes from the interface; empty keys keep the stored ones. -> changed keys."""
    changed = []
    for key, value in changes.items():
        if key not in FIELDS and key != "setup_done" and not key.startswith("use_"):
            continue
        if key in SECRET_KEYS and not value:
            continue
        if isinstance(value, str):
            value = value.strip()
        if VALUES.get(key) != value:
            VALUES[key] = value
            changed.append(key)
    if changed:
        save()
        log.info("settings changed: %s", ", ".join(k if k not in SECRET_KEYS else f"{k} (hidden)" for k in changed))
    return changed


def language_labels():
    """For the interface: {code: native name} of every language pack (packages/lang, each pack's base.json)."""
    import lang
    return lang.aurora_lang.available()


def language_name():
    """The configured language's English name, for prompts to the model ("answer in Turkish")."""
    import lang
    return lang.L().english
