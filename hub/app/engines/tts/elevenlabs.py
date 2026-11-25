"""ElevenLabs, with the user's own key: the most natural voices, and the user's cloned ones. The text goes to
ElevenLabs."""

import json
import urllib.parse

from engines import EngineError, http, json_call

ID = "elevenlabs"
NAME = "ElevenLabs"
KIND = "cloud"
NOTE = "The most natural voices, and your own cloned ones. Paid by characters."
LICENSE = "ElevenLabs' terms"
KEYS = ("elevenlabs_key",)
ORDER = 21
API = "https://api.elevenlabs.io/v1"
MODEL = "eleven_multilingual_v2"


def voices(code, key):
    data = json_call(f"{API}/voices", headers={"xi-api-key": key("elevenlabs_key")})
    return [{"id": v["voice_id"], "name": v.get("name") or v["voice_id"],
             "gender": ((v.get("labels") or {}).get("gender") or "").lower(),
             "note": "Your voice" if v.get("category") in ("cloned", "generated", "professional") else ""}
            for v in (data or {}).get("voices", [])]


def say(text, voice, code, key):
    if not voice:
        vs = voices(code, key)
        if not vs:
            raise EngineError("no ElevenLabs voice")
        voice = vs[0]["id"]
    raw, _ = http(f"{API}/text-to-speech/{urllib.parse.quote(voice)}?output_format=pcm_24000",
                  json.dumps({"text": text, "model_id": MODEL, "language_code": code}).encode(),
                  {"xi-api-key": key("elevenlabs_key"), "Content-Type": "application/json"}, "POST")
    return raw, 24000, 1


def quota(key):
    """The provider's own count for this billing period."""
    d = json_call(f"{API}/user/subscription", headers={"xi-api-key": key("elevenlabs_key")})
    return {"used": d.get("character_count"), "limit": d.get("character_limit"),
            "resets": d.get("next_character_count_reset_unix")}
