"""Chatterbox Multilingual (Resemble AI, MIT): voices from a short recording, 23 languages; slower than XTTS
(~1.5x the length of the sentence) and ~3.5 GB of graphics memory."""

ID = "chatterbox"
NAME = "Chatterbox Multilingual"
LICENSE = "MIT"
LICENSE_URL = "https://github.com/resemble-ai/chatterbox"
ACCEPT = False
DEFAULT = False
VRAM_MB = 3700
DOWNLOAD = "~5 GB"
TORCH = True
PIP = ["chatterbox-tts", "setuptools<81"]
LANGUAGES = ["ar", "da", "de", "el", "en", "es", "fi", "fr", "he", "hi", "it", "ja", "ko", "ms", "nl", "no", "pl",
             "pt", "ru", "sv", "sw", "tr", "zh"]
CLONES = True
SPEAKERS = False
ENV = {}

# below: runs in the engine's own Python (tts_worker.py) -------------------------------------------------------


def load(device):
    from chatterbox.mtl_tts import ChatterboxMultilingualTTS
    model = ChatterboxMultilingualTTS.from_pretrained(device=device)
    return model, model.sr, []


def say(model, text, language, speaker=None, ref=None):
    """Sentence by sentence (long text drifts), with a short pause between them."""
    import numpy as np
    from tts_worker import sentences
    gap = np.zeros(int(model.sr * 0.18), dtype=np.float32)
    pieces = []
    for s in sentences(text):
        pieces += [model.generate(s, language_id=language, audio_prompt_path=ref or None)[0].cpu().numpy(), gap]
    return np.concatenate(pieces[:-1])
