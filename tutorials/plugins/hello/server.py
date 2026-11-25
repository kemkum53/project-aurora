"""Hello: an example Aurora plugin (tutorials/plugins walks through it). Copy this folder to start your own.

The hub starts this file once and keeps it running; every tool call arrives as a request. Code at the top runs
once at start; the hub restarts the process when the settings change, so reading them here is fine.
"""
from aurora_plugin import Plugin

p = Plugin()

# The settings from plugin.json's "settings", as the user filled them in (defaults filled in).
GREETING = p.settings.get("greeting") or "Hello"
EXCITED = p.settings.get("style") == "excited"
REPEAT = int(p.settings.get("repeat") or 1)
FORMAL = bool(p.settings.get("formal"))
NICKNAMES = {f.get("name", "").strip().lower(): f.get("nickname", "") for f in p.settings.get("friends") or []}


@p.tool("Greet someone by name. Use when the user asks you to say hello to a person.",
        {"name": {"type": "string", "description": "who to greet"}}, required=["name"])
def greet(name):
    who = NICKNAMES.get(name.strip().lower()) or name
    if FORMAL:
        who = f"dear {who}"
    line = f"{GREETING} {who}{'!' if EXCITED else '.'}"
    # {"say": ...} is spoken as the result: the assistant does not need another round to word it
    return {"say": " ".join([line] * REPEAT)}


@p.tool("Count the words and characters in a text.",
        {"text": {"type": "string", "description": "the text to count"}}, required=["text"])
def count_words(text):
    # any dict or list goes back to the assistant as JSON; it words the answer itself
    return {"words": len(text.split()), "characters": len(text)}


# A few lines the assistant always knows from this plugin ("context": true in plugin.json). Keep it short:
# it goes into every request.
p.context = lambda: f"The hello plugin greets with '{GREETING}'" + (" (excited)" if EXCITED else "") + "."

p.run()
