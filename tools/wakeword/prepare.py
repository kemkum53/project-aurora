"""Stage 2 data for openWakeWord's trainer, into /data (resumes; what is there is kept):

    rirs/        room impulse responses (MIT survey, 16 kHz WAV)
    background/  background sound and music: a few shards of AudioSet's balanced set (CC BY 4.0), 16 kHz WAV

    python /tools/prepare.py [--shards 3]

The negative features (openwakeword_features_ACAV100M_2000_hrs_16bit.npy, validation_set_features.npy) are
plain downloads, see tutorials/wake-word.
"""
import argparse
import io
import json
import pathlib
import urllib.request

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

DATA = pathlib.Path("/data")
HF = "https://huggingface.co"


def get(url):
    with urllib.request.urlopen(url) as r:
        return r.read()


def mono16k(audio, rate):
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    if rate != 16000:
        audio = resample_poly(audio, 16000, rate)
    return np.clip(audio, -1, 1)


def rirs():
    out = DATA / "rirs"
    out.mkdir(exist_ok=True)
    files = json.loads(get(f"{HF}/api/datasets/davidscripka/MIT_environmental_impulse_responses/tree/main/16khz"))
    for f in files:
        dst = out / pathlib.Path(f["path"]).name
        if not dst.exists():
            audio, rate = sf.read(io.BytesIO(get(f"{HF}/datasets/davidscripka/MIT_environmental_impulse_responses/resolve/main/{f['path']}")),
                                  dtype="float32")
            sf.write(dst, mono16k(audio, rate), 16000, subtype="PCM_16")
    print("rirs:", len(list(out.glob("*.wav"))), flush=True)


def background(shards):
    import pyarrow.parquet as pq
    out = DATA / "background"
    out.mkdir(exist_ok=True)
    tmp = DATA / "audioset"
    tmp.mkdir(exist_ok=True)
    for i in range(shards):
        done = tmp / f"{i:02d}.done"
        if done.exists():
            continue
        part = tmp / f"{i:02d}.parquet"
        if not part.exists():
            print("download AudioSet shard", i, flush=True)
            urllib.request.urlretrieve(f"{HF}/datasets/agkphysics/AudioSet/resolve/main/data/bal_train/{i:02d}.parquet", part)
        table = pq.read_table(part)
        col = "audio" if "audio" in table.column_names else next(c for c in table.column_names if "audio" in c.lower())
        n = 0
        for k, row in enumerate(table.column(col).to_pylist()):
            try:
                audio, rate = sf.read(io.BytesIO(row["bytes"]), dtype="float32")
            except Exception:
                continue
            sf.write(out / f"as{i:02d}_{k:05d}.wav", mono16k(audio, rate), 16000, subtype="PCM_16")
            n += 1
        print(f"shard {i}: {n} clips", flush=True)
        part.unlink()
        done.touch()
    print("background:", len(list(out.glob("*.wav"))), flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--shards", type=int, default=3)
    a = ap.parse_args()
    rirs()
    background(a.shards)
