"""Which model answers a message: a very small model decides at once, with no thinking, and the turn runs on it.

    S  small and quick: a greeting, small talk, a device, a timer, the time or the weather, a quick fact, a short
       answer to Aurora's last question                                  -> model_small
    M  normal: a few tools, notes, mail, the screen, a summary           -> the assistant's model (llm_model)
    L  hard: research across sources, a long multi-step job, careful writing or analysis, code, a decision with
       many sides, or the user asks for it to be thorough               -> model_big

The router sees the message and the last exchange (a "yes" goes where the question was), answers one letter in
well under a second, and anything that goes wrong (no answer, a strange one, too slow) means the normal model. A
turn on the small model that turns out bigger (many tool rounds) moves up to the normal model (brain.ask_llm).
Settings: router_model (empty: no routing), model_small, model_big (an empty one: the normal model).
"""

import logging
import re
import threading
import time

import config

log = logging.getLogger("router")

TIMEOUT_S = 2          # slower than this: the normal model, not a wait
PROMPT = (
    "You route messages to a home voice assistant (it controls the home, reads mail, notes and the screen, runs "
    "jobs on the user's PC) to the right model size. Answer with one letter only:\n"
    "S = small and quick: a greeting or small talk, one device or a room (lights, TV, music, volume), a timer or an "
    "alarm, the time, date or weather, a quick fact, a short answer (yes, no, a name) to the assistant's last "
    "question when that question was simple.\n"
    "M = normal: needs a few steps or tools: check or show something (parcels, mail, the calendar, a note), a "
    "summary, a plan for the day, a saved task, remembering something, a question that needs looking up.\n"
    "L = hard: research across many sources, a long multi-step job on the PC, writing or analysing something long "
    "or careful, code, a choice with many sides, or the user asks for it to be thorough or detailed ('detaylı', "
    "'iyice araştır', 'think hard').\n"
    "When in doubt between two, take the bigger one.")
_last = threading.local()


def models():
    """{tier: model}, or None when there is no routing."""
    if not config.get("router_model"):
        return None
    main = config.get("llm_model") or ""
    return {"S": config.get("model_small") or main, "M": main, "L": config.get("model_big") or main}


def route(text, history=(), image=False, chat=None):
    """(tier, model, seconds) for a message; tier "M" and the normal model when not routed. chat(messages, model,
    timeout) -> the model's message (brain._chat)."""
    m = models()
    if not m or not isinstance(text, str) or not text.strip():
        return "M", config.get("llm_model"), 0.0
    last = history[-1] if history else None
    ctx = ""
    if last:
        ctx = (f"The last exchange:\nUser: {str(last.get('user') or '')[:300]}\nAssistant: "
               f"{str(last.get('assistant') or '')[:300]}\n\n")
    t0 = time.monotonic()
    tier = "M"
    try:
        msg = chat([{"role": "system", "content": PROMPT},
                    {"role": "user", "content": f"{ctx}The message: {text[:1500]}\n\nThe letter:"}],
                   model=config.get("router_model"), timeout=TIMEOUT_S)
        got = re.search(r"\b([SML])\b|^\W*([SML])", str(msg.get("content") or "").upper())
        if got:
            tier = got.group(1) or got.group(2)
    except Exception as e:      # noqa: BLE001 - the router is a shortcut, never a way to fail a turn
        log.info("router: no decision (%s), the normal model", e)
    if image and tier == "S":
        tier = "M"              # a picture is not a quick one
    took = time.monotonic() - t0
    log.info("router: %s -> %s (%s) in %.2f s", text[:60].replace("\n", " "), tier, m[tier], took)
    return tier, m[tier], took
