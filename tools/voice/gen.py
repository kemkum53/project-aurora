"""Stage 1 of a Piper voice (tutorials/voice): a training set read by Chatterbox Multilingual in one reference voice.

    python gen.py <name> <reference.wav> [--language tr] [--count 1200]

Writes data/<name>/wav/NNNNN.wav and data/<name>/metadata.csv (id|text), 22050 Hz mono (Piper's "medium" rate).
The sentences are sentences/<language>/*.txt, assistant-style lines first (what Aurora says most), then
general ones. Resumable: sentences already written are skipped. Needs an NVIDIA GPU (~1 s per sentence).
"""
import argparse
import pathlib
import random

import torch
import torchaudio
from chatterbox.mtl_tts import ChatterboxMultilingualTTS

HERE = pathlib.Path(__file__).parent
ap = argparse.ArgumentParser()
ap.add_argument("name", help="the voice's name, e.g. deniz")
ap.add_argument("reference", help="8-15 s of one clean speaker (WAV)")
ap.add_argument("--language", default="tr", help="a Chatterbox Multilingual language code with a sentences/ folder")
ap.add_argument("--count", type=int, default=1200, help="how many sentences (1200 is about 1.5 hours)")
a = ap.parse_args()

folder = HERE / "sentences" / a.language
files = sorted(folder.glob("*.txt"), key=lambda f: (f.stem != "assistant", f.stem))
if not files:
    raise SystemExit(f"no sentences in {folder}: add one or more .txt files, a sentence per line")
lines = []
for f in files:
    part = [line.strip() for line in f.read_text(encoding="utf-8").splitlines() if line.strip()]
    if f.stem != "assistant":
        random.Random(7).shuffle(part)
    lines += part
lines = lines[:a.count]

out = HERE / "data" / a.name
(out / "wav").mkdir(parents=True, exist_ok=True)
meta = out / "metadata.csv"
done = {line.split("|", 1)[0] for line in meta.read_text(encoding="utf-8").splitlines()} if meta.exists() else set()

model = ChatterboxMultilingualTTS.from_pretrained(device="cuda")
model.prepare_conditionals(a.reference)       # the voice once, not per sentence
for i, text in enumerate(lines):
    uid = f"{i:05d}"
    if uid in done:
        continue
    torch.manual_seed(i)
    wav = model.generate(text, language_id=a.language)
    wav = torchaudio.functional.resample(wav, model.sr, 22050)
    torchaudio.save(str(out / "wav" / f"{uid}.wav"), wav, 22050)
    with meta.open("a", encoding="utf-8") as f:
        f.write(f"{uid}|{text}\n")
    print(uid, round(wav.shape[-1] / 22050, 1), "s", flush=True)
print("done", a.name)
