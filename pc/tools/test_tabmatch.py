"""desk.match_score: spoken tab names against real tab titles (misheard spellings match, unrelated ones do not).

    python pc/tools/test_tabmatch.py
"""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import desk  # noqa: E402
import lang  # noqa: E402

lang._file = lambda: None           # the language is this test's, never the one this PC's Aurora keeps
lang.set_code("en", save=False)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")      # Turkish cases on a cp1252 console
FIXTURE = json.loads((pathlib.Path(__file__).resolve().parents[2] / "packages" / "lang" / "tests" / "fixtures" / "tr_pc.json")
                     .read_text(encoding="utf-8"))

TABS = ["NOVARA Daily Mix - Music Hub #1", "Lunge Exercise Guide | How to Do a Lunge? - YouTube",
        "Russian Twist (Lv 1) - YouTube", "Daily and weekly rankings | League Tracker", "Overview – Home Assistant",
        "Aurora · Settings", "WhatsApp", "Amazon Web Services Sign In", "Banana bread recipe - Google Search"]
CASES = [("Novera", "NOVARA Daily Mix - Music Hub #1"), ("novara mix", "NOVARA Daily Mix - Music Hub #1"),
         ("music hub", "NOVARA Daily Mix - Music Hub #1"), ("whatsapp", "WhatsApp"), ("watsap", "WhatsApp"),
         ("league tracker", "Daily and weekly rankings | League Tracker"), ("home asistant", "Overview – Home Assistant"),
         ("aurora setings", "Aurora · Settings"), ("rus twist", "Russian Twist (Lv 1) - YouTube"),
         ("netflix", None), ("spotify", None), ("sound", None)]
fails = 0


def run(tabs, cases, tag=""):
    global fails
    for q, want in cases:
        words = desk.query_words(q)
        scored = sorted(((desk.match_score(words, t), t) for t in tabs), reverse=True)
        got = scored[0][1] if scored[0][0] else None
        ok = got == want
        fails += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {tag}{q!r} -> {got!r}" + ("" if ok else f" (want {want!r})"))


run(TABS, CASES)
# Turkish (language pack tr, cases in packages/lang/tests/fixtures/tr_pc.json): spoken names against Turkish titles,
# and the browser's "switch to tab" entry when Windows is in Turkish
lang.set_code("tr", save=False)
run(FIXTURE["tabs"], FIXTURE["tab_cases"], "tr ")
lang.windows = lambda: lang.aurora_lang.get("tr")
for name, want in FIXTURE["switch_to_tab_entries"]:
    got = desk._switch_entry(name)
    fails += got != want
    print(f"{'ok  ' if got == want else 'FAIL'} tr switch-to-tab entry {name!r}: {got}")
lang.set_code("en", save=False)
assert desk.tab_title("NOVARA Daily Mix - Music Hub #1 — Zen Browser") == "NOVARA Daily Mix - Music Hub #1"
assert desk.tab_title("Fleet - Google Chrome") == "Fleet"
print("all passed" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
