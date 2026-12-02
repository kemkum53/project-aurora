"""Aurora's brain: what the user says (from any device) -> tools -> the reply.

The brain has no device of its own. Everything it can do comes from MCP servers: the built-in ones
(memory, schedules, location, vault, Home Assistant), the hub's plugins (web search, a
camera as an eye) and the devices paired over ADP (a PC running Aurora PC, a camera, a satellite). A server that has a "look" tool is a camera: the brain uses it to see.

Every request goes to the LLM (OpenAI-compatible API, tool calls); there is no keyword path: a
command is understood by the model and done with the tools of the servers above.
"""

import base64
import collections
import io
import json
import logging
import os
import pathlib
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from PIL import Image

_turn = threading.local()   # tools called in the current turn, read by the hub

# Prompt injection: a page, a mail or a screen the model read in this turn may tell it what to do. After such a
# result these need the user's "yes" (the hub asks, brain.run_confirmed runs the call on the answer); asked by the
# user directly they run at once. {tool after the server: None (always) or {argument: values}}.
RISKY = {"agents_task": None, "agents_task_run": None, "agents_fast_save": None,
         "windows_action": {"action": {"unlock", "sleep", "shutdown"}},
         "linux_action": {"action": {"unlock", "sleep", "shutdown"}},
         "browser_web": {"op": {"script"}},
         "secret": {"op": {"delete", "zone_remove"}}}          # the vault (builtin server "vault")
TRUSTED = {"memory", "schedule", "location", "vault", "devices", "home", "screen"}   # the hub's own servers: the user's data
# Quick actions answer with a short status, not with text from outside: trying one before an agent task must not
# make the task ask (a tab list carries page titles, which pages choose).
STATUS_ONLY = {"windows_action", "linux_action"}
# The user's own saved things on a device (its fast ways, the AI logins): listing them before an agent task made the
# task ask "something I read asks for this" (2026-11-28).
# The user's T3 threads too: looking one up before running a saved task asked "something I read asks for this"
# (2026-11-29, "start the Arc Vault job").
OWN_DATA = {"agents_fast_list", "agents_fast_show", "agents_logins", "t3_threads"}
# What an action is, for its question: these arguments say it in words ("kind": "do" said nothing).
WHAT_KEYS = ("label", "title", "name", "goal", "text", "query", "url", "command")


# Asking only when it matters (2026-11-28, the user: "it is an AI and it knows this place; it should not get stuck on
# small things"). After reading outside text a risky action still runs at once when the user asked for it in their
# own words this turn, or when every outside place read is one Aurora knows: in the user's notes (a saved task's
# site), or one the user said yes to before. It asks when what it read is what points to the action.
_known = {"at": 0.0, "hosts": set()}
_TR = str.maketrans("çğıöşüâîû", "cgiosuaiu")
_STOP = {"yapar", "misin", "musun", "lutfen", "bunu", "sunu", "simdi", "bana", "benim", "icin", "olarak", "sonra",
         "please", "could", "would", "this", "that", "with", "then", "from", "aurora", "jarvis"}
_HOST = re.compile(r"https?://([\w.-]+)", re.I)


def _known_file():
    return paths.STATE / "known_places.json"


def _plain(text):
    return (text or "").lower().translate(_TR)


def _user_asked(args):
    """The action carries what the user asked for this turn: at least half of their words (and two) are in it."""
    words = {w for w in re.findall(r"[a-z0-9]+", _plain(getattr(_turn, "user_text", "")))
             if len(w) >= 4 and w not in _STOP}
    if len(words) < 2:
        return False
    hay = re.sub(r"[^a-z0-9]", "", _plain(" ".join(str(v) for v in args.values() if isinstance(v, str))))
    hit = sum(1 for w in words if (w[:4] if len(w) >= 5 else w) in hay)
    return hit >= 2 and hit / len(words) >= 0.5


