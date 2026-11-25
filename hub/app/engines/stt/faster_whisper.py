"""faster-whisper in the hub's own process (packages/stt/aurora_stt.py): Whisper on the CPU of a Raspberry Pi
("small" in int8, a sentence in a few seconds) or on a graphics card if the hub has one. The model can be a
faster-whisper size, a Hugging Face repository of a CTranslate2 model or a folder with one (a fine-tuned model
of your own works the same way)."""

import aurora_stt

ID = "faster_whisper"
NAME = "faster-whisper"
NOTE = "Whisper in the hub itself"
LICENSE = "MIT (the Whisper models: MIT)"
ORDER = 0
MODELS = ["auto", "tiny", "base", "small", "medium", "large-v3-turbo"]


def available():
    return aurora_stt.available()


def describe(status):
    return aurora_stt.describe(status) if status.get("model") else ""


class Engine(aurora_stt.Engine):
    pass
