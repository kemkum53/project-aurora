"""speechlog.Store: keeping, checking, scoring and pruning recognised commands."""

import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "hub" / "app"))
import speechlog  # noqa: E402

FAILS = 0


def check(name, got, want):
    global FAILS
    ok = got == want
    FAILS += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}: {got!r}" + ("" if ok else f" (want {want!r})"))


with tempfile.TemporaryDirectory() as d:
    st = speechlog.Store(d)
    pcm = b"\0\0" * 16000
    check("too short is not kept", st.add(b"\0\0" * 100, "x", "pc"), None)
    a = st.add(pcm, "Turn on the bedroom light.", "pc", "RTX · large-v3-turbo", 250)
    b = st.add(pcm, "Subtitles by M.K.", "camera")
    c = st.add(pcm, "Is their impotent?", "pc")
    check("three kept", len(st.list()), 3)
    check("wav comes back", len(st.wav(a)) > 32000, True)
    st.label(a, "turn on the bedroom light")
    st.label(b, "")
    st.label(c, "Is there important mail?")
    check("only unchecked", st.list(only="unchecked"), [])
    s = st.stats()
    check("exact sentences (made-up text on no speech is wrong)", (s["checked"], s["right"]), (3, 1))
    check("word error rate", s["wer"], round(3 / 9, 3))
    st.label(c, checked=False)
    check("undo", [m["id"] for m in st.list(only="unchecked")], [c])
    st.remove(c)
    check("removed", len(st.list()), 2)
    try:
        st.wav("../../etc/passwd")
        check("bad id refused", False, True)
    except ValueError:
        check("bad id refused", True, True)
    speechlog.KEEP = 2
    for _ in range(4):
        st.add(pcm, "x", "pc")
    check("unchecked pruned, checked kept", (len(st.list(only="unchecked")), len(st.list(only="checked"))), (2, 2))

check("normalising", speechlog.norm("LIGHT, Paris!"), "light paris")
# the user's language's lower case (a pack may lower some letters differently), the case from a fixture
import json  # noqa: E402
import config  # noqa: E402
fx = json.loads((pathlib.Path(__file__).resolve().parent.parent / "packages" / "lang" / "tests" / "fixtures" /
                 "tr_hub.json").read_text(encoding="utf-8"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
config.VALUES["language"] = fx["language"]
check(f"{fx['language']}: normalising", speechlog.norm(fx["speechlog"]["norm"][0]), fx["speechlog"]["norm"][1])
config.VALUES["language"] = "en"
print("all passed" if not FAILS else f"{FAILS} failed")
sys.exit(1 if FAILS else 0)
