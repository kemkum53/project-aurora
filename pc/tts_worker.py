"""Aurora PC's voice engine, in its own Python environment (tts_engine.py installs it and starts this).

One JSON message per line on stdin, one answer per line on stdout; everything else goes to stderr.
    {"op": "load", "engine": "xtts", "path": ".../engines/tts/xtts.py", "device": "cuda"|"cpu"|"auto"}
        -> {"ok": true, "speakers": [...], "vram_mb": n}
    {"op": "say", "text", "language", "speaker"? (XTTS studio voice), "ref"? (a reference recording)}
        -> {"ok": true, "wav": base64, "ms": n}
    {"op": "quit"}
"""
import base64
import io
import json
import os
import re
import sys
import time
import wave

OUT = sys.stdout
sys.stdout = sys.stderr            # the engines print; only answers go to the real stdout

ENGINE = None
MOD = None
NAME = ""
SR = 24000


def answer(obj):
    OUT.write(json.dumps(obj) + "\n")
    OUT.flush()


def wav_bytes(samples, rate):
    import numpy as np
    pcm = (np.clip(np.asarray(samples, dtype=np.float32), -1, 1) * 32767).astype("<i2").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def sentences(text, limit=220):
    """Sentences short enough for the models (XTTS stops at ~250 characters in Turkish)."""
    parts = [p.strip() for p in re.split(r"(?<=[.!?…])\s+", text.strip()) if p.strip()]
    out = []
    for p in parts:
        while len(p) > limit:
            cut = p.rfind(",", 0, limit)
            cut = cut if cut > 40 else p.rfind(" ", 0, limit)
            out.append(p[:cut + 1].strip())
            p = p[cut + 1:].strip()
        out.append(p)
    return out or [text]


def engine_module(path):
    """The engine's file (engines/tts/<id>.py, or the user's own): its load() and say() run here."""
    import importlib.util
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))      # "from tts_worker import sentences"
    spec = importlib.util.spec_from_file_location("aurora_tts_engine", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load(engine, device, path):
    global ENGINE, NAME, SR, MOD
    import torch
    if device in ("auto", "", None):
        device = "cuda" if torch.cuda.is_available() else "cpu"
    MOD = engine_module(path)
    os.environ.update(getattr(MOD, "ENV", {}) or {})
    ENGINE, SR, speakers = MOD.load(device)
    NAME = engine
    vram = int(torch.cuda.memory_allocated() / 2**20) if device == "cuda" else 0
    return {"speakers": list(speakers or []), "vram_mb": vram, "device": device}


def say(text, language, speaker=None, ref=None):
    import numpy as np
    samples = MOD.say(ENGINE, text, language, speaker=speaker, ref=ref)
    if hasattr(samples, "cpu"):
        samples = samples.cpu().numpy()
    return wav_bytes(np.asarray(samples, dtype=np.float32).reshape(-1), SR)


def main():
    for line in sys.stdin:
        try:
            msg = json.loads(line)
            op = msg.get("op")
            if op == "quit":
                return
            t0 = time.monotonic()
            if op == "load":
                info = load(msg["engine"], msg.get("device") or "auto", msg["path"])
                answer({"ok": True, **info, "ms": int((time.monotonic() - t0) * 1000)})
            elif op == "say":
                data = say(str(msg.get("text") or ""), str(msg.get("language") or "en"),
                           msg.get("speaker"), msg.get("ref"))
                answer({"ok": True, "wav": base64.b64encode(data).decode(), "ms": int((time.monotonic() - t0) * 1000)})
            else:
                answer({"ok": False, "error": f"unknown op {op}"})
        except Exception as e:      # noqa: BLE001 - the app shows it
            answer({"ok": False, "error": f"{type(e).__name__}: {e}"[:500]})


if __name__ == "__main__":
    main()
