"""The hub's services when it is installed without Docker (Windows service, systemd): the long-term memory
(Basic Memory) and the voice (wyoming-piper) run as the hub's own child processes, on the same loopback ports the
Docker services use, so nothing else in the hub knows the difference. Speech recognition is part of the hub
itself; web search without Docker is the built-in DuckDuckGo engine (plugins/web), not a process.

In the Docker image this does nothing: docker compose runs the services (paths.DOCKER).

A service runs when it is switched on (Settings > Services: use_memory, use_tts) and its program is installed
next to the hub's Python (the installers put basic-memory and wyoming-piper into the hub's environment). One that
stops is started again after 2, 4, 8 ... up to 60 s; its output goes to state/logs/<service>.log.
"""

import atexit
import logging
import os
import pathlib
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse

import config
import paths
import problems

log = logging.getLogger("services")
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
RUNNING = {}            # name -> Service


def _program(name):
    """An installed console script: next to the hub's Python first (its venv), else on the PATH."""
    here = pathlib.Path(sys.executable).parent
    for d in (here, here / "Scripts", here / "bin"):
        for n in (name, name + ".exe"):
            if (d / n).is_file():
                return str(d / n)
    return shutil.which(name)


def _port(url, default):
    try:
        return urllib.parse.urlsplit(url if "//" in url else "//" + url).port or default
    except ValueError:
        return default


def _memory():
    prog = _program("basic-memory")
    if not prog:
        return None
    port = _port(config.get("memory_url", "http://127.0.0.1:8095/mcp"), 8095)
    env = {"BASIC_MEMORY_HOME": str(paths.MEMORY / "basic-memory"),
           "BASIC_MEMORY_CONFIG_DIR": str(paths.STATE / "memory-config"),
           "BASIC_MEMORY_DEFAULT_PROJECT": "main", "BASIC_MEMORY_SYNC_CHANGES": "true",
           "BASIC_MEMORY_SYNC_DELAY": "1000", "BASIC_MEMORY_LOG_LEVEL": "INFO"}
    return [prog, "mcp", "--transport", "streamable-http", "--host", "127.0.0.1", "--port", str(port)], env


def _has(module):
    import importlib.util
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def _voice():
    if not _has("wyoming_piper"):
        return None
    import lang
    port = _port(config.get("tts", "127.0.0.1:10200"), 10200)
    voice = config.get("tts_voice") or lang.L().voice or "en_US-lessac-medium"
    data = paths.STATE / "piper"
    data.mkdir(parents=True, exist_ok=True)
    run = pathlib.Path(__file__).resolve().parent / "run_piper.py"      # Windows: see run_piper.py
    return [sys.executable, str(run), "--uri", f"tcp://127.0.0.1:{port}", "--voice", voice, "--data-dir", str(data)], {}


class _Job:
    """Windows: the services in a job object that closes with the hub, so they never outlive it (a hub that is
    killed cannot stop them itself). On Linux systemd stops the whole service group; in a terminal they get
    SIGTERM from stop()."""

    def __init__(self):
        self.handle = None
        if os.name != "nt":
            return
        try:
            import ctypes
            from ctypes import wintypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CreateJobObjectW.restype = wintypes.HANDLE
            k32.OpenProcess.restype = wintypes.HANDLE
            job = k32.CreateJobObjectW(None, None)

            class Limits(ctypes.Structure):
                _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                            ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                            ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                            ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                            ("SchedulingClass", wintypes.DWORD)]

            class Io(ctypes.Structure):
                _fields_ = [(n, ctypes.c_uint64) for n in ("r", "w", "o", "rb", "wb", "ob")]

            class Extended(ctypes.Structure):
                _fields_ = [("Basic", Limits), ("Io", Io), ("ProcessMemoryLimit", ctypes.c_size_t),
                            ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                            ("PeakJobMemoryUsed", ctypes.c_size_t)]

            info = Extended()
            info.Basic.LimitFlags = 0x2000                  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if job and k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
                self.handle, self.k32 = job, k32
        except (OSError, AttributeError) as e:
            log.warning("job object: %s", e)

    def add(self, pid):
        if not self.handle:
            return
        h = self.k32.OpenProcess(0x0001 | 0x0100, False, pid)     # PROCESS_TERMINATE | PROCESS_SET_QUOTA
        if h:
            self.k32.AssignProcessToJobObject(self.handle, h)
            self.k32.CloseHandle(h)


_JOB = None

SPECS = {"memory": ("memory", _memory), "tts": ("voice", _voice)}     # config switch -> (name, command)
CODES = {"memory": "AUR-301", "voice": "AUR-302"}


def _tail(path, n=12):
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 8000))
            return " | ".join(f.read().decode("utf-8", "replace").strip().splitlines()[-n:])
    except OSError:
        return ""


class Service:
    def __init__(self, name, make):
        self.name, self.make = name, make
        self.proc = None
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._run, name=f"service-{name}", daemon=True)

    def _run(self):
        wait = 2
        logs = paths.STATE / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        while not self.stop.is_set():
            spec = self.make()
            if not spec:
                log.warning("%s: its program is not installed; it stays off", self.name)
                problems.report("AUR-303", f"{self.name} is switched on but its program is not installed", self.name)
                return
            cmd, env = spec
            started = time.monotonic()
            try:
                with open(logs / f"{self.name}.log", "ab") as out:
                    self.proc = subprocess.Popen(cmd, env={**os.environ, **env}, stdout=out, stderr=subprocess.STDOUT,
                                                 stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW)
                    _JOB.add(self.proc.pid)
                    log.info("%s started (pid %s)", self.name, self.proc.pid)
                    try:
                        code = self.proc.wait(timeout=120)
                    except subprocess.TimeoutExpired:   # runs for two minutes: a problem it had is gone
                        problems.resolve(CODES.get(self.name, ""), self.name)
                        code = self.proc.wait()
            except OSError as e:
                log.error("%s: %s", self.name, e)
                code = None
            if self.stop.is_set():
                return
            ran = time.monotonic() - started
            wait = 2 if ran > 120 else min(wait * 2, 60)
            log.warning("%s stopped (%s) after %.0f s; again in %d s", self.name, code, ran, wait)
            if wait >= 8:                   # the third quick stop in a row: not a one-off
                problems.report(CODES.get(self.name, "AUR-303"),
                                f"exit code {code} after {ran:.0f} s; its log: {_tail(logs / f'{self.name}.log')}",
                                self.name)
            self.stop.wait(wait)

    def close(self):
        self.stop.set()
        p = self.proc
        if p and p.poll() is None:
            p.terminate()
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                p.kill()


def start():
    """Start the switched-on services (an install without Docker only). Safe to call once at the hub's start."""
    global _JOB
    if paths.DOCKER or os.environ.get("AURORA_SERVICES") == "external":
        return
    _JOB = _JOB or _Job()
    for switch, (name, make) in SPECS.items():
        if config.get(f"use_{switch}", True) is False or name in RUNNING:
            continue
        s = RUNNING[name] = Service(name, make)
        s.thread.start()
    atexit.register(stop)


def stop():
    for s in list(RUNNING.values()):
        s.close()
    RUNNING.clear()


def status():
    """For Settings > Services: {name: "running" | "stopped" | "not installed"}."""
    out = {}
    for _switch, (name, make) in SPECS.items():
        s = RUNNING.get(name)
        if s and s.proc and s.proc.poll() is None:
            out[name] = "running"
        else:
            out[name] = "stopped" if make() else "not installed"
    return out
