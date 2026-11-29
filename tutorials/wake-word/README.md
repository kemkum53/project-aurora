# Your own wake word

Aurora comes with its own "Hey Aurora" and openWakeWord's ready models (Hey Jarvis, Alexa, Hey Mycroft, Hey
Rhasspy). Any other phrase needs a model trained for exactly that phrase. This page covers training one and
adding it to Aurora without writing code.

You do not need recordings of your voice. The training clips are synthetic speech: many voices, speeds and
accents, mixed with room echo and background noise.

Everything runs in Docker. The tools are in [`tools/wakeword`](../../tools/wakeword), and Aurora's own
"Hey Aurora" was made with exactly these steps (2026-11-23,
[`packages/wakewords`](../../packages/wakewords)).

## What you need

- **For openWakeWord** (the PC and cameras): an NVIDIA GPU for stages 2 to 4, about 1 to 2 hours there. A CPU
  takes many hours. Stage 1 runs on a CPU.
- **For microWakeWord** (ESP32): stages 1 to 3 here, then about 1 hour of training on the GPU.
- **Docker** with GPU support (`docker run --gpus all`).
- **Disk:** about 30 GB for openWakeWord and about 80 GB more for microWakeWord, mostly negative data. Put the
  data on a disk with room. You can delete it when the model is done.

## One phrase, three formats

Each kind of device runs its own kind of model. Train the ones your devices need. Stage 1 (the clips) is shared.

| Device | Engine | Format | Files |
|---|---|---|---|
| Aurora PC | openWakeWord (Python) | `openwakeword` | `<name>.onnx` |
| Camera (wyoming-openwakeword) | openWakeWord, TensorFlow Lite | `openwakeword_tflite` | `<name>.tflite` |
| ESP32 voice satellite, ESPHome | microWakeWord | `micro` | `<name>_micro.tflite` + `<name>_micro.json` |

One openWakeWord training gives both `.onnx` and `.tflite`. microWakeWord is a separate training on the same
clips.

## Stage 1: synthetic clips

Describe the phrase in a JSON file. [`hey_aurora.json`](../../tools/wakeword/hey_aurora.json) is the worked
example:

```json
{
  "model_name": "hey_nova",
  "label": "Hey Nova",
  "voices": ["tr_TR-dfki-medium", "en_US-lessac-medium"],
  "english_share": 0.7,
  "n_samples": 20000,
  "n_samples_val": 2000,
  "positive": ["hey nova", "hey, nova"],
  "positive_english": ["hey noh vah", "hey nowva"],
  "negative": ["nova", "hey ova", "hey bova"],
  "negative_english": ["hey alexa", "hey nora", "hey jova", "hello"]
}
```

- **`voices`**: Piper voices of your language, named as on huggingface.co/rhasspy/piper-voices. Few languages
  have many speakers, so `english_share` of the clips come from an English generator with about 900 speakers.
  That generator is fed `positive_english`: English spellings that *sound* like your phrase.
- **`negative`** / **`negative_english`**: phrases that sound close but are not it. They keep the model from
  waking on "nova" alone or on "hey Nora". List the near misses of your language generously.
- **`n_samples`**: clips per class. Use 20,000 for a real model. Try `--scale 0.01` first for a quick run.

```sh
cd tools/wakeword
docker build -f gen.Dockerfile -t aurora-wakeword-gen .
docker run --rm -v "$PWD:/work" -v "$PWD/data:/data" aurora-wakeword-gen /work/hey_nova.json --scale 0.01   # try
docker run --rm -v "$PWD:/work" -v "$PWD/data:/data" aurora-wakeword-gen /work/hey_nova.json                # full
```

The clips land in `data/clips/<name>/{positive_train,positive_test,negative_train,negative_test}` as 16 kHz mono
WAV, the layout openWakeWord's trainer expects. A full run takes hours on a CPU, and it resumes where it
stopped.

## Stage 2: noise, echo and the negative data

The trainer mixes the clips with room echo and background sound. It also trains against a large set of
features of ordinary speech, so it learns what is *not* the phrase.

```sh
docker build -f train.Dockerfile -t aurora-wakeword-train .
docker run --rm -v "$PWD:/work" -v "$PWD/data:/data" aurora-wakeword-train python /tools/prepare.py
```

`prepare.py` fetches room impulse responses (MIT) and a few shards of AudioSet background sound (CC BY 4.0)
into `data/rirs` and `data/background`. Download two more files from
huggingface.co/datasets/davidscripka/openwakeword_features into `data/`:

- `openwakeword_features_ACAV100M_2000_hrs_16bit.npy` (about 17 GB);
- `validation_set_features.npy`.

Your own home's noise helps most: TV, kitchen, a fan, as 16 kHz WAV in `data/background`.

## Stage 3: training the openWakeWord model

Copy [`hey_aurora.yml`](../../tools/wakeword/hey_aurora.yml) to `hey_nova.yml` and change `model_name` and
`target_phrase`. Then:

```sh
docker run --rm --gpus all -v "$PWD:/work" -v "$PWD/data:/data" aurora-wakeword-train \
  python /opt/oww/openwakeword/train.py --training_config /work/hey_nova.yml --augment_clips
docker run --rm --gpus all -v "$PWD:/work" -v "$PWD/data:/data" aurora-wakeword-train \
  python /opt/oww/openwakeword/train.py --training_config /work/hey_nova.yml --train_model
docker run --rm --gpus all -v "$PWD:/work" -v "$PWD/data:/data" aurora-wakeword-train \
  python /work/evaluate.py hey_nova                    # recall and false wakes per hour
```

The result is `data/clips/hey_nova.onnx` and `data/clips/hey_nova.tflite`. "Hey Aurora" reached 95% recall on
clean clips and 0.84 false wakes per hour of ordinary speech and music.

- **It wakes on near misses:** add them to `negative` and train again.
- **It misses the phrase:** add spellings to `positive_english` or raise `n_samples`.

Known quirk: `augmentation_rounds` above 1 is silently cut off by this trainer version. Keep it at 1.

## Stage 4 (optional): the microWakeWord model, for ESP32

```sh
docker build -f mww.Dockerfile -t aurora-mww .
docker run --rm --gpus all -v "$PWD:/work" -v "$PWD/data:/data" aurora-mww python /tools/mww_features.py hey_nova
```

`mww_features.py` turns stage 1's clips into microWakeWord's spectrograms (`data/mww/features/hey_nova`).
microWakeWord also needs its negative sets: download them from huggingface.co/datasets/kahrendt/microwakeword
and unzip them into `data/mww/negative`. Then copy
[`hey_aurora_mww.yml`](../../tools/wakeword/hey_aurora_mww.yml) to `hey_nova_mww.yml`, change the paths from
`hey_aurora` to `hey_nova`, and train:

```sh
docker run --rm --gpus all -v "$PWD:/work" -v "$PWD/data:/data" aurora-mww python -m microwakeword.model_train_eval \
  --training_config=/work/hey_nova_mww.yml --train 1 --restore_checkpoint 1 \
  --test_tf_nonstreaming 0 --test_tflite_nonstreaming 0 --test_tflite_nonstreaming_quantized 0 \
  --test_tflite_streaming 0 --test_tflite_streaming_quantized 1 --use_weights best_weights \
  mixednet --pointwise_filters "64,64,64,64" --repeat_in_block "1,1,1,1" --mixconv_kernel_sizes "[5],[7,11],[9,15],[23]" \
  --residual_connection "0,0,0,0" --first_conv_filters 32 --first_conv_kernel_size 5 --stride 3
```

The model is `data/mww/trained/hey_nova/tflite_stream_state_internal_quant/stream_state_internal_quant.tflite`.
Rename it `hey_nova_micro.tflite`. Write its manifest `hey_nova_micro.json` like
[`hey_aurora_micro.json`](../../packages/wakewords/hey_aurora_micro.json), and set `probability_cutoff` from the
test's table: higher means fewer false wakes and more misses.

Gotchas:
- The training needs `tensorflow[and-cuda]` and `datasets<4`; the Dockerfile pins both.
- Full validation sets need more than 16 GB of RAM in WSL.
- Keep the data on the Linux disk (a Docker volume), not a Windows drive: it is about 20 times faster.
- The step counter starts again at 0 when it resumes.

## Stage 5: adding it to Aurora, without code

<p align="center"><img src="../../docs/images/settings-voice.webp" alt="Settings › Voice: the wake word for every device, and the list of wake words" width="80%"></p>

1. Open Aurora's **Settings > Voice > Wake words > Add a wake word**.
2. Give it a name (`hey_nova`) and how it is shown ("Hey Nova").
3. Choose the files you have, one slot per format: the PC's `.onnx`, the cameras' `.tflite`, and the ESP32's
   `_micro.tflite` with its `_micro.json`.

   None is required. When one is missing, the page names the devices that will not hear the word. Those devices
   keep their old word, and their row on the page says so.
4. Choose it as the wake word on the same page.

Each device then gets the word from the hub in the format it runs (ADP, `docs/adp-v1.md` §7.4.1):

- **Aurora PC** downloads its `.onnx` by itself and switches within a few seconds.
- **Your own device** does the same if it follows [the devices tutorial](../devices).
- **A camera with plain wyoming-openwakeword** takes the `.tflite` from a folder: mount `./wakewords:/custom`
  with `--custom-model-dir /custom`, then copy the file there.

The files are kept on the hub in `state/wakewords/` (next to `docker-compose.yml`). Copying them there by hand
works too.

## License

Check the licence of what you trained on before you share a model. openWakeWord's negative features
(davidscripka/openwakeword_features) and microWakeWord's negative sets are non-commercial (CC BY-NC-SA 4.0 and
similar). A model trained on them carries those terms, as "Hey Aurora" does. A model free of them needs negative
data under an open licence.
