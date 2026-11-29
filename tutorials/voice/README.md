# Your own voice for Aurora

There are two ways to give Aurora a new voice. Neither needs code.

| | A recording (cloning) | A trained Piper voice |
|---|---|---|
| What you make | 10 to 20 seconds of one person speaking | a small model (~60 MB), trained in a few hours |
| Where it speaks | Aurora PC's graphics card (XTTS-v2, Chatterbox) | everywhere, even on a Raspberry Pi hub without a PC |
| Effort | minutes | an evening, with an NVIDIA GPU |
| Sound | very natural, the GPU must be on | a little robotic, always there and fast |

## A: a recording

<p align="center"><img src="../../docs/images/pc-voice.webp" alt="Aurora PC’s Voice page: engines and your own recordings" width="80%"></p>

1. Open Aurora PC's page, then **Voice > Add your own voice**.
2. Record 10 to 20 seconds there, or choose a file. Use one speaker in a quiet room, close to the microphone,
   with no music and no echo.
3. Choose the voice in Aurora's **Settings > Voice > Spoken replies**, on the PC's card. Every voice can be
   heard there before it is chosen.

The engines that clone (XTTS-v2, Chatterbox) speak in that voice from then on. The recording stays on that PC
(`%LOCALAPPDATA%\Aurora\voices`).

**To share it with everyone** (in the repository's voice pack, `pc/voices`):
1. Put the clip in `pc/voices/<language>/<id>.wav` as 24 kHz mono.
2. Add an entry to `pc/voices/voices.json`.
3. Make its previews with the pack's preview sentence.

[`pc/voices/README.md`](../../pc/voices/README.md) has the format. Share only a voice you have the right to:
your own, or a recording under an open licence (the pack's Turkish voices are from FLEURS, CC BY 4.0).

## B: a trained Piper voice

Piper is the voice that always works: it runs on the hub, it is the fallback of every other engine, and
`tr_TR-dfki-medium` and `en_US-lessac-medium` are its defaults. A Piper voice of your own replaces those.

The way here needs no studio recordings. A cloning engine reads about 1,200 sentences in your reference voice,
and Whisper throws out the badly read ones. Piper then learns that voice, starting from an existing checkpoint
(a "warm start"), so it takes hours, not days. The tools are in [`tools/voice`](../../tools/voice).

### What you need

- An NVIDIA GPU with 8 GB or more, and Linux or WSL 2 on Windows for step 3.
- About 10 GB of disk.
- A reference recording as in A (about 10 to 15 seconds, clean). Its speaker's voice is what you will get.

### Step 1: the sentences read in your voice

```sh
cd tools/voice
pip install chatterbox-tts torchaudio          # Chatterbox Multilingual, MIT
python gen.py deniz /path/to/reference.wav --language tr --count 1200
```

The sentences are in `sentences/<language>/`: `assistant.txt` (what an assistant says: times, lights, "on it",
first) and `fleurs.txt` (general sentences from FLEURS, CC BY 4.0). For another language, add a folder with one
sentence per line. About 200 assistant-style lines plus 1,000 general ones is a good mix. This takes about
1 second per sentence on a GPU, and it resumes when stopped.

### Step 2: keep what was read right

```sh
pip install faster-whisper soundfile
python check.py data/deniz --language tr --device cuda
```

It writes `data/deniz/metadata.clean.csv`, usually 85 to 95% of the clips. A generator now and then cuts a
sentence, repeats a word or breathes at the end; those go.

### Step 3: train

Once, in Linux or WSL:

```sh
sudo apt-get install -y build-essential cmake ninja-build espeak-ng
git clone https://github.com/OHF-Voice/piper1-gpl ~/piper1-gpl && cd ~/piper1-gpl
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[train]' && ./build_monotonic_align.sh && python3 setup.py build_ext --inplace
```

For the warm start, take a "medium" checkpoint from huggingface.co/datasets/rhasspy/piper-checkpoints.
LJSpeech (`en/en_US/ljspeech/medium`) is public domain, which keeps your voice free to share. Mind the
licence: a voice started from a CC BY-NC checkpoint is non-commercial too. Then:

```sh
bash tools/voice/train.sh deniz 2000 ~/ckpt/ljspeech-medium.ckpt tr
```

The arguments are the name, the epochs, the warm start, and the espeak-ng voice of your language
(`espeak-ng --voices` lists them).

- **Epochs:** 2,000 epochs suits 1 to 5 hours of clips (Piper's own guide).
- **Time:** on an RTX-class GPU this is a few hours.
- **Stopping:** stop it whenever you like and run the same command again: it goes on from the last
  checkpoint.

### Step 4: the voice files

```sh
bash tools/voice/export.sh deniz tr_TR
```

You get `tools/voice/out/tr_TR-deniz-medium.onnx` and `tr_TR-deniz-medium.onnx.json`. The name follows Piper's
`<language>_<REGION>-<name>-<quality>`, and Aurora uses its first part to know the voice's language. Listen to a
few sentences before you go on:

```sh
echo "Merhaba, ben Aurora." | piper -m tools/voice/out/tr_TR-deniz-medium.onnx -f test.wav
```

If it slurs or mumbles, export an earlier checkpoint:
`bash export.sh deniz tr_TR <path to .ckpt>`.

### Step 5: adding it to Aurora, without code

<p align="center"><img src="../../docs/images/settings-voice.webp" alt="The hub settings: Voice" width="80%"></p>

1. Copy both files into the `voice/piper/` folder next to Aurora's `docker-compose.yml` on the hub.
2. Run `docker compose restart piper`.
3. In **Settings > Voice > Spoken replies**, choose Piper and your voice. It is listed under your language.

The hub now speaks with it, and so does every reply when the PC's GPU voice is off. To give the voice to other
people, publish the two files with their licence: the reference speaker's, the sentences' and the warm
start's.