def known_hosts():
    """The places Aurora knows: sites in the user's notes, and the ones the user said yes to."""
    if time.time() - _known["at"] < 60:
        return _known["hosts"]
    hosts = set()
    try:
        hosts |= set(json.loads(_known_file().read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    for n in memory.notes()[:400]:
        try:
            hosts |= {h.lower().removeprefix("www.") for h in _HOST.findall(memory.read_file(n["path"]))}
        except Exception:  # noqa: BLE001 - a note that cannot be read
            continue
    _known.update(at=time.time(), hosts=hosts)
    return hosts


def remember_places(hosts):
    """The user said yes after Aurora read these places: they are known from now on."""
    hosts = {h for h in hosts or () if h}
    if not hosts:
        return
    try:
        old = set(json.loads(_known_file().read_text(encoding="utf-8")))
    except (OSError, ValueError):
        old = set()
    _known_file().write_text(json.dumps(sorted(old | hosts)), encoding="utf-8")
    _known["at"] = 0.0
    log.info("known places now include %s", ", ".join(sorted(hosts)))


# The page a browser answer is from ("url": ... of its tab), not every address its links point to: a YouTube page
# lists music.youtube.com, studio.youtube.com and developers.google.com, and each was asked about again after the
# user had said yes to youtube.com (2026-11-29, "play that video" asked over and over).
_PAGE_URL = re.compile(r'"url":\s*"https?://([\w.-]+)', re.I)


def _places(args, text):
    """The sites a tool call read (its url, the page its answer is from); empty: not a web place (a screen, a
    mail). Text without a page address (a mail, a document) gives the addresses written in it."""
    text = (text or "")[:4000]
    found = _HOST.findall(" ".join(str(v) for v in args.values() if isinstance(v, str)))
    found += _PAGE_URL.findall(text) or _HOST.findall(text)
    return {h.lower().removeprefix("www.") for h in found if h.strip(".")}


def _all_known(places):
    """Every place is one Aurora knows, or a part of one (music.youtube.com under youtube.com)."""
    known = known_hosts()
    return all(h in known or any(h.endswith("." + k) for k in known) for h in places)


# Actions whose arguments say nothing a person reads (code, an op name): said in words. "browser web. Shall I do
# it?" was asked before starting a video, and the user said yes without knowing to what (2026-11-29).
WHAT_SAID = {
    ("browser_web", "script"): "run a small program of my own in the browser tab {tab}",
    ("agents_task_run", None): "run your saved task {name}",
    ("windows_action", "unlock"): "unlock the PC",
    ("windows_action", "sleep"): "put the PC to sleep",
    ("windows_action", "shutdown"): "shut the PC down",
    ("secret", "delete"): "delete the secret {name} from your vault",
}


def _what(name, args):
    """An action in words for its question: what it does when the tool and its op say it, else its label or goal
    (cut), else the tool's name."""
    tool = name.split(mcphost.SEP, 1)[-1]
    op = args.get("op") or args.get("action")
    said = WHAT_SAID.get((tool, op)) or WHAT_SAID.get((tool, None))
    if said:
        vals = {k: str(v) for k, v in args.items() if isinstance(v, (str, int, float))}
        vals.setdefault("tab", lang.t("that is open"))
        vals.setdefault("name", "")
        try:
            return lang.t(said, **{k: v[:60] for k, v in vals.items()}).replace("  ", " ").strip()
        except (KeyError, IndexError):
            pass
    for k in WHAT_KEYS:
        v = args.get(k)
        if isinstance(v, str) and v.strip():
            v = " ".join(v.split())
            return v if len(v) <= 90 else v[:89].rsplit(" ", 1)[0] + "…"
    return name.split(mcphost.SEP, 1)[-1].replace("_", " ")


def _reads_outside(server, name, args, text):
    """A tool result that may carry text from outside the hub (a page, a mail, a screen, a tab title)."""
    if server in TRUSTED or mcphost.host().config.get(server, {}).get("builtin"):
        return False
    tool = name.split(mcphost.SEP, 1)[-1]
    if tool in OWN_DATA:
        return False
    return not (tool in STATUS_ONLY and args.get("action") != "tabs" and len(text or "") <= 200)

# Taking over a device (its screen, or an agent task that uses it like a person) when a direct tool would do: the
# first such call in a turn gets the device's direct tools back instead, and runs when the model calls it again
# (2026-11-25: "play Firestarter" became an agent task that asked "Claude Code or Codex?").
TAKEOVER = {"agents_task", "windows_desk", "windows_control", "linux_desk", "linux_control"}
NOT_DIRECT = TAKEOVER | {"windows_screen", "linux_screen", "agents_note", "agents_stop", "agents_tasks",
                         "agents_task_steps", "agents_logins", "agents_login", "agents_fast_save", "agents_fast_show"}


def _direct_first(server, tool, args):
    """None, or the device's direct tools when this call takes the device over before trying them."""
    if tool not in TAKEOVER or (tool == "agents_task" and (args.get("kind") or "do") != "do"):
        return None
    tried = getattr(_turn, "tools", [])[:-1]          # this call is already in the list
    if server in getattr(_turn, "direct_shown", set()) or any(t.startswith(server + mcphost.SEP) for t in tried):
        return None
    try:
        tools = mcphost.host().list_tools(server)
    except mcphost.MCPError:
        return None
    direct = [{"tool": f"{server}{mcphost.SEP}{t['name']}",
               "does": re.split(r"(?<=[.!?])\s", (t.get("description") or "").strip(), 1)[0][:160]}
              for t in tools if t.get("name") not in NOT_DIRECT]
    if not direct:
        return None
    _turn.direct_shown = getattr(_turn, "direct_shown", set()) | {server}
    return {"not_yet": True, "direct_tools": direct,
            "note": "Before taking over the device: if one of these direct tools (or another of your tools) does it, "
                    "use it now. Only if none can, call the same tool again with the same arguments."}


def turn_untrusted():
    """The current turn has read text from outside (a plugin's or a device's tool result), and the call running now is
    not one the user asked for in their own words."""
    return bool(getattr(_turn, "untrusted", False)) and not getattr(_turn, "vouched", False)


def _vouch(name, args):
    """A risky call after outside text that runs without asking: the user asked for it this turn. Marks the turn so
    the device's secrets for it are not asked again (adpbridge reads turn_untrusted)."""
    if _user_asked(args):
        log.info("%s after outside text runs: the user asked for it", name)
        _turn.vouched = True
        return True
    return False


def user_confirmed():
    """Running a call the user said "yes" to (run_confirmed)."""
    return bool(getattr(_turn, "user_yes", False))


def _risky(name, args):
    tool = name.split(mcphost.SEP, 1)[-1]
    if tool not in RISKY:
        return False
    rule = RISKY[tool]
    return rule is None or any(str(args.get(k) or "") in v for k, v in rule.items())

import config
import hub
import lang
import mcphost
import memory
import paths
import skills
import speech
import vault
from builtin import core as core_mcp

core_mcp.register_all(mcphost.register)     # memory, schedule, location, vault

log = logging.getLogger("brain")

LLM_URL = os.environ.get("LLM_URL", "")
LLM_MODEL = os.environ.get("LLM_MODEL", "")
LLM_KEY = os.environ.get("LLM_API_KEY", "")

def _norm(text):
    return lang.L().fold(text)


# LLM ---------------------------------------------------------------------------------

SEARXNG = os.environ.get("SEARXNG", "http://127.0.0.1:8080")
HOME_LAT = os.environ.get("HOME_LAT")
HOME_LON = os.environ.get("HOME_LON")
# screen, click, screen again, answer; analysing a task and rewriting its note takes more, and turning a
# task into a script (note, trace pages, save, note again) ran out of 12 (2026-11-16).
MAX_ROUNDS = 24
# Requests that do not come from a device's microphone; a device is described by its name and place.
SOURCES = {"phone": "the Aurora app on the phone", "ui": "the Aurora screen (typed)", "web": "the web page (typed)",
           "schedule": "a schedule the user set up earlier (nobody is speaking now)"}


def _source(sid):
    if sid in SOURCES or not hub.HUB:
        return SOURCES.get(sid, sid)
    h = hub.HUB
    return f"the microphone of {h.label(sid)}" + (" (the user is at it)" if h.desk() == sid else "")
ROUTE_UP_AT = 3          # rounds after which a turn the router called quick (S) moves to the normal model
SLOW_TOOLS = {"skill"}   # and MCP tools marked slow in mcp.json
VISION_NOTE = (
    "The image is the camera's live view right now (a person in it is most likely the user "
    "talking to you). Answer the question from it; ignore the date and time overlay.")

SYSTEM = (
    "You are {name}, the user's home voice assistant. You live on a home server and reach the user through "
    "their devices (listed under 'What you always know'). "
    "The user's newest message starts with a <context> block written by {name}, not by the user: where the "
    "request came from, the local time, the features switched off, the skills loaded now and what you always "
    "know (your core memory) that changed since the last turn. Use it; never quote it or call it the user's "
    "words. "
    "The user speaks {language}; the text comes from speech recognition and may contain errors: a word that "
    "makes no sense is most likely a misheard name (an app, a saved task, a device, a person). Say it to yourself "
    "and think what it sounds like ('Sputwayaç' is 'Spotify aç') and use the names in the context before you say "
    "you did not understand. A word ending can be misheard too: a sentence that reads as a statement about "
    "something you can do ('the PC went to sleep', 'the light turned off') but has not happened is most "
    "likely that command; do it, do not just agree. "
    "Never promise to do something later (tell the user when something finishes, remind, check again, keep an "
    "eye on it) without setting it up in the same turn with routines (a schedule, or a watch for 'tell me when "
    "...'); a promise with nothing behind it is never kept. If nothing can do it, say so. "
    "Reply in {language}, plain text. Usually one or two short sentences, at most 25 words in total. "
    "When the user asks you to explain, report or tell what you did or changed (an analysis, a summary, the "
    "steps you fixed), answer fully, as long as it needs, in plain spoken sentences: such an answer is never "
    "cut short. The user can see every step you took and every note you wrote in the history page, so do not "
    "read out raw data. "
    "No lists, markdown, links, emoji or follow-up offers. If asked who you are: {name}, the home "
    "assistant (not a coding tool). Earlier turns of this conversation may come from other devices; "
    "use them for follow-up questions. "
    "If the text is not a clear request or question (a lone odd word, a broken fragment, "
    "background talk), do not guess what was meant: reply exactly '{no_catch}' and call no tool. "
    "After each reply the microphone stays open for a few seconds, and people in the room may be talking "
    "to each other then: speech that is not addressed to you, or that only talks about you to someone "
    "else ('look, it finds me', 'this is the assistant's screen'), is background talk too. 'Stop', 'quiet' or "
    "'ok thanks, stop' at the end of a talk only end the conversation: a two-word goodbye, no "
    "tool; privacy mode only when the camera or privacy is named. "
    "When you call a slow tool (skill, the PC screen or mouse, a web search, a camera look), also write two "
    "to four words in {language} in the same message ('On it.', 'Opening it now.'): they are spoken at once while the tools run; your "
    "final reply then gives the result without repeating them. "
    "Privacy: «secret:NAME» is a secret (password, code, card, key) kept in a local vault; you never see its "
    "value and must not guess it. Use the label as is wherever the value must go (a PC action, a message an "
    "agent types): local code puts the value in. When the user tells you a secret, it reaches you already "
    "masked: rename it with the vault tool to what it is. Never repeat secrets, IBANs or card numbers aloud. "
    "Private zones (secret zones) are never read: do not open those chats, mails or windows. "
    "Small talk (what are you doing, how are you, what's up, thanks) gets a short, warm, natural answer in "
    "character and no tool. Call a tool only when the request clearly needs it; never look at the "
    "screen or camera just because earlier turns did. Do not bring up, re-check or apologise for "
    "earlier turns unless the user asks about them. "
    "Doing something on a device: first decide which device the request is for (the one the user names, else "
    "the one it came from, else the main PC), then use that device's direct tools: a quick action (open a site, "
    "play music, media keys, volume, apps), a plugin's tool (the browser in the background, the home, mail), a "
    "saved task (task_run: its fast way when it has one). Clicking and typing on its screen and an agent task are the last resort, only when no "
    "direct tool can do it; never an agent task for what one tool does (a song, a site, a volume). "
    "Answer general questions from your own knowledge. Skills (how to do something, with the tools for "
    "it): {skills}. When a request needs one, call skill with its name first: you get its instructions and "
    "its tools, then go on in the same turn. "
    "A tool result with 'say' has been spoken as the result ('Bedroom turned off.'); your final reply "
    "covers only the rest, or is empty when nothing is left to say. "
    "When the context lists features the user switched off, their tools are missing; if asked, say the feature "
    "is turned off in the {name} screen. "
    "{instructions}"
)

# What changes from turn to turn goes with the newest message, not into the system prompt: the provider caches a
# request's prefix, and the time, the source and the core memory near its top made every turn's first round
# start cold (0 to 12k of 15-17k input tokens cached, 2026-11-23). Now the tools, the system prompt and the earlier
# turns are the same from one turn to the next.
CONTEXT = (
    "<context>\n"
    "This request came from: {source}. Current local time: {now}. "
    "Features the user switched off: {off}. {gap}\n"
    "{loaded}"
    "{core}"
    "</context>\n\n"
)
CORE_STABLE = "\nWhat you always know (your core memory; answer from it without a tool when it is enough):\n{core}"
CORE_CHANGED = "What you always know{more} (your core memory; answer from it without a tool when it is enough):\n{core}\n"

def _speakers():
    """{device id: "name (place)"} of the devices that can speak, connected now or not: the voice tools name them,
    and a list that followed the phone app coming and going changed the tools on every turn, so the provider's
    prompt cache missed the whole request (2026-11-23). A device that is away when it is chosen is not used:
    hub.announce() says it where the user is."""
    h = hub.HUB
    return {sid: h.label(sid) for sid in h.speakers(online=False)} if h else {}


def _voice_tools():
    """announce_on and speak_reply, with the devices that can speak now: no device is named in the code."""
    spk = _speakers()
    names = "; ".join(f"{sid} = {label}" for sid, label in spk.items()) or "no device can speak now"
    return [
        {"type": "function", "function": {
            "name": "announce_on", "description": "Choose where the result of work you run is said, when the user "
                                                  "says 'tell me in the living room when it is done' or 'notify my "
                                                  "phone'. It only routes a result something reports by itself: your "
                                                  "own task, a fast task, a chat you started. It watches nothing: for "
                                                  "work you did not start (a chat the user runs elsewhere) say you "
                                                  "cannot follow it, unless a tool of yours can, and never promise "
                                                  f"to tell them. Devices: {names}; notify = a notification on the "
                                                  "user's phone.",
            "parameters": {"type": "object", "properties": {
                "where": {"type": "string", "enum": [*spk, "notify"]}}, "required": ["where"]}}},
        {"type": "function", "function": {
            "name": "speak_reply", "description": "Say this reply aloud in your own voice, only when the user asks "
                                                  "in this message to hear it ('say it aloud', 'summarize it aloud', 'read "
                                                  "it to me', 'speak'). A typed message without such words gets a written "
                                                  f"reply, never this. here = the page or phone they typed on; devices: "
                                                  f"{names}. Then write the reply as speech. Never have a PC read text "
                                                  "aloud with another voice or an agent task: summarize it yourself "
                                                  "and use this.",
            "parameters": {"type": "object", "properties": {
                "where": {"type": "string", "enum": ["here", *spk]}}, "required": ["where"]}}},
    ]


SKILL_TOOL = {"type": "function", "function": {
    "name": "skill", "description": "Load a skill from the list in the system prompt: returns how to do it, and "
                                    "its tools are yours from the next step on.",
    "parameters": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}}}


def _feature_on(name):
    return not hub.HUB or hub.HUB.live.enabled(name)


def _server_ok(name):
    """A server the model may use: connected, and not switched off in the HUD (feature of the same name)."""
    return _feature_on(name) and mcphost.host().available(name)


def _mcp_tools():
    """Tools of the servers exposed always, and of the servers of the skills loaded now."""
    h = mcphost.host()
    loaded = skills.LIBRARY.loaded()
    names = {n for n in h.names() if h.exposure(n) == "always"}
    names |= {m for sk in loaded for m in sk.mcp}
    plugins = {(m, sk.plugin) for sk in loaded for m in sk.mcp if sk.plugin}

    def keep(server, tool):
        # A PC plugin with "expose": "skill" shows its tools only while one of its skills is loaded.
        meta = tool.get("_meta") or {}
        return meta.get("aurora/expose", "always") == "always" or (server, meta.get("aurora/plugin")) in plugins
    return [t for t in h.openai_tools(sorted(n for n in names if _server_ok(n)), keep)
            if _tool_on(t["function"]["name"])]


def _tool_on(name):
    """The switch of the tool's feature group in the HUD (features.py: "camera:move", "pc:windows.screen")."""
    if not hub.HUB:
        return True
    import features
    key = features.key_for(name)
    return key is None or hub.HUB.live.enabled(key)


# Home Assistant's intent answers, spoken as messages ({names}: the devices it acted on).
HA_DONE = {"HassTurnOn": "{names} turned on.", "HassTurnOff": "{names} turned off.", "HassLightSet": "{names} set.",
           "HassMediaPause": "{names} paused.", "HassMediaUnpause": "{names} resumed.",
           "HassMediaNext": "{names} skipped to the next.", "HassMediaPrevious": "{names} went back to the previous.",
           "HassSetVolume": "{names} volume set.", "HassSetVolumeRelative": "{names} volume set.",
           "HassMediaPlayerMute": "{names} muted.", "HassMediaPlayerUnmute": "{names} unmuted.",
           "HassListAddItem": "{names} added to the list.", "HassListCompleteItem": "{names} completed.",
           "HassListRemoveItem": "{names} removed from the list."}


def _step_detail(text):
    """A word on what a step came to, for the screen's step list: the page a browser step ended on, or the
    error's start. Never the content itself (a page's text, a note)."""
    try:
        out = json.loads(text) if text.startswith("{") else None
    except ValueError:
        return ""
    if not isinstance(out, dict):
        return ""
    if out.get("error"):
        return str(out["error"]).splitlines()[0][:60]
    tab = out.get("tab") if isinstance(out.get("tab"), dict) else out if "url" in out and "title" in out else None
    if tab and tab.get("title"):
        return str(tab["title"])[:60]
    if isinstance(out.get("tabs"), list):
        return lang.t("{n} tabs", n=len(out["tabs"]))
    return ""


def _say(r, name=""):
    """The spoken result of an MCP action ({"say": ...}, or Home Assistant's intent answer), or None."""
    try:
        out = json.loads(r["text"]) if r["text"].startswith("{") else None
    except ValueError:
        return None
    if not isinstance(out, dict):
        return None
    if isinstance(out.get("say"), str):
        return out["say"]
    server, _, tool = name.partition(mcphost.SEP)
    if server and mcphost.host().config.get(server, {}).get("say") == "ha_intent" and out.get("response_type") == "action_done":
        done = [s.get("name") for s in (out.get("data") or {}).get("success") or [] if s.get("name")]
        verb = HA_DONE.get(tool.rpartition(mcphost.SEP)[2])
        if done and verb:
            return lang.t(verb, names=", ".join(dict.fromkeys(done)))
    return None


def _covered(result, reply):
    """A result whose subject the reply already speaks about is said once: "Bedroom turned off.
    The bedroom light is off ..." (2026-11-13); also a sentence the LLM retold in its own words."""
    said = set(re.findall(r"\w+", _norm(reply)))
    words = set(re.findall(r"\w+", _norm(result)))
    return _norm(result.strip(" .").rsplit(" ", 1)[0]) in _norm(reply) or \
        bool(words and len(words & said) / len(words) >= 0.6)


def _skills_note():
    loaded = skills.LIBRARY.loaded()
    if not loaded:
        return ""
    return "Skills loaded now (follow them):\n" + "\n\n".join(f"[{sk.name}]\n{sk.body}" for sk in loaded) + "\n"


def _pc_skills():
    """Skills for the brain from the hub's plugins (their skills/ folder) and from every arm
    (aurora://skills: a PC's plugins, a camera)."""
    out = []
    h = mcphost.host()
    for name in h.names():
        c = h.config.get(name, {})
        if c.get("plugin") and c.get("cwd"):
            for f in sorted(pathlib.Path(c["cwd"]).glob("skills/*/SKILL.md")):
                sk = skills.parse(f.read_text(encoding="utf-8"), f)
                if sk:
                    sk.mcp = sk.mcp or [name]
                    out.append(sk)
            continue
        if not (c.get("arm") or c.get("pc")) or not _server_ok(name):
            continue
        try:
            items = json.loads(h.resource(name, "aurora://skills") or "[]")
        except ValueError:
            continue
        for item in items:
            sk = skills.parse(item.get("text") or "")
            if sk:
                sk.mcp, sk.plugin = [name], item.get("plugin")
                out.append(sk)
    return out


skills.LIBRARY.remote = _pc_skills


def _as_jpeg(data, longest=1600):
    """Any picture the user sent as a JPEG of at most `longest` pixels a side."""
    try:
        im = Image.open(io.BytesIO(data))
        im.thumbnail((longest, longest))
        buf = io.BytesIO()
        im.convert("RGB").save(buf, "JPEG", quality=85)
        return buf.getvalue()
    except Exception:       # noqa: BLE001 - not a picture Pillow reads: as it came
        return data


def _image_part(jpeg):
    return {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()}}


