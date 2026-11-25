"""Synthetic clips for a custom wake word: positives (the phrase) and negatives (phrases that sound
close but are not it), from Piper voices in the user's language and the English LibriTTS-R generator
(hundreds of speakers). Output: 16 kHz mono WAV files under /data/clips/<model>/, the layout
openWakeWord's train.py expects.

    python gen.py words.json [--scale 0.01]      (a small scale for a timing run)
"""
import argparse
import json
import pathlib
import shutil
import sys
import tempfile
import time
import urllib.request
import uuid

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

DATA = pathlib.Path("/data")
VOICES = "https://huggingface.co/rhasspy/piper-voices/resolve/main"
GENERATOR = "https://github.com/rhasspy/piper-sample-generator/releases/download/v2.0.0/en_US-libritts_r-medium.pt"


def fetch(url, path):
    if not path.exists():
        print("download", path.name, flush=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".part")
        urllib.request.urlretrieve(url, tmp)
        tmp.rename(path)
    return path


def voice(name):
    """A Piper voice like en_US-lessac-medium: its .onnx and .onnx.json."""
    lang, rest = name.split("-", 1)
    speaker, quality = rest.rsplit("-", 1)
    base = f"{VOICES}/{lang.split('_')[0]}/{lang}/{speaker}/{quality}/{name}"
    path = DATA / "models" / f"{name}.onnx"
    fetch(base + ".onnx.json", path.with_suffix(".onnx.json"))
    return fetch(base + ".onnx", path)


def generator():
    """The English multi-speaker generator; its config comes with the package's repository (/opt/psg/models)."""
    path = fetch(GENERATOR, DATA / "models" / "en_US-libritts_r-medium.pt")
    cfg = path.with_name(path.name + ".json")
    if not cfg.exists():
        shutil.copy(pathlib.Path("/opt/psg/models") / cfg.name, cfg)
    return path


def to_16k(src, dst):
    """Every clip as 16 kHz mono int16 under dst; returns the count."""
    dst.mkdir(parents=True, exist_ok=True)
    n = 0
    for f in pathlib.Path(src).glob("*.wav"):
        audio, rate = sf.read(f, dtype="float32")
        if audio.ndim > 1:
            audio = audio.mean(axis=1)
        if rate != 16000:
            audio = resample_poly(audio, 16000, rate)
        sf.write(dst / f"{uuid.uuid4().hex}.wav", np.clip(audio, -1, 1), 16000, subtype="PCM_16")
        n += 1
    return n


def generate(texts, count, out, piper_voices, en_share):
    """count clips into out: en_share of them from the English generator, the rest from the Piper voices."""
    from piper_sample_generator.__main__ import generate_samples, generate_samples_onnx
    have = len(list(out.glob("*.wav"))) if out.exists() else 0
    if have >= 0.95 * count:
        print(f"{out.name}: {have} already", flush=True)
        return
    n_en = int((count - have) * en_share)
    n_native = count - have - n_en
    with tempfile.TemporaryDirectory() as tmp:
        t0 = time.time()
        if n_native:
            generate_samples_onnx(text=texts["native"], output_dir=f"{tmp}/native", model=piper_voices, max_samples=n_native,
                                  length_scales=(0.8, 0.9, 1.0, 1.1, 1.25), noise_scales=(0.5, 0.667, 0.85),
                                  noise_scale_ws=(0.6, 0.8, 1.0))
            print(f"{out.name}: {n_native} native clips in {time.time() - t0:.0f} s", flush=True)
        t0 = time.time()
        if n_en:
            generate_samples(text=texts["english"], output_dir=f"{tmp}/en", model=generator(),
                             max_samples=n_en, batch_size=16, max_speakers=800,
                             length_scales=(0.8, 0.9, 1.0, 1.1, 1.25), slerp_weights=(0.3, 0.5, 0.7))
            print(f"{out.name}: {n_en} generator clips in {time.time() - t0:.0f} s", flush=True)
        for d in ("native", "en"):
            if pathlib.Path(tmp, d).exists():
                to_16k(pathlib.Path(tmp, d), out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("words")
    ap.add_argument("--scale", type=float, default=1.0)
    a = ap.parse_args()
    w = json.loads(pathlib.Path(a.words).read_text(encoding="utf-8"))
    out = DATA / "clips" / w["model_name"]
    piper_voices = [str(voice(v)) for v in w["voices"]]
    n, n_val = int(w["n_samples"] * a.scale), int(w["n_samples_val"] * a.scale)
    pos = {"native": w["positive"], "english": w["positive_english"]}
    neg = {"native": w["negative"], "english": w["negative_english"]}
    t0 = time.time()
    generate(pos, n, out / "positive_train", piper_voices, w["english_share"])
    generate(pos, n_val, out / "positive_test", piper_voices, w["english_share"])
    generate(neg, n, out / "negative_train", piper_voices, w["english_share"])
    generate(neg, n_val, out / "negative_test", piper_voices, w["english_share"])
    print(f"done in {time.time() - t0:.0f} s", flush=True)


if __name__ == "__main__":
    sys.exit(main())
