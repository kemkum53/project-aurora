"""Speech to text inside Aurora and Aurora PC: faster-whisper in the process, no separate server.

The engine looks at the machine itself: an NVIDIA GPU with 6 GB or more gets the large model in float16, a smaller
one (4 GB, a GTX 1650) the small model in int8, anything else the small one in int8 on the CPU (a Raspberry Pi 5
does a sentence in a few seconds). The GTX 16 series gets no float16 (it is slow or wrong there).

A GPU is tried in a separate process first (probe): a broken CUDA library or driver can end the process that
loads it, not only raise an error, and then the whole hub would go with it. The probe's answer is kept per card,
driver and model, so it runs once; a GPU that failed is not tried again until one of those changes. Both can be overridden: the
device ("auto", "cuda", "cpu") and the model (a faster-whisper size like "small" / "large-v3-turbo", a Hugging Face
repository of a CTranslate2 model, or a folder with one: a fine-tuned model of your own works the same way).

Hotwords (the assistant's name, the user's, device and people names) are passed with each request, so "Aurora"
is not heard as "ora ora".

    engine = Engine(device="auto", model="auto", cache="~/.aurora/models")
    engine.start()                      # loads in the background
    text = engine.transcribe(pcm, "en", hotwords="Aurora Alex Desktop")

pcm: 16 kHz mono signed 16-bit little-endian.
"""

import json
import logging
import os
import pathlib
import shutil
import subprocess
import sys
import threading
import time

log = logging.getLogger("stt")

RATE = 16000
GPU_MODEL = "large-v3-turbo"
CPU_MODEL = "small"
SIZES = ["tiny", "base", "small", "medium", "large-v3", "large-v3-turbo"]
SMALL_GPU_MODEL = "small"
MIN_GPU_MB = 3500                 # below this the CPU: the desktop takes 0.3-0.5 GB of a 4 GB card
BIG_GPU_MB = 6000                 # large-v3-turbo in float16 needs about 2.5 GB and room for the work
PROBE_TIMEOUT = 1800              # the probe downloads the model the first time
REPORT = None                     # report(code, detail): the hub's problems.report (codes in hub/app/problems.py)


def _report(code, detail):
    try:
        if REPORT:
            REPORT(code, detail)
    except Exception:                 # noqa: BLE001
        pass


def no_fp16(gpu):
    """Cards where float16 is slow or gives wrong results (GTX 16xx and MX: Turing without tensor cores)."""
    g = (gpu or "").upper()
    return "GTX 16" in g or " MX4" in g or " MX5" in g
MAX_TOKENS = 160                  # a long dictated sentence fits; a hallucinated loop stops


def _cuda_dlls():
    """Windows: the CUDA libraries that come as pip packages (nvidia-cublas-cu12, nvidia-cudnn-cu12) are not on
    the DLL search path by themselves."""
    if os.name != "nt" or getattr(_cuda_dlls, "done", False):
        return
    _cuda_dlls.done = True
    try:
        import nvidia
    except ImportError:
        return
    for base in getattr(nvidia, "__path__", []):
        for b in pathlib.Path(base).glob("*/bin"):
            try:
                os.add_dll_directory(str(b))
            except OSError:
                continue
            os.environ["PATH"] = str(b) + os.pathsep + os.environ.get("PATH", "")


def _cuda_libs():
    """Windows: the driver alone is not enough, ctranslate2 needs cuBLAS too (pip nvidia-cublas-cu12, which Aurora
    PC installs with an NVIDIA card, or a CUDA toolkit on the PATH). The hub's own Python has none: without this its
    speech recognition went to the GPU and failed there (a friend's GTX 1650, 2026-11-30)."""
    if os.name != "nt":
        return True
    import ctypes.util
    if ctypes.util.find_library("cublas64_12"):
        return True
    try:
        import nvidia
    except ImportError:
        return False
    return any(any(pathlib.Path(b).glob("*/bin/cublas64_*.dll")) for b in getattr(nvidia, "__path__", []))


def available():
    """faster-whisper is installed here and loads (on Windows its ctranslate2.dll needs the Visual C++ runtime)."""
    try:
        import faster_whisper  # noqa: F401
        return True
    except ImportError:
        return False
    except OSError as e:
        log.warning("speech recognition cannot load: %s", e)
        return False


def hardware():
    """What this machine has for speech: {"cuda", "gpu", "vram_mb", "cpus"}."""
    info = {"cuda": False, "gpu": None, "vram_mb": None, "driver": None, "cpus": os.cpu_count() or 1}
    if shutil.which("nvidia-smi"):
        try:
            r = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version",
                                "--format=csv,noheader,nounits"],
                               capture_output=True, text=True, timeout=8,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            line = (r.stdout or "").strip().splitlines()[0] if r.returncode == 0 and r.stdout.strip() else ""
            if line:
                name, mb, driver = [x.strip() for x in line.rsplit(",", 2)]
                info.update(gpu=name, vram_mb=int(float(mb)), driver=driver)
        except (OSError, subprocess.SubprocessError, ValueError, IndexError):
            pass
    try:
        _cuda_dlls()
        import ctranslate2
        info["cuda"] = ctranslate2.get_cuda_device_count() > 0 and _cuda_libs()
    except Exception:            # noqa: BLE001 - no ctranslate2, or a broken CUDA install
        pass
    return info


