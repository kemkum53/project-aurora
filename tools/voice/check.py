"""Stage 2 of a Piper voice (tutorials/voice): keep only the sentences the generator read right.

    python check.py data/<name> [--language tr] [--device cuda]

Whisper (large-v3-turbo) transcribes each clip; its character error rate against the text decides. Writes
data/<name>/check.csv (id|cer|heard, resumable) and data/<name>/metadata.clean.csv (the kept clips, Piper's
format). A clip stays when its CER is at most 0.12 and it is 0.8 to 15 seconds long: a generator sometimes cuts
a sentence short, repeats a word or adds a breath at the end.
"""
import argparse
import re
import unicodedata
from pathlib import Path

import numpy as np
import soundfile as sf
from faster_whisper import WhisperModel

ap = argparse.ArgumentParser()
ap.add_argument("data", help="the folder gen.py wrote (data/<name>)")
ap.add_argument("--language", default="tr")
ap.add_argument("--device", default="cpu", help="cpu or cuda")
ap.add_argument("--max-cer", type=float, default=0.12)
a = ap.parse_args()
d = Path(a.data)
model = WhisperModel("large-v3-turbo", device=a.device, compute_type="int8" if a.device == "cpu" else "float16")


def audio16k(path):
    """The clip as 16 kHz float samples."""
    x, rate = sf.read(str(path), dtype="float32")
    if x.ndim > 1:
        x = x.mean(axis=1)
    n = int(len(x) * 16000 / rate)
    return np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)


def norm(s):
    if a.language in ("tr", "az"):
        s = s.replace("I", "ı").replace("İ", "i")      # Turkish dotted and dotless i
    s = unicodedata.normalize("NFC", s.lower())
    return re.sub(r"[^\w ]", "", re.sub(r"\s+", " ", s)).strip()


def cer(ref, heard):
    ref, heard = norm(ref), norm(heard)
    prev = list(range(len(heard) + 1))
    for i in range(1, len(ref) + 1):
        cur = [i] + [0] * len(heard)
        for j in range(1, len(heard) + 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ref[i - 1] != heard[j - 1]))
        prev = cur
    return prev[-1] / max(1, len(ref))


rows = [line.split("|", 1) for line in (d / "metadata.csv").read_text(encoding="utf-8").splitlines() if "|" in line]
done = {}
out = d / "check.csv"
if out.exists():
    for line in out.read_text(encoding="utf-8").splitlines():
        uid, c, _ = line.split("|", 2)
        done[uid] = float(c)
with out.open("a", encoding="utf-8") as f:
    for uid, text in rows:
        if uid in done:
            continue
        segs, _ = model.transcribe(audio16k(d / "wav" / f"{uid}.wav"), language=a.language, beam_size=1,
                                   condition_on_previous_text=False)
        heard = " ".join(s.text.strip() for s in segs)
        done[uid] = cer(text, heard)
        f.write(f"{uid}|{done[uid]:.3f}|{heard}\n")
        f.flush()

keep, total = [], 0.0
for uid, text in rows:
    secs = sf.info(str(d / "wav" / f"{uid}.wav")).duration
    if done.get(uid, 1) <= a.max_cer and 0.8 <= secs <= 15:
        keep.append(f"{uid}.wav|{text}")
        total += secs
(d / "metadata.clean.csv").write_text("\n".join(keep) + "\n", encoding="utf-8")
bad = sorted(((c, u) for u, c in done.items() if c > a.max_cer), reverse=True)
print(f"kept {len(keep)} of {len(rows)} ({total / 3600:.2f} h); worst: {bad[:5]}")
