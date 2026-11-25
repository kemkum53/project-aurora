"""Aurora PC's voice engines, one file each (docs/VOICE-ENGINES.md). A file of your own in
<AURORA_HOME>/engines/tts/<id>.py is offered the same way and survives updates.

The top of a file is read by the app (no heavy imports there):
    ID, NAME, LICENSE, LICENSE_URL
    ACCEPT        the licence is shown and must be accepted before installing
    DEFAULT       offered first
    VRAM_MB, DOWNLOAD    graphics memory it needs, the size of the download (shown)
    TORCH         PyTorch with CUDA is installed first
    PIP           its pip packages, installed into its own Python 3.11 (<AURORA_HOME>/tts/<id>)
    LANGUAGES     language codes it speaks
    CLONES        speaks in the voice of a short recording (the Turkish pack voices, the user's own)
    SPEAKERS      has voices of its own (the pack voices with "speaker")
    ENV           environment for its worker
The functions run in the engine's own Python (tts_worker.py):
    load(device)                          -> (model, sample rate, [speaker names])
    say(model, text, language, speaker, ref)   -> float samples (-1..1); ref: a WAV path to clone
"""