def plan(device="auto", model="auto", hw=None):
    """(device, compute type, model) for these wishes on this machine."""
    hw = hw if hw is not None else hardware()
    vram = hw.get("vram_mb")
    auto = (model or "auto") == "auto"
    gpu_ok = hw["cuda"] and (not auto or (vram or MIN_GPU_MB) >= MIN_GPU_MB)
    use = "cuda" if device in ("auto", "cuda", "", None) and gpu_ok else "cpu"
    if device == "cuda" and use != "cuda":
        log.warning("no usable GPU here: speech recognition runs on the CPU")
    if use == "cpu":
        return "cpu", "int8", (CPU_MODEL if auto else model)
    big = vram is None or vram >= BIG_GPU_MB
    chosen = (GPU_MODEL if big else SMALL_GPU_MODEL) if auto else model
    if no_fp16(hw.get("gpu")):
        compute = "int8"                 # int8 weights, float32 for the rest
    else:
        compute = "float16" if big else "int8_float16"
    return "cuda", compute, chosen


def _probe_file(cache):
    return pathlib.Path(cache or os.path.expanduser("~/.cache")) / "stt_gpu_probe.json"


def _probe_key(hw, model, compute):
    try:
        import ctranslate2
        ct = ctranslate2.__version__
    except Exception:                    # noqa: BLE001
        ct = "?"
    return f"{hw.get('gpu')}|{hw.get('driver')}|{model}|{compute}|{ct}"


def gpu_probe(model, compute, cache, hw):
    """(ok, detail): the model loaded and ran on the GPU in a separate process. Kept per card, driver, model."""
    f = _probe_file(cache)
    key = _probe_key(hw, model, compute)
    try:
        known = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        known = {}
    # a failure is tried again after a day (a download that failed looks the same); the probe cannot hurt the hub
    if key in known and (known[key]["ok"] or time.time() - known[key].get("t", 0) < 86400):
        return known[key]["ok"], known[key].get("detail", "")
    log.info("speech recognition: trying %s (%s) on the GPU in a separate process first", model, compute)
    try:
        r = subprocess.run([sys.executable, os.path.abspath(__file__), "--probe", model, compute, cache or ""],
                           capture_output=True, text=True, timeout=PROBE_TIMEOUT,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        ok = r.returncode == 0
        tail = " | ".join((r.stderr or r.stdout or "").strip().splitlines()[-6:])
        detail = "" if ok else f"exit code {r.returncode} ({r.returncode & 0xFFFFFFFF:#x}): {tail}"[:800]
    except subprocess.TimeoutExpired:
        ok, detail = False, f"no answer in {PROBE_TIMEOUT} s"
    except OSError as e:
        return True, f"probe not run: {e}"      # cannot test: load as before
    known[key] = {"ok": ok, "detail": detail, "t": int(time.time())}
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(known, indent=1), encoding="utf-8")
    except OSError:
        pass
    return ok, detail


def _probe_main(model, compute, cache):
    """python aurora_stt.py --probe <model> <compute> <cache>: load on the GPU and run a second of silence."""
    logging.basicConfig(level=logging.WARNING)
    _cuda_dlls()
    import numpy as np
    from faster_whisper import WhisperModel
    m = WhisperModel(model, device="cuda", compute_type=compute, download_root=cache or None)
    list(m.transcribe(np.zeros(RATE, np.float32), language="en", beam_size=1, without_timestamps=True,
                      max_new_tokens=8)[0])
    print("ok")
    return 0


