"""The brain's requests keep a stable prefix from one turn to the next (no hub, no LLM), so the provider's prompt
cache serves the tools, the system prompt, the core memory that did not change and the earlier turns.
Run: python tools/test_brain_cache.py

Four turns go through brain.ask_llm with a fake model; the first request of the last two is compared the way a
prefix cache does: how much of the later one (tools first, then the messages) is the same as the earlier one. The
time, where the user is and the devices that can speak change between them, as they do at home.
AURORA_CACHE_REPORT=1 only prints the numbers (to measure an older brain.py).
"""
import json
import os
import pathlib
import sys
import time as real_time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "hub" / "app"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import brain  # noqa: E402

failed = 0
REPORT = os.environ.get("AURORA_CACHE_REPORT") == "1"


def check(name, got, want):
    global failed
    ok = got == want
    failed += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}: {got!r}" + ("" if ok else f" (want {want!r})"))


# ~60 tools of a realistic size (the hub offers 50-70, about 8-10k tokens)
TOOLS = [{"type": "function", "function": {"name": f"pc__tool_{i}", "description": "Does one thing on the PC. " * 12,
                                           "parameters": {"type": "object", "properties": {
                                               "a": {"type": "string", "description": "an argument " * 5}}}}}
         for i in range(60)]
CORE = ("Profile: the user lives in a small town, likes cycling and cooking. " * 200).strip()      # the memory, ~3k tokens
STATE = {"now": "", "where": "", "phone": True}
sent = []


class Clock:
    """time with a strftime that gives this turn's minute."""

    def __getattr__(self, k):
        return getattr(real_time, k)

    @staticmethod
    def strftime(fmt, *a):
        return STATE["now"] if fmt.startswith("%Y-%m-%d %H:%M") else real_time.strftime(fmt, *a)


def fake_chat(messages, allow_tools=True, model=None, tools=None, max_tokens=8192):
    sent.append(json.dumps({"tools": brain._enabled_tools(), "messages": messages}, ensure_ascii=False))
    return {"content": "Tamam."}


def core_parts():
    return [("memory", CORE), ("location", "Where the user is: " + STATE["where"])]


brain.time = Clock()
brain._chat = fake_chat
brain._core_parts = core_parts
brain._core_memory = lambda: "\n".join(t for _, t in core_parts())        # what an older brain.py reads
brain._mcp_tools = lambda: TOOLS


class Live:
    features = {}

    def enabled(self, name):
        return True

    def tool(self, *a):
        pass


class FakeHub:
    """What the brain asks the hub for; the phone app is connected or not (STATE["phone"])."""
    live, arms = Live(), None

    def speakers(self, online=True):
        return ["pc"] + (["phone"] if STATE["phone"] or not online else [])

    def label(self, sid):
        return {"pc": "PC (desk)", "phone": "phone"}[sid]

    def take_untold(self):
        return None

    def interim(self, *a):
        pass


brain.hub.HUB = FakeHub()
brain.LLM_KEY = brain.LLM_MODEL = "test"


def turn(text, now, where, history, phone):
    STATE.update(now=now, where=where, phone=phone)
    n = len(sent)
    brain.ask_llm(text, {}, history=history, source="phone")
    return sent[n]


history, said = [], ["merhaba", "saat kaç", "ışığı aç"]
for i, text in enumerate(said):       # what the camera sees changes every turn, the memory does not
    first = turn(text, f"2026-11-23 21:2{i}, Monday", f"home, camera: {i} people", history, True)
    history = history + [{"at": real_time.time(), "user": text, "assistant": "Tamam."}]
second = turn("kaç derece", "2026-11-23 21:26, Monday", "home, camera: nobody", history, False)     # the phone app went away

common = len(os.path.commonprefix([first, second]))
print(f"     first round of the last turn: ~{len(second) // 4} tokens, the same as the turn before for the first "
      f"~{common // 4} ({100 * common // len(second)} %)")
if REPORT:
    raise SystemExit(0)

m1, m2 = json.loads(first)["messages"], json.loads(second)["messages"]
check("the system prompt is the same in both turns", m1[0] == m2[0], True)
check("the system prompt has no time", "21:2" in m1[0]["content"], False)
check("the core memory that did not change is in the system prompt, the one that did is not",
      (CORE in m2[0]["content"], "camera: nobody" in m2[0]["content"], "camera: nobody" in m2[-1]["content"]),
      (True, False, True))
check("the earlier turns are sent as they were said", [m["content"] for m in m2[1:-1:2]], said)
check("the context leads the newest message", (m2[-1]["content"].startswith("<context>"),
                                                 "21:26" in m2[-1]["content"], m2[-1]["content"].endswith("kaç derece")),
      (True, True, True))
check("the voice tools name the phone while it is away", '"phone"' in second, True)
check("the voice tools come after the others", second.index('"announce_on"') > second.index('"pc__tool_59"'), True)
check("more than 90 % of the last turn's first round is the turn before's prefix", common > 0.9 * len(second), True)
print("all passed" if not failed else f"{failed} failed")
sys.exit(1 if failed else 0)
