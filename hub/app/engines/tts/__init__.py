"""Text-to-speech engines of the hub, one file each (engines/__init__.py, docs/VOICE-ENGINES.md).

Every file has
    ID, NAME            the id kept in the settings, the name shown
    KIND                "local" (runs on the hub) or "cloud" (the text goes to a company)
    NOTE, LICENSE       a line for the settings page, the engine's licence
    KEYS                the config keys it needs (secret ones are listed in config.SECRET_KEYS)
    ORDER               where it is listed (smaller first)
    voices(code, key)   -> [{"id", "name", "gender", "note"}] in a language ("tr", "en", ...)
    say(text, voice, code, key)   -> (pcm_s16le, rate, channels); voice "" = the engine's own choice
and may have
    quota(key)          -> {"used", "limit", "resets"} the provider's own count
    FALLBACK = True     tried last whatever is chosen (Piper), so a reply is never silent

key(name) returns a config value: the one typed on the settings page but not saved yet, else the saved one.
"""
