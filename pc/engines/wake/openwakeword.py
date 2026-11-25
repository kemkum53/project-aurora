"""openWakeWord (MIT; the ready models: CC BY-NC-SA 4.0): "Hey Jarvis", "Alexa", "Hey Mycroft", "Hey Rhasspy",
Aurora's own "Hey Aurora" (packages/wakewords, in the app's wakewords folder), and a model you trained yourself
(tutorials/wake-word) as <AURORA_HOME>/wakewords/<name>.onnx: added on Aurora's Settings > Voice, the hub hands it
over itself.

A wake word engine file has ID, NAME, LICENSE, FRAME (samples of 16 kHz audio per call), optionally FORMAT and
words() (what it tells the hub it runs and has built in), known(name) and
Detector(name) with .name, .predict(frame int16 numpy) -> score 0..1 and .reset(). Another engine (Porcupine,
microWakeWord...) is a file like this one in <AURORA_HOME>/engines/wake, chosen with the wake_engine setting.
"""

import logging
import pathlib
import re

ID = "openwakeword"
NAME = "openWakeWord"
# The model format this engine runs (docs/adp-v1.md §7.4.1): the hub hands over a word's .onnx in it, which lands
# in <AURORA_HOME>/wakewords (adplink), so a word added on Aurora's Settings > Voice works here without copying.
FORMAT = "openwakeword"
READY = ("hey_jarvis", "alexa", "hey_mycroft", "hey_rhasspy")     # the package downloads these itself
LICENSE = "MIT (the ready models: CC BY-NC-SA 4.0)"
FRAME = 1280                     # 80 ms
log = logging.getLogger("voice")


def _home():
    from common import aurora_home
    return aurora_home()


# the models that come with Aurora: the app's wakewords folder once installed, packages/wakewords in the repository
_here = pathlib.Path(__file__).resolve().parents[2]
BUILTIN = [_here / "wakewords", _here.parent / "packages" / "wakewords"]


def custom(name):
    """A trained wake word model: the user's <app home>/wakewords/<name>.onnx, else Aurora's own; or None."""
    if not re.fullmatch(r"[a-z0-9_]{1,40}", name or ""):
        return None
    for folder in [_home() / "wakewords", *BUILTIN]:
        if (folder / f"{name}.onnx").exists():
            return folder / f"{name}.onnx"
    return None


def _features():
    """openWakeWord's two feature models (every wake word model needs them), downloaded into the user's folder."""
    folder = _home() / "models" / "openwakeword"
    if not (folder / "embedding_model.onnx").exists() or not (folder / "melspectrogram.onnx").exists():
        log.info("downloading openWakeWord's feature models")
        from openwakeword.utils import download_models
        download_models([], target_directory=str(folder))
    return {"melspec_model_path": str(folder / "melspectrogram.onnx"),
            "embedding_model_path": str(folder / "embedding_model.onnx")}


def words():
    """The words this engine has without the hub: the package's ready models and Aurora's own."""
    own = {f.stem for d in BUILTIN if d.is_dir() for f in d.glob("*.onnx")}
    return sorted(set(READY) | own)


def known(name):
    import openwakeword
    return name in openwakeword.MODELS or custom(name) is not None


class Detector:
    def __init__(self, wanted):
        import openwakeword
        from openwakeword.model import Model
        trained = custom(wanted)
        if trained:
            # the feature models from the user's folder too: the package's own is not writable once installed
            self.model = Model(wakeword_models=[str(trained)], inference_framework="onnx", **_features())
        else:
            # Into the user's folder: the package's own resources folder is in Program Files once installed, which
            # the app may not write (it looped on "Access is denied", 2026-11-19).
            folder = _home() / "models" / "openwakeword"
            stem = pathlib.Path(openwakeword.MODELS[wanted]["model_path"]).stem
            path = folder / f"{stem}.onnx"
            if not path.exists() or not (folder / "embedding_model.onnx").exists():
                log.info("downloading the wake word model %s", wanted)
                from openwakeword.utils import download_models
                download_models([stem], target_directory=str(folder))
            self.model = Model(wakeword_models=[str(path)], inference_framework="onnx",
                               melspec_model_path=str(folder / "melspectrogram.onnx"),
                               embedding_model_path=str(folder / "embedding_model.onnx"))
        self.name = next(iter(self.model.models))

    def predict(self, frame):
        return self.model.predict(frame)[self.name]

    def reset(self):
        self.model.reset()
