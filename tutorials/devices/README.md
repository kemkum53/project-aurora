# Your own device for Aurora

A device is anything that talks to Aurora: a voice satellite, a camera, a sensor, a button, a display.

**What a device gives Aurora:**
- its tools, which Aurora can call ("turn the camera left");
- its events ("motion");
- its microphone and speaker.

**What Aurora gives a device:**
- a pairing that needs no password;
- one encrypted channel;
- Aurora's choices: the wake word, the language, whether it listens and speaks.

All of it is ADP, the Aurora Device Protocol ([`docs/adp-v1.md`](../../docs/adp-v1.md)). This page is the path
through it. The **wake word** part is the one people get wrong most often, so it has its own section below.

```mermaid
sequenceDiagram
  participant D as Your device
  participant H as Hub
  participant U as You (Settings › Devices)
  D->>H: pair_request (device key, kind, name, nonce)
  H-->>D: pair_answer (home CA, nonce)
  Note over D,U: both show the same six-digit code, e.g. 482 913
  U->>H: Approve
  D->>H: pair_poll (signed with the device key)
  H-->>D: pair_status: approved + certificate
  D->>H: mutual TLS channel: tools, events, audio
```

<p align="center"><img src="../../docs/images/settings-devices.webp" alt="Paired devices in the hub settings" width="80%"></p>

A finished example to copy from: [the voice satellite](../../devices/satellite), an ESP32-S3 with its own ADP
client in C++ (`firmware/satellite/src/adp.cpp`), the wake word on the device and models fetched from the hub.

## Two ways to build one

| | Python (`packages/adp`) | Your own implementation |
|---|---|---|
| For | a Raspberry Pi, a PC, anything with Python 3.10+ | microcontrollers (ESP32), other languages |
| You write | your tools and your audio | the protocol: TLS client certificate, WebSocket, JSON messages |
| Example | [`examples/demo_device.py`](../../packages/adp/examples/demo_device.py), [`examples/voice_device.py`](../../packages/adp/examples/voice_device.py) | the spec, §4 to §7 |

### Python, in five minutes

```sh
pip install -e packages/adp
python packages/adp/examples/demo_device.py <hub address>
```

It prints a six-digit code. Aurora's **Devices** page shows the same code. Compare the two and approve, and the
device is paired: it gets its own certificate and reconnects by itself from then on. Ask Aurora "roll a die on
the demo device". A tool is a function with a decorator:

```python
dev = adp.Device(kind="sensor", name="Balcony sensor", wants=["notify"])

@dev.tool("The balcony's temperature in °C")
def temperature():
    return read_sensor()
```

### Your own implementation

The parts, in order (spec sections in brackets):

1. **Transport** (§4): WSS on port 8097.
   - Pairing goes to `/adp/v1/pair`. The channel goes to `/adp/v1/channel`, with WebSocket subprotocol
     `adp.v1` and the device's client certificate.
   - Use TLS 1.3, or TLS 1.2 with ECDHE-ECDSA and AES-GCM or ChaCha20. That works with the ESP32's mbedTLS.
2. **Pairing** (§5): make a P-256 key once, then send `pair_request` and show the six-digit code on the device
   (its page, display or log).
   - Poll with a signed `pair_poll` until the user approves.
   - Then keep the certificate and the hub's CA in flash.
3. **Session** (§6.1): `hello`, then the hub answers `welcome`. Send your manifest (§7) when `need_manifest`
   is true.
4. **Tools and events** (§6.2, §6.3): answer each `call` with a `result`, and send `event`s you declared.
5. **Voice** (§7.4): declare `audio` in the manifest and ask for the `listen` scope. Then:
   - send `wake` when you hear the wake word;
   - on `granted {go: true}`, record and send `ask` with `via: voice` and the audio;
   - play the `answer` or `say`.

## Wake words: the part most devices get wrong

**What happens when the user changes the wake word.** The user picks the wake word once, on Aurora's
**Settings > Voice**, and it is the same for every device. The hub tells every device the new word's name
(`aurora_wake_word`). Changing the name is the easy part.

**Why a device may not react.** A wake word is a trained model, and each engine has its own format.

| Format | Engine | Typical device |
|---|---|---|
| `openwakeword` | openWakeWord, Python (`.onnx`) | Aurora PC, a Raspberry Pi |
| `openwakeword_tflite` | wyoming-openwakeword (`.tflite`) | a camera with the Wyoming stack |
| `micro` | microWakeWord (`_micro.tflite` + `_micro.json`) | ESP32, ESPHome |

A device that is told "listen for Hey Nova" but has no Hey Nova model in its format cannot listen for it. Before
2026-11-24 that was every device except the hub and the PC: the name arrived and the model did not.