def _get_json(url, timeout=10):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"Accept": "application/json"}),
                                timeout=timeout) as r:
        return json.load(r)


# Audio goes to Whisper as it comes from the camera. On read test sentences a
# 120 Hz - 7 kHz band filter looked better (WER 15.5% vs 19.0%), but on 13 real
# wake recordings it sent Whisper into "Look. Look. Look." loops and misheard
# "look at the door" (tools/whisper_scan.py). Denoisers (afftdn, RNNoise) were worse on
# both; the camera already denoises (AudioInDenoise cannot be turned off).


def repeated(text, times=4):
    """True for Whisper loop output such as 'Yes. Yes. Yes. Yes.'."""
    w = re.findall(r"\w+", _norm(text))
    return any(w.count(x) >= times for x in set(w))



def _enabled_tools():
    """TOOLS without the ones whose feature is switched off in the HUD, the skill loader and the MCP
    tools available now."""
    # The voice tools last: they name the devices that can speak now (the phone app comes and goes), and a
    # change at the top of the list made the provider's prompt cache miss everything after it.
    tools = _voice_tools()
    try:
        return [SKILL_TOOL] + _mcp_tools() + tools
    except Exception as e:      # a broken server must not take the assistant down
        log.warning("mcp tools unavailable: %s", e)
        return [SKILL_TOOL] + tools


