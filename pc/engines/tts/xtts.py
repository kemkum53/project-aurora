"""XTTS-v2 (Coqui): fast (a sentence in ~1 s on an RTX 3060), ~2 GB of graphics memory, 58 studio voices and
any voice from a short recording. Licence: Coqui Public Model License, personal and non-commercial use only; the
user accepts it before it is installed."""

ID = "xtts"
NAME = "XTTS-v2"
LICENSE = "Coqui Public Model License: personal, non-commercial use only"
LICENSE_URL = "https://coqui.ai/cpml"
ACCEPT = True                    # the licence is shown and accepted before installing
DEFAULT = True                   # offered first
VRAM_MB = 2200
DOWNLOAD = "~4.5 GB"
TORCH = True                     # PyTorch (CUDA) is installed with it
PIP = ["coqui-tts==0.28.0", "transformers>=4.57,<5", "six"]
LANGUAGES = ["en", "es", "fr", "de", "it", "pt", "pl", "tr", "ru", "nl", "cs", "ar", "zh", "ja", "hu", "ko", "hi"]
CLONES = True                    # speaks in the voice of a short recording
SPEAKERS = True                  # has voices of its own (the pack's "studio" voices)
ENV = {"COQUI_TOS_AGREED": "1"}  # the user accepted the licence before it was installed
LANG = {"zh": "zh-cn"}

# below: runs in the engine's own Python (tts_worker.py) -------------------------------------------------------


def load(device):
    """-> (model, sample rate, [speaker names])"""
    from TTS.api import TTS
    model = TTS("tts_models/multilingual/multi-dataset/xtts_v2").to(device)
    return model, model.synthesizer.output_sample_rate, list(model.synthesizer.tts_model.speaker_manager.name_to_id)


def say(model, text, language, speaker=None, ref=None):
    """-> float samples. One call: XTTS splits the sentences itself and keeps the voice's conditioning between them
    (per-sentence calls were ~2x slower, 2026-11-21)."""
    kw = {"speaker_wav": ref} if ref else {"speaker": speaker or "Ana Florence"}
    return model.tts(text, language=LANG.get(language, language), split_sentences=True, **kw)
