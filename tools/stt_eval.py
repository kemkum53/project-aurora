"""Score speech recognition settings or models against the commands checked on the HUD's speech page.

    HUB_URL=http://<hub>:8090 HUB_TOKEN=... python tools/stt_eval.py [model ...] [--cpu] [--hotwords "Aurora ..."]

Downloads the checked clips once (to ~/.aurora-stt-eval), runs each model through packages/stt (faster-whisper,
the same settings the app uses) and prints word error rate, exact sentences, made-up text on clips with no speech,
and time. Models: a size ("small", "large-v3-turbo"), a Hugging Face repository or a folder (CTranslate2 format).
"""

import argparse
import json
import os
import pathlib
import sys
import time
import urllib.request
import wave

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "packages" / "stt"))
sys.path.insert(0, str(ROOT / "hub" / "app"))
import aurora_stt  # noqa: E402
from speechlog import edits, norm  # noqa: E402

CACHE = pathlib.Path.home() / ".aurora-stt-eval"


def fetch():
    url, token = os.environ.get("HUB_URL", "").rstrip("/"), os.environ.get("HUB_TOKEN", "")
    if not url or not token:
        sys.exit("HUB_URL and HUB_TOKEN are needed")

    def get(path):
        req = urllib.request.Request(url + path, headers={"Authorization": "Bearer " + token})
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read()
    items = json.loads(get("/api/hub/speech?only=checked&limit=1000"))["items"]
    CACHE.mkdir(exist_ok=True)
    for m in items:
        wav = CACHE / f"{m['id']}.wav"
        if not wav.exists():
            wav.write_bytes(get(f"/api/hub/speech/wav?id={m['id']}"))
    (CACHE / "items.json").write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    return items


def pcm_of(cid):
    with wave.open(str(CACHE / f"{cid}.wav")) as w:
        return w.readframes(w.getnframes())


def score(model, items, device, hotwords):
    eng = aurora_stt.Engine(device=device, model=model, cache=str(pathlib.Path.home() / ".aurora" / "models"))
    eng.start()
    eng._loading.join()
    if eng.model is None:
        print(f"{model}: did not load ({eng.state.get('error')})")
        return
    errs = words = exact = invented = silent = 0
    t0 = time.monotonic()
    for m in items:
        hyp = eng.transcribe(pcm_of(m["id"]), "en", hotwords)
        ref = m["truth"] or ""
        if not ref:
            silent += 1
            invented += bool(norm(hyp))
            continue
        e = edits(norm(ref).split(), norm(hyp).split())
        errs, words, exact = errs + e, words + len(norm(ref).split()), exact + (e == 0)
        if e:
            print(f"   {model}: {ref!r} -> {hyp!r}")
    spoken = len(items) - silent
    print(f"{eng.status().get('model')} on {eng.status().get('device')}: WER {errs / max(words, 1):.1%}, "
          f"exact {exact}/{spoken}, made-up text on {invented}/{silent} clips without speech, "
          f"{(time.monotonic() - t0) / max(len(items), 1) * 1000:.0f} ms per clip")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("models", nargs="*", default=["auto"])
    ap.add_argument("--cpu", action="store_true")
    ap.add_argument("--hotwords", default="")
    a = ap.parse_args()
    items = fetch()
    print(f"{len(items)} checked clips")
    for model in a.models:
        score(model, items, "cpu" if a.cpu else "auto", a.hotwords)


if __name__ == "__main__":
    main()