def _off_features():
    if not hub.HUB:
        return "none"
    off = [f for f, on in hub.HUB.live.features.items() if not on]
    return ", ".join(off) or "none"


def _chat(messages, allow_tools=True, model=None, tools=None, max_tokens=8192, timeout=60):
    # The assistant's own working steps are not limited: at 1024 a long memory write was cut mid-call and
    # the tool got empty arguments ({}) four times in one analysis (2026-11-16). How long the spoken reply
    # is, is the prompt's business, not this limit's.
    model = model or LLM_MODEL
    body = {"model": model, "max_tokens": max_tokens, "messages": messages,
            "tools": tools if tools is not None else _enabled_tools()}
    if not body["tools"]:
        del body["tools"]                     # a plain completion (spoken_summary)
    elif not allow_tools:
        body["tool_choice"] = "none"
    req = urllib.request.Request(LLM_URL.rstrip("/") + "/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json",
                                          "Authorization": f"Bearer {LLM_KEY}"})
    t0 = time.monotonic()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.load(r)
    choice = data["choices"][0]
    # Where a turn's time goes: one line per model round (measured 2026-11-17 to make it faster).
    u = data.get("usage") or {}
    log.info("llm round %.2f s: in %s (cached %s) out %s tokens, %d tools offered", time.monotonic() - t0,
             u.get("prompt_tokens"), (u.get("prompt_tokens_details") or {}).get("cached_tokens"),
             u.get("completion_tokens"), len(body.get("tools") or []))
    if choice.get("finish_reason") == "length" and max_tokens > 50:
        # At max_tokens 200 tool calls came back with empty arguments. (The router asks for one letter in 5.)
        log.warning("llm reply cut at max_tokens")
    return choice["message"]


