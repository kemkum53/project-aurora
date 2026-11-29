# Aurora's wake words

"Hey Aurora", trained for Aurora with openWakeWord's trainer. The hub's image and the PC app carry this folder, so
"Hey Aurora" is in Settings > Voice > Wake word out of the box. If you build your own device (a voice
satellite, a camera), take the model from here.

> **Still in development.** The model learned from synthetic voices only. In a quiet room it hears you well; in a
> real room with noise, music or echo it misses too often (43% recall on noisy clips below, and in the first real
> test it missed its user often enough that they went back to Hey Jarvis). **For everyday use we recommend one of
> the ready words: Hey Jarvis (the default), Alexa, Hey Mycroft or Hey Rhasspy.** The next step is training with
> real recordings of people saying it; until then, choose Hey Aurora to try it, not to rely on it.

<p align="center"><img src="../../docs/images/settings-voice.webp" alt="Settings › Voice: Hey Aurora marked in development" width="80%"></p>

| File | For |
|---|---|
| `hey_aurora.onnx` | openWakeWord in Python (Aurora PC, anything with onnxruntime) |
| `hey_aurora.tflite` | wyoming-openwakeword (`--custom-model-dir`), TensorFlow Lite |
| `hey_aurora.json` | label and the suggested threshold (0.5) |
| `hey_aurora_micro.tflite` | microWakeWord (ESP32 and other microcontrollers; ESPHome's `micro_wake_word`), int8 streaming |
| `hey_aurora_micro.json` | its manifest in ESPHome's format (cutoff 0.97, 10 ms features, window 5) |

The first two take openWakeWord's standard input: the 16 x 96 embedding features of its `melspectrogram` and
`embedding_model` (openwakeword.utils.download_models fetches those two). The micro model takes microWakeWord's
40-channel spectrogram (the TFLite micro frontend) and needs a ~30 KB tensor arena; Aurora's voice satellite
carries it compiled in as a C array.

## How it does

Measured with `tools/wakeword/evaluate.py` and on clean held-out clips through the openWakeWord package
(2026-11-23, threshold 0.5):

| | Hey Aurora | Hey Jarvis (openWakeWord's ready model), same test |
|---|---|---|
| False wakes per hour, ~11 h of ordinary speech, music and noise | 0.84 | 0.47 |
| Recall, clean held-out clips | 95% | – |
| Recall, the same clips with heavy noise and room echo | 43% | – |
| Wakes on near misses ("hey Laura", "aura", "hey bora"...), clean | ~0% | – |

The micro model (microWakeWord's own test: augmented held-out clips and its long ambient recording, int8 streaming):

| Cutoff | Missed | False wakes per hour |
|---|---|---|
| 0.99 | 27% | 0 |
| 0.97 (the manifest's) | ~22% | ~0.2 |
| 0.91 | 17% | 0.38 |

The clips are synthetic, so the real check is your own voice in your own room. If it misses you, lower the
threshold; if it wakes on its own, raise it (Settings > Assistant).

## How it was made

`tools/wakeword/`: `gen.py hey_aurora.json` (20,000 positive and 20,000 near-miss clips from Piper's Turkish dfki
and English lessac voices and the LibriTTS-R generator's ~800 English speakers), `prepare.py` (MIT room impulse
responses, ~11 h of AudioSet background), then openWakeWord's `train.py` with `hey_aurora.yml` (dnn, layer 64,
100,000 steps). The micro model: `mww_features.py` (the same clips as microWakeWord spectrograms), microWakeWord's
negative sets and `hey_aurora_mww.yml` (mixednet, the best of 17,000 steps). tutorials/wake-word has the steps.

## License

**CC BY-NC-SA 4.0** (non-commercial). The model learned from openWakeWord's negative feature set
(davidscripka/openwakeword_features, CC BY-NC-SA 4.0), as openWakeWord's own ready models did, and carries its
terms; the micro model learned from microWakeWord's negative sets, which mix several non-commercial sources. A model free of that needs another training with negative data under an open license.
