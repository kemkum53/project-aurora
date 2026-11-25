# Voice engines

Aurora's speech is made of three parts, and each engine behind them is one short file. To use another model,
write a file like the ones below. Nothing else in Aurora has to change: the file shows up in **Settings > Voice**.

| Part | Where it runs | Files | Your own files go to |
|---|---|---|---|
| Wake word | each device (Aurora PC: `pc/voice.py`) | `pc/engines/wake/*.py` | `<AURORA_HOME>/engines/wake/` |
| Speech recognition | a PC's graphics card first (`packages/stt`), else the hub | `hub/app/engines/stt/*.py` | `/state/engines/stt/` on the hub |
| Voice of the replies | a PC's graphics card first, else the hub (Piper) or a cloud | `pc/engines/tts/*.py`, `hub/app/engines/tts/*.py` | `<AURORA_HOME>/engines/tts/`, `/state/engines/tts/` |

A file in "your own" folder survives updates. If it has the same `ID` as a built-in engine, it takes that
engine's place. `<AURORA_HOME>` is `%LOCALAPPDATA%\Aurora`. `/state` is the hub's state volume (`./state` next
to `docker-compose.yml`).

What Aurora ships with, and why:

| Engine | Licence | Notes |
|---|---|---|
| openWakeWord | MIT (ready models: CC BY-NC-SA 4.0) | "Hey Jarvis", "Alexa", ... and models you train (`tutorials/wake-word`) |
| faster-whisper (Whisper) | MIT | large-v3-turbo on a GPU, small on a CPU |
| Piper | MIT (each voice has its own licence) | on the hub, always there, the fallback of every other voice |
| XTTS-v2 | Coqui Public Model License (non-commercial) | installed only after the user accepts it |
| Chatterbox Multilingual | MIT | |
| Azure, ElevenLabs, Google | their terms, your key | the text of each reply goes to that company |

Some models are left out because of their licences or their size, for example F5-TTS (CC BY-NC weights), Fish
Speech or Kokoro. For your own use you can add any of them with a file like the ones below. Before you share the
result, check the model's licence.

## A voice on the PC (`pc/engines/tts/<id>.py`)

The app reads only the constants at the top. `load()` and `say()` run in the engine's own Python 3.11
(`<AURORA_HOME>/tts/<id>`), which is installed with its `PIP` packages when you press **Install**.

```python
"""Piper on the PC: fast even without a graphics card, a voice is a .onnx model."""
ID = "piper_pc"
NAME = "Piper (PC)"
LICENSE = "GPL-3.0 (piper1-gpl)"
LICENSE_URL = "https://github.com/OHF-Voice/piper1-gpl"
ACCEPT = False             # True: the licence is shown and must be accepted first
DEFAULT = False
VRAM_MB = 0
DOWNLOAD = "~30 MB"
TORCH = False              # no PyTorch needed
PIP = ["piper-tts"]
LANGUAGES = ["tr", "en"]
CLONES = False             # cannot speak in the voice of a recording
SPEAKERS = True            # its voices are its models
ENV = {}

MODELS = {"tr": "C:/voices/tr_TR-deniz-medium.onnx", "en": "C:/voices/en_US-lessac-medium.onnx"}


def load(device):
    from piper import PiperVoice
    voices = {code: PiperVoice.load(path) for code, path in MODELS.items()}
    return voices, voices["tr"].config.sample_rate, list(MODELS)


def say(model, text, language, speaker=None, ref=None):
    import numpy as np
    voice = model.get(language) or next(iter(model.values()))
    return np.concatenate([c.audio_float_array for c in voice.synthesize(text)])
```

- `load(device)` returns `(model, sample rate, [speaker names])`. `device` is `"cuda"` or `"cpu"`.
- `say(...)` returns float samples between -1 and 1. `speaker` is a pack voice's `speaker`; `ref` is the path of
  a WAV to clone (for engines with `CLONES = True`).
- The voices in the pack (`pc/voices/voices.json`) with a recording (`ref`) work with every engine that clones.
  A voice with a `speaker` works with the engines named in its `engines`.

## A voice on the hub (`hub/app/engines/tts/<id>.py`)

```python
from engines import http, locale

ID = "myvoice"
NAME = "My voice server"
KIND = "local"            # "cloud": shown under the cloud voices, counted in the usage
NOTE = "A TTS server on my network"
LICENSE = "MIT"
KEYS = ()                 # config keys it needs, e.g. ("myvoice_key",)
ORDER = 30


def voices(code, key):
    return [{"id": "anna", "name": "Anna", "gender": "female", "note": ""}]


def say(text, voice, code, key):
    raw, _ = http("http://192.168.1.30:5002/api/tts?text=" + text, timeout=60)
    return raw[44:], 22050, 1          # pcm_s16le, rate, channels
```

`key(name)` returns a config value (a typed key that is not saved yet comes first). `engines/tts/piper.py` and
`azure.py` are complete examples.

## Speech recognition on the hub (`hub/app/engines/stt/<id>.py`)

```python
ID = "vosk"
NAME = "Vosk"
NOTE = "Small and fast, less accurate"
LICENSE = "Apache-2.0"
ORDER = 20
MODELS = []


def available():
    try:
        import vosk  # noqa: F401
        return True
    except ImportError:
        return False


def describe(status):
    return "CPU · Vosk"


class Engine:
    def __init__(self, device="auto", model="auto", cache=None): ...
    def start(self): ...
    def configure(self, device=None, model=None): ...
    def status(self): return {"state": "ready", "model": "vosk", "device": "cpu"}
    def transcribe(self, pcm, language="en", hotwords=""): ...   # 16 kHz mono s16le -> text
```

The hub's image has only what Aurora ships with. A package your engine needs (here `vosk`) goes into the image:
add a `pip install` line to `hub/Dockerfile`, or install it into a running container.

## A wake word engine on the PC (`pc/engines/wake/<id>.py`)

`ID`, `NAME`, `LICENSE`, `FRAME` (samples of 16 kHz audio per call), `known(name)` and a
`Detector(name)` class with `.name`, `.predict(frame) -> score 0..1` and `.reset()`. See
`pc/engines/wake/openwakeword.py`. To choose the engine, set `"voice_cfg": {"wake_engine": "<id>"}` in
`<AURORA_HOME>/config.json`; the voice loop switches to it without a restart.