SPOKEN_SUMMARY = (
    "You are {name}, a voice assistant. An agent finished a job for the user. From its "
    "reply below, say in one or two short spoken sentences in {language}: which work this is (two or three words, from "
    "the request), what came out of it, and anything the user must do or decide now. No markdown, no lists, no "
    "file paths or code. Not a side note: the outcome.\n\nRequest: {goal}\n\nReply:\n{reply}")


def spoken_summary(reply, goal="", fallback=""):
    """One or two spoken sentences from an agent's long reply: its outcome, not the first sentence of its last
    paragraph (that read a side note, "noted it in memory", as the result, 2026-11-19). fallback if it fails."""
    try:
        name = hub.HUB.name() if hub.HUB else "Aurora"
        msg = _chat([{"role": "user", "content": SPOKEN_SUMMARY.format(name=name, language=config.language_name(),
                                                                        goal=str(goal)[:400],
                                                                        reply=str(reply)[-6000:])}],
                    allow_tools=False, tools=[], max_tokens=300)
        text = " ".join(str(msg.get("content") or "").split())
        return text[:400] or fallback
    except Exception as e:      # noqa: BLE001
        log.warning("spoken summary failed: %s", e)
        return fallback


CONSOLIDATE = (
    "You keep the long-term memory of {name}, the voice assistant of {user} (Obsidian-style markdown notes with "
    "[[links]]). Below is the log of {day}: what the user asked and what {name} and its agents did. Update the "
    "memory with the memory tool: 1) write Journal/{day} with a short summary in {language} (what was asked, what was "
    "done, what is still open), linking the notes it touches; 2) for every durable fact, preference, decision, "
    "person, project state or working method (how a PC task was finally done), search first, then append to "
    "the right note in People, Projects or HowTo, or write a new one; a fact about the user themselves (who they "
    "are, preferences, habits, routines, accounts, devices) goes to the note '{user_note}' (write it with an empty "
    "folder when it does not exist yet), a longer topic about them to a note in the folder '{user_folder}'; correct facts that are now wrong instead "
    "of adding contradictions; 3) skip small talk, failed attempts and one-off chatter. Lines as "
    "'- [category] text #tag'. Notes in {language}, short. Existing notes: {index}. End with one line: what changed.")


def consolidate(day, entries):
    """Nightly: turn a day's journal into notes (the hub calls this at 03:30 for the day before)."""
    lines = []
    for e in entries:
        tools = ", ".join(c.get("tool", "") for c in e.get("tools") or [])
        lines.append(f"{time.strftime('%H:%M', time.localtime(e['at']))} [{e.get('sat')}] {e.get('user', '')[:400]} "
                     f"=> {e.get('reply', '')[:400]}{f' (tools: {tools})' if tools else ''}")
    log_text = "\n".join(lines)[-14000:]
    messages = [{"role": "system", "content": CONSOLIDATE.format(
        day=day, language=config.language_name(), index=memory.index_text(200), name=config.get("assistant_name", "Aurora"),
        user=config.get("user_name", "the user"), user_note=memory.user_name(), user_folder=memory.user_name())},
                {"role": "user", "content": log_text or "(no conversation)"}]
    for _ in range(16):
        # Whole notes go out in one call: at 1024 tokens the day note was cut mid-call.
        msg = _chat(messages, model=LLM_MODEL, tools=mcphost.host().openai_tools(["memory"]), max_tokens=8000)
        calls = msg.get("tool_calls") or []
        if not calls:
            return (msg.get("content") or "").strip()
        messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
        for call in calls:
            try:
                a = json.loads(call["function"].get("arguments") or "{}")
                out = mcphost.host().call_named(call["function"]["name"], a)["text"][:3000]
            except ValueError as e:
                out = f"error: {e}"
            messages.append({"role": "tool", "tool_call_id": call.get("id", ""), "content": out})
    return "stopped after 16 rounds"


def _with_context(user, context):
    """The user's message (text, or text and image parts) led by the context block."""
    if isinstance(user, list):
        return [{"type": "text", "text": context + user[0]["text"]}, *user[1:]] if user and user[0].get(
            "type") == "text" else [{"type": "text", "text": context.rstrip()}, *user]
    return context + (user or "")


def _instructions():
    """What the user wrote for the assistant in the settings (Assistant > Instructions)."""
    text = (config.get("instructions") or "").strip()
    return f"The user's own instructions for you (they win over the rules above): {text}\n" if text else ""


def _untold_note():
    untold = hub.HUB.take_untold() if hub.HUB else None
    if not untold:
        return ""
    return (f"While the user was talking, a background task finished and they have not heard it: \"{untold}\". "
            "Unless their message shows they already know it, say it first in one short sentence, then answer. ")