**What Aurora does now** (spec §7.4.1):
- The hub keeps each word in every format it was given.
- A device says which formats it runs and which words it has built in.
- The hub hands over the right file, and warns the user about the devices that will miss out.

### What your device has to do

1. **Say what you run.** Put these in the manifest's `audio.in`:

   ```json
   "audio": {"in": {"wake": "local", "stt": "hub", "codecs": ["pcm16/16000"],
                    "wake_formats": ["micro"],
                    "wake_words": ["hey_jarvis", "alexa"]}}
   ```

   - `wake_formats` lists the formats your engine runs, best first.
   - `wake_words` lists the words you have built in (compiled into the firmware, shipped with the app). These
     work even when the hub has no file of them, like openWakeWord's ready models.
2. **Read `wake_model`.** It comes in `welcome`'s `aurora` and in every `config` that changes the word:

   ```json
   {"aurora_wake_word": "hey_nova",
    "aurora_wake_model": {"name": "hey_nova", "format": "micro",
                          "files": [{"name": "hey_nova_micro.tflite", "sha256": "…", "size": 61240},
                                    {"name": "hey_nova_micro.json", "sha256": "…", "size": 410}]}}
   ```

   `null` means the hub has no file in your formats. Use the word if it is one of your `wake_words`; otherwise
   keep the old word and log why.
3. **Fetch the files if your copy is missing or its hash differs.** Send this request:

   ```json
   {"t": "request", "id": "…", "op": "wake_model", "args": {"name": "hey_nova", "format": "micro"}}
   ```

   The hub replies with `{"t": "reply", "re": "…", "ok": true, "data": {"files": [{"name", "sha256", "data"}]}}`,
   where `data` is standard base64.
   - Check each file's SHA-256 and keep it in flash.
   - Load it into the engine, and keep using the old model until the new one has loaded.
   - The request needs the `listen` scope. All files of one format together are at most 2 MB.
4. **Use the manifest file's values.** microWakeWord's `_micro.json` holds `probability_cutoff`,
   `sliding_window_size` and `tensor_arena_size`. The arena must be at least that big.

In Python this is one line, `dev.wake_model(folder)`. The full flow is in
[`examples/voice_device.py`](../../packages/adp/examples/voice_device.py).

### Notes for ESP32 (microWakeWord)

- **Load the model from flash at runtime instead of compiling it in.** TFLite Micro takes the model as a byte
  buffer, so a file in a LittleFS/FAT partition works as well as a C array. Keep one compiled-in model as the
  fallback, and list it in `wake_words`.
- **Memory.**
  - The arena (`tensor_arena_size`, about 30 KB for Aurora's "Hey Aurora") and the model (about 60 KB) fit
    the internal RAM of an ESP32-S3.
  - The base64 reply is about 80 KB: put the receive buffer in PSRAM.
  - The `request` is a single text frame; size your WebSocket buffer for it.
- **The features must match the training:** 40-channel micro frontend spectrogram, 10 ms step (the manifest's
  `feature_step_size`), 16 kHz mono.
- **Large replies and JSON libraries.** ArduinoJson keeps a string's length in 16 bits on the ESP32, so a model's
  base64 (about 80 KB) does not fit in a `JsonDocument`. Parse the reply with a filter that keeps `name` and
  `sha256`, and read each file's `data` from the raw text yourself.
- **Aurora's own satellite** (firmware 0.5, not in this repository) works this way:
  - Four words are compiled in (Hey Jarvis, Alexa, Hey Mycroft, Hey Aurora) and listed in `wake_words`.
  - Any other word comes from the hub into the FAT partition. The model goes into internal RAM when there is
    room, otherwise into PSRAM.
  - The download runs in its own task. The audio loop swaps the model between two 10 ms steps, and the old
    model stays if the new one does not load.
  - After a restart it loads the saved word from flash without asking the hub again.

### Where the models come from

- **"Hey Aurora"** is in [`packages/wakewords`](../../packages/wakewords) in all three formats. The hub carries
  it, so every device can fetch it.
- **A word of your own:** [the wake word tutorial](../wake-word). Train it, then add the files on Settings >
  Voice, without code.

## Checklist

- [ ] Pairing shows a code on the device, and the code matches Aurora's Devices page.
- [ ] The manifest has your tools, events and `audio`, with `wake_formats` and `wake_words` if it listens.
- [ ] It reconnects by itself (backoff 1 to 60 s) and answers pings.
- [ ] A `config` changes its settings, and it answers with `settings`.
- [ ] A new wake word on Settings > Voice: the device fetches it, or Settings > Voice says it cannot hear it.
- [ ] Unpairing from either side clears it and returns it to pairing (§8).
