"""The diagnostics file (Settings > Problems > Download diagnostics): one text with what someone helping needs to
see: the machine, how the hub runs, speech recognition, the services, the problems with their codes and the last
lines of the logs. Every line goes through the vault's masking (known secrets and secret-shaped values); the
home network's addresses stay, as in install/windows/diagnose.ps1.
"""

import os
import platform
import sys
import time

import paths
import problems


def _tail(path, n):
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - n * 400))
            return f.read().decode("utf-8", "replace").splitlines()[-n:]
    except OSError:
        return None


def _when(t):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))


def build(services_status=None):
    out = []
    say = out.append

    def section(t):
        say("")
        say(f"==== {t} ====")

    section("this hub")
    say(f"time {_when(time.time())}")
    say(f"{platform.platform()}, Python {sys.version.split()[0]}, {os.cpu_count()} threads")
    mode = "Docker" if paths.DOCKER else (os.environ.get("AURORA_MODE") or "terminal")
    say(f"runs: {mode}, data {paths.ROOT or '/state'}")
    try:
        import shutil
        free = shutil.disk_usage(paths.STATE).free / 1e9
        say(f"free disk where the data is: {free:.1f} GB")
    except OSError:
        pass
    try:
        if os.name == "nt":
            import ctypes

            class Mem(ctypes.Structure):
                _fields_ = [("len", ctypes.c_ulong), ("load", ctypes.c_ulong)] + \
                           [(n, ctypes.c_ulonglong) for n in ("total", "avail", "pt", "pa", "vt", "va", "ve")]
            m = Mem()
            m.len = ctypes.sizeof(Mem)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            say(f"RAM {m.total / 2**30:.1f} GB, free {m.avail / 2**30:.1f} GB")
        else:
            info = dict(line.split(":", 1) for line in open("/proc/meminfo") if ":" in line)
            say(f"RAM {int(info['MemTotal'].split()[0]) / 2**20:.1f} GB, "
                f"free {int(info['MemAvailable'].split()[0]) / 2**20:.1f} GB")
    except Exception:                  # noqa: BLE001
        pass

    section("speech recognition")
    try:
        import speech
        st = speech.status()
        for k in ("engine", "state", "device", "compute", "model", "gpu", "vram_mb", "cuda", "loaded_s", "error", "want"):
            if st.get(k) not in (None, ""):
                say(f"{k}: {st[k]}")
    except Exception as e:             # noqa: BLE001
        say(f"no status: {e}")
    probe = _tail(paths.STATE / "models" / "stt_gpu_probe.json", 30)
    if probe:
        say("GPU tests: " + " ".join(x.strip() for x in probe))

    section("services")
    for name, state in (services_status or {}).items():
        say(f"{name}: {state}")

    section("problems (Settings > Problems)")
    act = problems.active()
    if not act:
        say("none")
    for p in act:
        say(f"{p['code']} {p['title']}{' (' + p['source'] + ')' if p['source'] else ''}: {p['count']}x, "
            f"last {_when(p['last'])}")
        if p.get("detail"):
            say(f"    {p['detail']}")
    say("-- the last reports, resolved ones too")
    for r in problems.history(30):
        say(f"{_when(r['t'])} {r['code']} {'resolved' if r.get('resolved') else ''} {r.get('source', '')} "
            f"{(r.get('detail') or '')[:200]}")

    logs = paths.STATE / "logs"
    for name, n in (("hub.log", 400), ("memory.log", 80), ("voice.log", 80)):
        section(f"log {name}")
        lines = _tail(logs / name, n)
        out.extend(lines if lines is not None else ["(none)"])
    if os.name == "nt" and paths.ROOT is not None:
        section("the Windows setup's log")
        lines = _tail(paths.ROOT.parent / "hub-install.log", 120)
        out.extend([x for x in lines if " Downloading " not in x] if lines else ["(none)"])

    text = "\n".join(out) + "\n"
    try:
        import vault
        text = vault.redact(text, keep=True)[0]
    except Exception:                  # noqa: BLE001
        pass
    return "Aurora diagnostics. No keys or passwords (masked); it has the home network's addresses.\n" + text