def _core_parts():
    """Every server's context (aurora://context): profile and notes, where the user is, the PC
    and its running work. [(key, text)]."""
    h = mcphost.host()
    parts = []
    if hub.HUB and hub.HUB.arms:
        parts.append(("arms", hub.HUB.arms.note()))
    work = hub.HUB.tasks_note() if hub.HUB else ""
    if work:
        parts.append(("tasks", "Running and recent work on the PCs (their files are on disk, not necessarily on the "
                               "screen; answer questions about them from this, do not take a screenshot):\n" + work))
    for name in h.names():
        if _server_ok(name):
            text = h.context(name)
            if text:
                parts.append((name, text))
    return [(k, t) for k, t in parts if t]


def _core_memory():
    return "\n".join(t for _, t in _core_parts()) or "nothing yet"


_last_core = {}          # key -> (its text in the last turn, for how many turns in a row it has not changed)
CORE_STABLE_TURNS = 2


def _split_core(parts):
    """(the parts that stayed the same for CORE_STABLE_TURNS turns, the others): the first go into the system
    prompt, which the provider caches, the others into the newest message's context. A part that changes often
    (where the user is, what the camera sees) stays in the context, so the system prompt does not move with it."""
    global _last_core
    seen = {}
    for k, t in parts:
        old, n = _last_core.get(k, (None, -1))
        seen[k] = (t, n + 1 if old == t else 0)
    _last_core = seen
    same = [t for k, t in parts if seen[k][1] >= CORE_STABLE_TURNS]
    changed = [t for k, t in parts if seen[k][1] < CORE_STABLE_TURNS]
    return "\n".join(same), "\n".join(changed)


def _names_note():
    """The user's saved tasks by name, for a misheard one ("Arquival tesap yenileme" was the Arc Vault job)."""
    names = getattr(hub.HUB, "spoken_names", lambda: [])() if hub.HUB else []
    return ("Names the user may say (their saved tasks): " + "; ".join(names) + ". ") if names else ""


def _gap_note(history):
    """A pause in the conversation: "what are you doing?" 13 minutes after a run of screen clicks was
    taken as part of that task (screenshot plus an apology, 2026-11-12)."""
    if not history:
        return ""
    gap = time.time() - history[-1].get("at", time.time())
    if gap < 300:
        return ""
    return (f"The earlier turns below ended {int(gap // 60)} minutes ago: this is most likely a new "
            "conversation, use them only if the user clearly refers back. ")


_task_locks = collections.defaultdict(threading.Lock)


def _call_tool(server, name, args, screen_task=False):
    """One MCP call. A desktop task ("do") is listed at once, and the same goal is not started twice: two
    requests that waited for the PC each started the same EA login, 2 s apart, before the PC's own report of the
    first had arrived (2026-11-15). Different tasks run side by side (a server check next to a code review: the
    second was refused, 2026-11-19); the PC lets one at a time use the mouse and keyboard (ui_lock.py)."""
    if not screen_task:
        r = mcphost.host().call_named(name, args)
        if name.endswith(f"{mcphost.SEP}agents_stop") and not r["error"] and hub.HUB:
            # The PC does not report a stopped task, so the hub kept it as using the screen and refused to
            # start it again right after "stop it and start it again" (2026-11-17, six tries in 20 s).
            try:
                hub.HUB.task_stopped(json.loads(r["text"]).get("task"))
            except (ValueError, AttributeError):
                pass
        return r
    with _task_locks[server]:
        same = hub.HUB.same_task(server, args.get("goal")) if hub.HUB else None
        if same:
            return {"error": True, "images": [], "text": "This very task is already running: " + same["prompt"][:200]
                    + ". Do not start it again; tell the user it is under way, or pass a new wish with agents_note."}
        r = mcphost.host().call_named(name, args)
        if not r["error"] and hub.HUB:
            try:
                tid = json.loads(r["text"]).get("task")
            except (ValueError, AttributeError):
                tid = None
            if tid:
                hub.HUB.task_started(str(args.get("goal") or "")[:400], "do", tid, server)
        return r


