# Tutorials

Step-by-step guides for making Aurora your own: train a model, build a device, add it without code. The
reference documents (the protocol, the architecture) are in [`docs/`](../docs). These pages are the paths
through them.

<p align="center"><img src="../docs/images/hud-listening.webp" alt="Aurora listening on the home screen" width="80%"></p>

| Tutorial | What you get | Needs |
|---|---|---|
| [Installing Aurora](install) | the hub on Linux or Windows, in Docker or as a service; Aurora PC; the Windows network settings | a computer that stays on |
| [Your own wake word](wake-word) | a phrase of your choice ("Hey Nova") for the PC, cameras and ESP32 satellites, added on Settings > Voice | Docker, an NVIDIA GPU, a few hours |
| [Your own voice](voice) | Aurora speaking in a voice you choose: a recording for the PC, or a trained Piper voice for the hub | a recording; for Piper an NVIDIA GPU and an evening |
| [Your own device](devices) | a satellite, camera, sensor or button that pairs with Aurora, with its tools and its microphone; how it gets the wake word's model | Python, or a microcontroller and the spec |
| [Saved tasks, made fast](tasks) | a job Aurora learns once, does again when you ask, and runs in seconds without the model | Aurora PC; no code |
| [Plugins](plugins) | new tools for the hub or the PC: one folder, `plugin.json` and a Python file | Python |
| [Aurora PC plugins](../pc/PLUGINS.md) | new tools on the PC | Python |

## Models that come with Aurora

| Model | Where | Licence |
|---|---|---|
| "Hey Aurora" wake word: openWakeWord `.onnx` / `.tflite`, microWakeWord | [`packages/wakewords`](../packages/wakewords) | CC BY-NC-SA 4.0 (from its negative training data) |
| Turkish reference voices (Ayla, Deniz, Elif, Baran, Mert, Cem) for XTTS-v2 and Chatterbox | [`pc/voices`](../pc/voices) | FLEURS, CC BY 4.0 |

The tools that made them are in [`tools/wakeword`](../tools/wakeword) and [`tools/voice`](../tools/voice).