class Engine:
    def __init__(self, device="auto", model="auto", cache=None, threads=0):
        self.want = {"device": device or "auto", "model": model or "auto"}
        self.cache = str(pathlib.Path(os.path.expanduser(cache))) if cache else None
        self.threads = threads
        self.lock = threading.Lock()          # one model, one request at a time
        self.model = None
        self.hw = None
        self.state = {"state": "off", "device": None, "compute": None, "model": None, "error": None,
                      "last_ms": None, "loaded_s": None}
        self._loading = None

    # loading ------------------------------------------------------------------------------------

    def start(self):
        """Load in the background (the first request waits for it)."""
        if self._loading is None or not self._loading.is_alive():
            self._loading = threading.Thread(target=self._load_safe, name="stt-load", daemon=True)
            self._loading.start()

    def configure(self, device=None, model=None):
        """New wishes (a setting changed): reload when the result differs."""
        new = {"device": device or self.want["device"], "model": model or self.want["model"]}
        if new != self.want:
            self.want = new
            with self.lock:
                self.model = None
                self.state.update(state="off")
            self.start()

    def _load_safe(self):
        try:
            self._load()
        except Exception as e:      # noqa: BLE001
            log.error("speech recognition could not load: %s", e)
            if "not installed" not in str(e):
                _report("AUR-201", str(e))

    def _load(self):
        if not available():
            self.state.update(state="error", error="faster-whisper is not installed")
            _report("AUR-203", "")
            raise RuntimeError("faster-whisper is not installed")
        from faster_whisper import WhisperModel
        if self.hw is None:
            self.hw = hardware()
        device, compute, model = plan(self.want["device"], self.want["model"], self.hw)
        if device == "cuda":
            ok, detail = gpu_probe(model, compute, self.cache, self.hw)
            if not ok:
                log.warning("the GPU failed the test (%s): speech recognition runs on the CPU", detail)
                _report("AUR-202", f"{self.hw.get('gpu')}, driver {self.hw.get('driver')}, {model} {compute}: {detail}")
                device, compute, model = plan("cpu", self.want["model"], self.hw)
        with self.lock:
            if self.model is not None:
                return
            self.state.update(state="loading", device=device, compute=compute, model=model, error=None)
            t0 = time.monotonic()
            try:
                self.model = WhisperModel(model, device=device, compute_type=compute, download_root=self.cache,
                                          cpu_threads=self.threads or 0)
                if device == "cuda":
                    # The first request on a GPU pays for the kernels (1.8 s for 2.7 s of speech against 0.25 s
                    # after); it also loads cuBLAS, which a GPU without the CUDA libraries does not have.
                    import numpy as np
                    list(self.model.transcribe(np.zeros(RATE, np.float32), language="en", beam_size=1,
                                               without_timestamps=True, max_new_tokens=8)[0])
            except Exception as e:      # noqa: BLE001 - a GPU that ctranslate2 cannot use: the CPU still works
                if device != "cuda":
                    self.state.update(state="error", error=str(e)[:300])
                    raise
                log.warning("the GPU cannot run the model (%s); using the CPU", e)
                _report("AUR-202", f"{self.hw.get('gpu')}: {e}")
                self.model = None
                device, compute, model = plan("cpu", self.want["model"], self.hw)
                self.state.update(device=device, compute=compute, model=model)
                self.model = WhisperModel(model, device=device, compute_type=compute, download_root=self.cache,
                                          cpu_threads=self.threads or 0)
            self.state.update(state="ready", device=device, compute=compute, model=model,
                              loaded_s=round(time.monotonic() - t0, 1))
        log.info("speech recognition ready: %s on %s (%s), %.1f s", model, device, compute,
                 self.state["loaded_s"])

    # use ----------------------------------------------------------------------------------------

    def status(self):
        hw = self.hw or {}
        return {**self.state, "gpu": hw.get("gpu"), "cuda": hw.get("cuda"), "vram_mb": hw.get("vram_mb"),
                "want": dict(self.want)}

    def ready(self):
        return self.model is not None

    def transcribe(self, pcm, language="en", hotwords="", timeout=120):
        """16 kHz mono s16le -> text."""
        if self.model is None:
            self.start()
            self._loading.join(timeout)
            if self.model is None:
                raise RuntimeError(self.state.get("error") or "speech recognition is not ready")
        import numpy as np
        audio = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        cuda = self.state["device"] == "cuda"
        t0 = time.monotonic()
        with self.lock:
            # Greedy: on 30 real camera clips beam 5 was no more accurate and once turned a real sentence into
            # "Thank you for watching".
            segments, _ = self.model.transcribe(
                audio, language=language or None, beam_size=1, temperature=0.0,
                # Only the speech goes to Whisper (Silero VAD): on 30 real camera clips 11 of 13 silent or noisy
                # ones came back empty instead of a made-up subtitle credit, and two sentences came out right that did not.
                vad_filter=True,
                condition_on_previous_text=False, without_timestamps=True, max_new_tokens=MAX_TOKENS,
                hotwords=(hotwords or None))
            text = " ".join(s.text.strip() for s in segments).strip()
        self.state["last_ms"] = int((time.monotonic() - t0) * 1000)
        log.info("stt %s %d ms (%.1f s of audio)", self.state["device"], self.state["last_ms"], len(pcm) / (2 * RATE))
        return text


def describe(status):
    """A short label for the screens: "RTX 3060 Ti · large-v3-turbo" / "CPU · small"."""
    where = (status.get("gpu") or "GPU") if status.get("device") == "cuda" else "CPU"
    where = where.replace("NVIDIA ", "").replace("GeForce ", "")
    return f"{where} · {status.get('model') or '?'}"


if __name__ == "__main__" and len(sys.argv) == 5 and sys.argv[1] == "--probe":
    sys.exit(_probe_main(sys.argv[2], sys.argv[3], sys.argv[4]))