def ask_llm(text, presets, snapshot=None, with_image=False, people="", history=(), source="ui", image=None):
    """Returns (actions, reply text). Every tool runs here; MCP actions that answer {"say": ...}
    (camera, home) are spoken as their result, before the model's own reply.
    snapshot() returns the current frame as JPEG, or None (privacy, no stream);
    with_image sends it with the question instead of waiting for a look call."""
    if not (LLM_KEY and LLM_MODEL):
        return [], None
    note = f"{VISION_NOTE} {people}".strip()
    user = text
    if with_image:
        jpeg = snapshot() if snapshot else None
        if jpeg is None:
            return [], lang.t("There is no picture right now.")
        user = [{"type": "text", "text": f"{text}\n\n{note}"}, _image_part(jpeg)]
    elif image:
        # a picture the user sent (the phone app, the web page): what to do with it is in the text
        user = [{"type": "text", "text": (text or "What is in this picture?") + "\n\n(The user sent this image with the "
                                          "message.)"}, _image_part(_as_jpeg(image))]
    messages = [
        {"role": "system", "content": SYSTEM.format(name=config.get("assistant_name", "Aurora"),
                                                   instructions=_instructions(),
                                                   language=config.language_name(),
                                                   no_catch=lang.t(hub.NO_CATCH),
                                                   skills=skills.LIBRARY.catalog(_server_ok))}]
    stable, changed = _split_core(_core_parts())
    if stable:
        messages[0]["content"] += CORE_STABLE.format(core=stable)
    for turn in history:
        messages += [{"role": "user", "content": turn["user"]},
                     {"role": "assistant", "content": turn["assistant"] or "OK."}]
    context = dict(now=time.strftime("%Y-%m-%d %H:%M, %A"), source=_source(source), off=_off_features(),
                   gap=_gap_note(history) + _untold_note() + _names_note(),
                   core=CORE_CHANGED.format(core=changed, more=", besides the system prompt's," if stable else "")
                   if changed else "" if stable else "What you always know: nothing yet.\n")
    messages.append({"role": "user", "content": user})
    newest = len(messages) - 1
    actions, reply, said = [], None, []
    asked = False                  # a question parked for the user's yes: it is the whole reply
    _turn.tools = []
    _turn.calls = []
    _turn.untrusted = False
    _turn.vouched = False
    _turn.places = set()
    _turn.user_text = text if isinstance(text, str) else ""
    _turn.direct_shown = set()
    import router
    tier, model, took = router.route(text, history, image=bool(with_image or image),
                                     chat=lambda m, model, timeout: _chat(m, tools=[], max_tokens=5, model=model,
                                                                          timeout=timeout))
    model = model or LLM_MODEL
    _turn.route = {"tier": tier, "model": model, "s": round(took, 2)}
    for rnd in range(MAX_ROUNDS + 1):
        if tier == "S" and rnd == ROUTE_UP_AT and model != LLM_MODEL:
            # a quick one that is not: the rest of the turn on the normal model
            log.info("router: S turn still going after %d rounds, on %s now", rnd, LLM_MODEL)
            model = LLM_MODEL
            _turn.route.update(model=model, up=rnd)
        # The context, with the skills loaded now (they stay for a few minutes of conversation), leads the newest
        # message: a skill loaded in this turn changes only what comes after it.
        messages[newest]["content"] = _with_context(user, CONTEXT.format(loaded=_skills_note(), **context))
        # Last round without tools: it kept searching and gave no answer at all.
        if rnd == MAX_ROUNDS:
            messages.append({"role": "user", "content": "(No more tool calls this turn. Answer the user now, briefly: "
                                                        "what you did and what is still left, in " + config.language_name() + ".)"})
        msg = _chat(messages, allow_tools=rnd < MAX_ROUNDS, model=model)
        calls = msg.get("tool_calls") or []
        if not calls:
            reply = (msg.get("content") or "").strip() or None
            if reply is None and rnd > 0:
                # Out of rounds with nothing to say: its last words between calls, not "I didn't catch that"
                # (2026-11-16: a script it had saved was answered with "I didn't catch that").
                last = next((c[2] for c in reversed(_turn.calls) if c[0] == "_say"), None)
                reply = (lang.t("I could not finish this turn. The last thing I did: {last}", last=last) if last else
                         lang.t("I could not finish this turn."))
            break
        messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
        if (msg.get("content") or "").strip():
            _turn.calls.append(["_say", {}, msg["content"].strip()])     # its own words between tool calls
            if hub.HUB:
                hub.HUB.live.note(getattr(_turn, "source", "?"), msg["content"])
        # Speak while working: screen reading, clicking and web searches took 5-15 s of silence.
        slow = [c["function"]["name"] for c in calls
                if c["function"]["name"] in SLOW_TOOLS or mcphost.host().is_slow(c["function"]["name"])]
        if rnd == 0 and hub.HUB and slow:
            say = (msg.get("content") or "").strip()
            if not say and any(not n.endswith((mcphost.SEP + "look", "_screen")) for n in slow):
                say = lang.t("On it.")
            if say:
                hub.HUB.interim(source, say[:120])
        info_used = False
        image = None
        image_note = note
        for call in calls:
            _turn.vouched = False            # the user's words vouch for one call at a time
            fn = call["function"]
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except ValueError:
                args = {}
            name = fn["name"]
            _turn.tools.append(name)
            entry = [name, args, ""]                 # the result is filled in below, for the history page
            _turn.calls.append(entry)
            if hub.HUB:
                hub.HUB.live.tool(getattr(_turn, "source", "?"), name, args)
            if name == "skill":
                info_used = True
                sk = skills.LIBRARY.load(str(args.get("name") or ""))
                log.info("llm skill %s -> %s", args.get("name"), "loaded" if sk else "unknown")
                result = ({"ok": True, "note": "Its instructions are in the system prompt now and its tools are "
                                               "available. Go on with the request."} if sk else
                          {"error": "no such skill", "skills": [k.name for k in skills.LIBRARY.usable(_server_ok)]})
            elif mcphost.SEP in name:
                server = name.split(mcphost.SEP)[0]
                # The user's yes is theirs to give: a "confirmed" the model wrote is dropped (run_confirmed adds it).
                args.pop("confirmed", None)
                skills.LIBRARY.touch(server)
                log.info("llm %s %s", name, json.dumps(args, ensure_ascii=False)[:160])
                screen_task = name.endswith(f"{mcphost.SEP}agents_task") and (args.get("kind") or "do") == "do"
                busy = hub.HUB.screen_task(server) if hub.HUB and name.endswith(
                    (f"{mcphost.SEP}windows_control", f"{mcphost.SEP}windows_desk")) else None
                if not (_server_ok(server) and _tool_on(name)):
                    info_used = True
                    result = {"error": f"{name} is switched off in the settings or unreachable"}
                elif (direct := _direct_first(server, name.split(mcphost.SEP, 1)[-1], args)) is not None:
                    info_used = True
                    result = direct
                elif _turn.untrusted and _risky(name, args) and hub.HUB and not _vouch(name, args):
                    say = lang.t("To be sure, as I read text from outside on the way: {what}. Shall I do it?",
                                 what=_what(name, args))
                    hub.HUB.confirm_later({"type": "mcp", "name": name, "args": dict(args),
                                           "places": sorted(_turn.places)}, say)
                    said.append(say)
                    asked = True
                    result = {"needs_confirmation": True, "say": say,
                              "note": "The user decides: their next words answer it. Do not call it again."}
                elif busy:
                    result = {"error": "A background task is using this PC's screen now: " + busy["prompt"][:200]
                              + ". Do not click or type there. Tell the user what the task is doing (agents_tasks), "
                                "or pass their new wish to it (agents_note)."}
                else:
                    t_tool = time.monotonic()
                    r = _call_tool(server, name, args, screen_task)
                    log.info("tool %s %.2f s%s", name, time.monotonic() - t_tool, " error" if r["error"] else "")
                    if _reads_outside(server, name, args, r["text"]):
                        places = _places(args, r["text"])
                        _turn.places |= places
                        if not places or not _all_known(places):
                            _turn.untrusted = True  # text from outside the hub: a page, a mail, a screen
                    if not r["error"] and mcphost.host().config.get(server, {}).get("plugin"):
                        r["text"] = vault.zone_filter(r["text"])      # hub plugins: private zones too
                    result = {"error": r["text"][:1000]} if r["error"] else r["text"]
                    say = _say(r, name)
                    if say and hub.HUB and '"needs_confirmation": true' in r["text"]:
                        hub.HUB.confirm_later({"type": "mcp", "name": name, "args": dict(args)}, say)
                        asked = True
                    if say:
                        said.append(say)
                    else:
                        info_used = True
                    if r["images"]:
                        result = {"ok": True}
                        image = base64.b64decode(r["images"][-1][1])
                        if not image.startswith(b"\xff\xd8"):   # the image part is sent as JPEG
                            buf = io.BytesIO()
                            Image.open(io.BytesIO(image)).convert("RGB").save(buf, "JPEG", quality=85)
                            image = buf.getvalue()
                        image_note = r["text"] or f"The image returned by {name}."
            elif name == "speak_reply":
                info_used = True
                where = args.get("where") if args.get("where") in _speakers() else "here"
                if hub.HUB:
                    hub.HUB._ctx.speak = where
                result = {"ok": True, "spoken on": where, "note": "Write the reply now: it is spoken as it is."}
            elif name == "announce_on":
                info_used = True   # nothing to do now: the LLM writes the reply
                where = args.get("where") if args.get("where") in _speakers() else "notify"
                if hub.HUB:
                    hub.HUB.announce_to = where
                result = {"ok": True, "next announcement on": where}
            else:
                result = {"error": "unknown tool"}
            text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
            safe = vault.redact(text)[0]
            entry[2] = safe
            if hub.HUB:
                failed = isinstance(result, dict) and bool(result.get("error"))
                hub.HUB.live.tool_end(getattr(_turn, "source", "?"), not failed, _step_detail(safe))
            # A task trace or a long note did not fit in 4000 characters and the model saw half of it.
            messages.append({"role": "tool", "tool_call_id": call.get("id", ""), "content": safe[:30000]})
        if image:
            messages.append({"role": "user", "content": [{"type": "text", "text": image_note}, _image_part(image)]})
        # No early stop after actions that spoke for themselves: the model often does one step per
        # round ("look at the balcony, then turn to the door" stopped after the balcony, "... and tell me
        # if the light is on" lost its answer, 2026-11-13).
    # Not cut any more: the prompt keeps ordinary replies short, and an explanation the user asked for is
    # spoken whole (it was cut to two sentences, "Analysis done. 160 seconds, 78 steps.", 2026-11-16).
    reply = reply.strip() if reply else None
    if asked:
        # the question is the reply: the model's own words after it said "Shall I?" a second time (2026-11-28)
        reply = None
    done = [x for x in said if not (reply and _covered(x, reply))]
    return actions, " ".join(done + ([reply] if reply else [])) or None


