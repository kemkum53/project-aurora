"""Speech-to-text engines of the hub, one file each (engines/__init__.py, docs/VOICE-ENGINES.md).

The hub decides first whether a device's graphics card recognises the speech (hub.stt_order); these are the
hub's own recognizers, one of which is used (the live setting stt_engine, "auto" = the first one available).

Every file has
    ID, NAME, NOTE, LICENSE, ORDER
    available()                     -> bool, whatever it needs is installed / reachable
    describe(status)                -> a short label ("CPU · small")
    MODELS                          a few model names to offer ([] = the engine has none to choose)
    class Engine(device, model, cache)
        start()                     load in the background
        configure(device, model)    new wishes from the settings
        status()                    -> {"state": "off|loading|ready|error", "model", "device", "error", ...}
        transcribe(pcm, language, hotwords) -> text; pcm: 16 kHz mono s16le
"""
