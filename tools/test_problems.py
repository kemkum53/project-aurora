"""Problems with codes (hub/app/problems.py), the speech recognition plan per graphics card (aurora_stt.plan), the
language model's errors told apart (brain._llm_problem), and docs/errors.md listing every code."""
import os
import pathlib
import sys
import tempfile
import urllib.error

ROOT = pathlib.Path(__file__).resolve().parent.parent
d = tempfile.mkdtemp()
os.environ["AURORA_DATA"] = d
sys.path[:0] = [str(ROOT / "hub" / "app"), str(ROOT / "packages" / "stt")]
fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(("ok  " if ok else "FAIL") + f" {name}: {got}" + ("" if ok else f" (want {want})"))


import problems  # noqa: E402

check("nothing at first", problems.active(), [])
problems.report("AUR-301", "exit code 1", "memory")
problems.report("AUR-301", "exit code 2", "memory")
problems.report("AUR-402", "HTTP 429", "brain")
a = problems.active()
check("one row per code and source", [(p["code"], p["count"]) for p in a], [("AUR-402", 1), ("AUR-301", 2)])
check("the last detail", a[1]["detail"], "exit code 2")
check("title and fix from the catalog", bool(a[1]["title"] and a[1]["fix"]), True)
problems.resolve("AUR-301", "memory")
check("resolved leaves the list", [p["code"] for p in problems.active()], ["AUR-402"])
problems.report("AUR-301", "again", "memory")
check("reported again comes back with a new count", [(p["code"], p["count"]) for p in problems.active()][0], ("AUR-301", 1))
problems.dismiss()
check("dismiss all", problems.active(), [])
check("history keeps the resolved ones", len(problems.history()) >= 6, True)
problems.MAX_LINES = 5
for i in range(12):
    problems.report("AUR-201", str(i))
problems.active()
check("the file is kept small", len(open(problems.FILE, encoding="utf-8").read().splitlines()) <= 10, True)

import aurora_stt  # noqa: E402


def hw(gpu, mb):
    return {"cuda": True, "gpu": gpu, "vram_mb": mb, "driver": "1"}


check("GTX 1650 (4 GB): small, int8", aurora_stt.plan("auto", "auto", hw("NVIDIA GeForce GTX 1650", 4096)),
      ("cuda", "int8", "small"))
check("RTX 3050 (4 GB): small, int8_float16", aurora_stt.plan("auto", "auto", hw("NVIDIA GeForce RTX 3050", 4096)),
      ("cuda", "int8_float16", "small"))
check("RTX 3060 Ti (8 GB): large, float16", aurora_stt.plan("auto", "auto", hw("NVIDIA GeForce RTX 3060 Ti", 8192)),
      ("cuda", "float16", "large-v3-turbo"))
check("GTX 1660 SUPER (6 GB): large, no float16", aurora_stt.plan("auto", "auto", hw("NVIDIA GeForce GTX 1660 SUPER", 6144)),
      ("cuda", "int8", "large-v3-turbo"))
check("2 GB: the CPU", aurora_stt.plan("auto", "auto", hw("NVIDIA GeForce GTX 1050", 2048)), ("cpu", "int8", "small"))
check("no GPU: the CPU", aurora_stt.plan("auto", "auto", {"cuda": False, "gpu": None, "vram_mb": None}),
      ("cpu", "int8", "small"))
check("a chosen model on a 4 GB card", aurora_stt.plan("cuda", "medium", hw("NVIDIA GeForce GTX 1650", 4096)),
      ("cuda", "int8", "medium"))

# a GPU that failed its test is remembered (for a day) and not tried again
cache = tempfile.mkdtemp()
calls = []
real_run = aurora_stt.subprocess.run


class R:
    returncode = -1073741819
    stdout = ""
    stderr = "Could not load library cudnn_ops64_9.dll"


aurora_stt.subprocess.run = lambda *a, **k: calls.append(a) or R()
ok, detail = aurora_stt.gpu_probe("small", "int8", cache, hw("NVIDIA GeForce GTX 1650", 4096))
check("a crashed probe fails", (ok, "0xc0000005" in detail, "cudnn" in detail), (False, True, True))
aurora_stt.gpu_probe("small", "int8", cache, hw("NVIDIA GeForce GTX 1650", 4096))
check("and is remembered", len(calls), 1)
aurora_stt.gpu_probe("small", "int8", cache, {**hw("NVIDIA GeForce GTX 1650", 4096), "driver": "2"})
check("a new driver is tried again", len(calls), 2)
aurora_stt.subprocess.run = real_run

sys.modules.setdefault("PIL", type(sys)("PIL"))
sys.modules.setdefault("PIL.Image", type(sys)("PIL.Image"))
sys.modules["PIL"].Image = sys.modules["PIL.Image"]
try:
    import brain
except Exception as e:                      # noqa: BLE001 - brain needs the hub's packages
    print(f"skip brain ({e})")
    brain = None
if brain:
    def http(code):
        return urllib.error.HTTPError("http://x", code, "x", {}, None)
    check("401: the key", brain._llm_problem(http(401))[0], "AUR-401")
    check("429: the limit", brain._llm_problem(http(429))[0], "AUR-402")
    check("500: an error", brain._llm_problem(http(500))[0], "AUR-404")
    check("unreachable", brain._llm_problem(urllib.error.URLError("refused"))[0], "AUR-403")
    check("a timeout", brain._llm_problem(TimeoutError())[0], "AUR-403")

doc = (ROOT / "docs" / "errors.md").read_text(encoding="utf-8")
check("docs/errors.md has every code", [c for c in problems.CATALOG if f"**{c}**" not in doc], [])
print("all passed" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
