"""Google Cloud Text-to-Speech (Chirp 3 HD, WaveNet), with the user's own API key. The text goes to Google."""

import base64
import urllib.parse

from engines import from_wav, json_call, locale

ID = "google"
NAME = "Google Cloud"
KIND = "cloud"
NOTE = "Chirp 3 HD and WaveNet voices. A small free amount each month, then paid."
LICENSE = "Google Cloud's terms"
KEYS = ("google_tts_key",)
ORDER = 22
API = "https://texttospeech.googleapis.com/v1"


def voices(code, key):
    loc = locale(code)
    data = json_call(f"{API}/voices?languageCode={loc}&key={urllib.parse.quote(key('google_tts_key'))}")
    out = [{"id": v["name"], "name": v["name"].replace(f"{loc}-", ""), "gender": (v.get("ssmlGender") or "").lower(),
            "note": "Chirp 3 HD" if "Chirp3" in v["name"] else ("WaveNet" if "Wavenet" in v["name"] else "")}
           for v in (data or {}).get("voices", []) if loc in v.get("languageCodes", [])]
    rank = {"Chirp 3 HD": 0, "WaveNet": 1}
    return sorted(out, key=lambda v: (rank.get(v["note"], 2), v["name"]))


def say(text, voice, code, key):
    loc = locale(code)
    body = {"input": {"text": text}, "voice": {"languageCode": loc, **({"name": voice} if voice else {})},
            "audioConfig": {"audioEncoding": "LINEAR16", "sampleRateHertz": 24000}}
    d = json_call(f"{API}/text:synthesize?key={urllib.parse.quote(key('google_tts_key'))}", body)
    return from_wav(base64.b64decode(d["audioContent"]))