# The brain ----------------------------------------------------------------------------------------

def camera_server():
    """The camera Aurora sees through: an arm or plugin with a "look" tool (a camera arm first)."""
    h = mcphost.host()
    arms = hub.HUB.arms if hub.HUB else None
    names = sorted(h.names(), key=lambda n: 0 if arms and arms.kind(n) == "camera" else 1)
    for name in names:
        try:
            if _server_ok(name) and any(t.get("name") == "look" for t in h.list_tools(name)):
                return name
        except mcphost.MCPError:
            continue
    return None


def camera_presets():
    """Saved camera positions, from the camera's preset tool (its name enum)."""
    server = camera_server()
    if not server:
        return []
    for t in mcphost.host().list_tools(server):
        if t.get("name") == "preset":
            names = ((t.get("inputSchema") or {}).get("properties") or {}).get("name", {}).get("enum") or []
            return [{"id": n, "name": n} for n in names]
    return []


def _llm_problem(e):
    """(problem code, what Aurora says) for a failed model call."""
    if isinstance(e, urllib.error.HTTPError):
        if e.code in (401, 403):
            return "AUR-401", "My AI connection refused my key. Check it under Language model on the settings page."
        if e.code == 429:
            return "AUR-402", "My AI connection's limit is used up for now. Try again later, or choose another model."
        return "AUR-404", "My AI connection answered with an error, I could not do that right now."
    if isinstance(e, OSError):             # URLError, refused, timeout
        return "AUR-403", "I cannot reach my AI connection right now, try again in a moment."
    return "AUR-404", "Something went wrong, I could not do that right now."


def _llm_detail(e):
    if isinstance(e, urllib.error.HTTPError):
        try:
            body = e.read(600).decode("utf-8", "replace")
        except Exception:                  # noqa: BLE001
            body = ""
        return f"HTTP {e.code} {e.reason}: {body}"
    return f"{type(e).__name__}: {e}"


class Brain:
    """Handles one utterance at a time for the hub (hub.Hub.ask)."""

    def handle(self, text, source="ui", history=(), image=None):
        """Returns (reply to speak, actions). source: satellite id; history: earlier
        turns of the shared conversation (hub.Hub.recent())."""
        _turn.tools = []
        _turn.calls = []
        _turn.route = None
        _turn.source = source
        if not text and not image:
            return lang.t(hub.NO_CATCH), None
        import problems
        if not (LLM_KEY and LLM_MODEL):
            problems.report("AUR-405", "", "brain")
            return lang.t("The language model is not set up."), None
        try:
            _, reply = ask_llm(text, camera_presets(), self.snapshot, history=history, source=source, image=image)
        except Exception as e:
            log.warning("llm failed: %s", e)
            # Say why: "Why can't you do it?" got the same sentence again (2026-11-17, the proxy was down).
            # An HTTP error is an OSError too, but the provider answered: a refused key or a used-up limit is
            # not "cannot reach" (a friend's free OpenRouter model, 50 a day, 2026-11-30).
            code, say = _llm_problem(e)
            problems.report(code, f"{LLM_MODEL} at {LLM_URL}: {_llm_detail(e)}", "brain")
            return lang.t(say), None
        problems.resolve("AUR-403", "brain")
        problems.resolve("AUR-402", "brain")
        return reply or lang.t(hub.NO_CATCH), None

    @staticmethod
    def route_used():
        """{tier, model, s[, up]}: the router's choice in this thread's last turn, or None."""
        return getattr(_turn, "route", None)

    @staticmethod
    def calls_used():
        """[tool, args, result] the LLM called in this thread's last turn ("_say": its own words between
        calls)."""
        return list(getattr(_turn, "calls", []))

    @staticmethod
    def tools_used():
        """Tools the LLM called in this thread's last turn (cleared by handle())."""
        return list(getattr(_turn, "tools", []))

    @staticmethod
    def snapshot():
        """The camera's image now (JPEG) with its note (who is in view), or None."""
        server = camera_server()
        if not server:
            return None
        r = mcphost.host().call(server, "look", {}, timeout=20)
        if r["error"] or not r["images"]:
            return None
        return base64.b64decode(r["images"][-1][1])

    @staticmethod
    def transcribe(pcm, source=None):
        if hub.HUB:
            return hub.HUB.transcribe(pcm, source)
        return speech.transcribe(pcm, config.get("language", "en"))

    @staticmethod
    def run_confirmed(a):
        """Run an action the user confirmed with "yes" (parked by hub.confirm_later)."""
        try:
            if a["type"] == "adp_yes":
                import adpbridge
                return adpbridge.BRIDGE.confirmed(a["key"]) if adpbridge.BRIDGE else lang.t("I could not do it.")
            if a["type"] == "mcp":
                remember_places(a.get("places"))
                # the user's yes: the tool's own "confirmed" and the ADP call's (adpbridge reads user_confirmed)
                _turn.user_yes = True
                try:
                    r = mcphost.host().call_named(a["name"], {**a["args"], "confirmed": True})
                finally:
                    _turn.user_yes = False
                return _say(r) or lang.t("Done." if not r["error"] else "I could not do it.")
        except Exception as e:
            log.warning("confirmed action failed: %s", e)
        return lang.t("I could not do it.")


BRAIN = Brain()
