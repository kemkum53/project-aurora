"""A voice device's wake word side, the smallest that works (tutorials/devices): it tells the hub which wake word
formats it runs, gets the chosen word's model from the hub and keeps it. Plug your own microphone and engine in
where it says so.

    python examples/voice_device.py aurora.local          # or the hub's IP; approve the code on Aurora's Devices page

Then change the wake word on Aurora's Settings > Voice: this prints the new word and fetches its model.
"""

import logging
import pathlib
import sys
import threading

sys.path.insert(0, __file__.rsplit("examples", 1)[0])
import adp  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
MODELS = pathlib.Path.home() / ".aurora-voice-demo" / "wakewords"
BUILT_IN = ["hey_jarvis"]           # words this device has without the hub (compiled in, shipped with it)

dev = adp.Device(
    kind="satellite", name="Voice demo", sw="voice-demo 0.1", store=adp.store.default("aurora-adp-voice-demo"),
    wants=["listen"],               # being one of Aurora's microphones (the user grants it on approval)
    audio={"in": {"wake": "local", "stt": "hub", "codecs": ["pcm16/16000"],
                  "wake_formats": ["openwakeword"],      # what your engine runs, best first (docs/adp-v1.md §7.4.1)
                  "wake_words": BUILT_IN},
           "out": {"plays": ["wav"]}})


def use(word, files):
    """Load the model into your wake word engine here (files: the paths, or [] for a built-in word)."""
    print(f"\n   Now listening for {word!r} with {[p.name for p in files] or 'the built-in model'}\n", flush=True)


def fetch(model):
    try:
        use(model["name"], dev.wake_model(MODELS))     # checked against its sha256; kept for the next start
    except adp.AdpError as e:
        print(f"   could not fetch the model: {e}", flush=True)


def on_aurora(prefs):
    """Aurora's choices; runs in the device's own loop, so the download goes to a thread."""
    word, model = prefs.get("wake_word"), prefs.get("wake_model")
    if not word:
        return
    if model:
        threading.Thread(target=fetch, args=(model,), daemon=True).start()
    elif word in BUILT_IN:
        use(word, [])
    else:
        print(f"   The hub has no model of {word!r} in a format this device runs: keeping the old word", flush=True)


def show(st):
    if st["state"] == "pairing" and st["code"]:
        print(f"\n   Pairing code: {st['code'][:3]} {st['code'][3:]}   (approve it on Aurora's Devices page)\n", flush=True)
    else:
        print(f"   [{st['state']}] {st.get('device_id') or ''} {st.get('error') or ''}", flush=True)


dev.on_aurora = on_aurora
dev.on_status = show
if not dev.identity:
    dev.pair(sys.argv[1] if len(sys.argv) > 1 else "aurora.local")
try:
    dev.run()
except KeyboardInterrupt:
    pass
