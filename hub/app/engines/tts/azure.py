"""Microsoft Azure neural voices, with the user's own key and region. The text goes to Microsoft."""

from engines import http, json_call, locale

ID = "azure"
NAME = "Microsoft Azure"
KIND = "cloud"
NOTE = "Neural voices. Free up to 500,000 characters a month, then paid."
LICENSE = "Microsoft's terms"
KEYS = ("azure_tts_key", "azure_tts_region")
ORDER = 20
DEFAULT = {"tr": "tr-TR-EmelNeural"}


def _base(key):
    return f"https://{key('azure_tts_region')}.tts.speech.microsoft.com/cognitiveservices"


def voices(code, key):
    data = json_call(f"{_base(key)}/voices/list", headers={"Ocp-Apim-Subscription-Key": key("azure_tts_key")})
    loc = locale(code)
    out = []
    for v in data or []:
        own = v.get("Locale") == loc
        multi = loc in (v.get("SecondaryLocaleList") or []) or "Multilingual" in v.get("ShortName", "")
        if own or multi:
            out.append({"id": v["ShortName"], "name": v.get("LocalName") or v.get("DisplayName") or v["ShortName"],
                        "gender": (v.get("Gender") or "").lower(), "note": "" if own else "Multilingual"})
    return sorted(out, key=lambda v: (v["note"] != "", v["name"]))


def _esc(text):
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def say(text, voice, code, key):
    loc = locale(code)
    voice = voice or DEFAULT.get(code, "en-US-AvaMultilingualNeural")
    inner = _esc(text) if voice.startswith(loc) else f"<lang xml:lang='{loc}'>{_esc(text)}</lang>"
    body = (f"<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' xml:lang='{loc}'>"
            f"<voice name='{voice}'>{inner}</voice></speak>")
    raw, _ = http(f"{_base(key)}/v1", body.encode("utf-8"),
                  {"Ocp-Apim-Subscription-Key": key("azure_tts_key"), "Content-Type": "application/ssml+xml",
                   "X-Microsoft-OutputFormat": "raw-24khz-16bit-mono-pcm", "User-Agent": "Aurora"}, "POST")
    return raw, 24000, 1
