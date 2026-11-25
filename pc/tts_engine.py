"""Aurora PC's voice: a natural voice made on this PC's graphics card, offered to the hub (hub/app/tts.py).

The engines are big (PyTorch and a model, ~4-5 GB), so they are not part of the app: each one is installed on
request into its own Python environment in <AURORA_HOME>/tts/<engine> (uv, Python 3.11) and runs there as a
worker process (tts_worker.py) that keeps the model loaded.

The engines are files in engines/tts (xtts: XTTS-v2, the default; chatterbox: Chatterbox Multilingual, MIT),
and a file of your own in <AURORA_HOME>/engines/tts is offered the same way (docs/VOICE-ENGINES.md): another
model is one short file, nothing else changes.

Voices: the pack in the app (voices/voices.json: XTTS's studio voices and Turkish voices from real speakers,
with a short preview of each), and the user's own recordings in <AURORA_HOME>/voices.
"""

import base64
import json
import logging
import os
import pathlib
import re
import shutil
import subprocess
import threading
import time

log = logging.getLogger("tts")

PY = "3.11"
TORCH = ["torch==2.6.0", "torchaudio==2.6.0"]
TORCH_INDEX = "https://download.pytorch.org/whl/cu124"
ENGINES = {}          # {id: {"name", "license", ..., "path"}}: engines/tts/*.py, read by load_engines()


def load_engines(app_dir, home):
    """The engine files: the app's and the user's own (<home>/engines/tts, which win). Only the top of a file is
    read here (its constants); load() and say() run in the engine's own Python."""
    import ast
    found = {}
    for folder in (pathlib.Path(app_dir) / "engines" / "tts", pathlib.Path(home) / "engines" / "tts"):
        for f in sorted(folder.glob("*.py")) if folder.is_dir() else []:
            if f.name.startswith("_"):
                continue
            try:
                tree = ast.parse(f.read_text(encoding="utf-8"))
                c = {}
                for node in tree.body:
                    if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                        try:
                            c[node.targets[0].id] = ast.literal_eval(node.value)
                        except ValueError:
                            pass
            except (OSError, SyntaxError) as e:
                log.warning("voice engine %s not read: %s", f, e)
                continue
            eid = str(c.get("ID") or f.stem)
            found[eid] = {"name": c.get("NAME") or eid, "license": c.get("LICENSE") or "",
                          "license_url": c.get("LICENSE_URL") or "", "accept": bool(c.get("ACCEPT")),
                          "default": bool(c.get("DEFAULT")), "vram_mb": int(c.get("VRAM_MB") or 0),
                          "download": c.get("DOWNLOAD") or "", "torch": c.get("TORCH", True) is not False,
                          "pip": list(c.get("PIP") or []), "languages": list(c.get("LANGUAGES") or []),
                          "clones": bool(c.get("CLONES")), "speakers": bool(c.get("SPEAKERS")),
                          "own": folder.parent.parent == pathlib.Path(home), "path": str(f)}
    ENGINES.clear()
    ENGINES.update(sorted(found.items(), key=lambda kv: (not kv[1]["default"], kv[0])))
    return ENGINES
VOICE_ID = re.compile(r"^[a-z0-9_:-]{1,80}$")


def _language():
    """Aurora's language on this PC (lang.py), "" when it cannot be told."""
    try:
        import lang
        return lang.L().code
    except Exception:        # noqa: BLE001
        return ""


class Voice:
    def __init__(self, app_dir, home, cfg, save):
        self.app = pathlib.Path(app_dir)
        self.home = pathlib.Path(home)
        self.cfg = cfg                       # the "tts" part of the app's config (changed here, saved by save())
        self.save = save
        self.root = self.home / "tts"
        self.user_dir = self.home / "voices"
        self.lock = threading.Lock()         # one sentence at a time on the card
        self.proc = None
        self.state = {"state": "off", "engine": "", "error": "", "installing": "", "step": "", "last_ms": None}
        self.speakers = []
        self.on_change = None                # the app: offer the voice to Aurora again
        load_engines(self.app, self.home)

    # the pack and the user's voices ---------------------------------------------------------------------------

    def pack(self):
        for d in (self.app / "voices", self.app.parent / "voices"):
            f = d / "voices.json"
            if f.is_file():
                try:
                    return d, json.loads(f.read_text(encoding="utf-8"))
                except ValueError:
                    break
        return self.app / "voices", {"voices": []}

    def user_voices(self):
        out = []
        for f in sorted(self.user_dir.glob("*.json")) if self.user_dir.is_dir() else []:
            try:
                v = json.loads(f.read_text(encoding="utf-8"))
            except ValueError:
                continue
            if (self.user_dir / f"{f.stem}.wav").is_file():
                out.append({**v, "id": f"user:{f.stem}", "kind": "user",
                            "engines": [k for k, e in ENGINES.items() if e["clones"]]})
        return out

    def voices(self, engine=None):
        """[{"id", "name", "gender", "lang", "kind", "engines", "preview"?}] for one engine (or all)."""
        _, p = self.pack()
        out = []
        for v in p.get("voices", []):
            # a recording works with every engine that clones, a studio voice with the engines named in the pack
            ok = set(v.get("engines") or []) | ({k for k, e in ENGINES.items() if e["clones"]} if v.get("ref") else set())
            out.append({**v, "engines": sorted(ok), "previews": v.get("previews") or {}})
        out += self.user_voices()
        if engine:
            out = [v for v in out if engine in v.get("engines", [])]
        return out

    def _resolve(self, vid, engine, language=""):
        """A voice id -> {"speaker"} (an XTTS studio voice) or {"ref"} (a recording); {} is the engine's own voice."""
        d, _ = self.pack()
        v = next((x for x in self.voices(engine) if x["id"] == vid), None)
        if v is None:
            vid = self.default_voice(engine, language)
            v = next((x for x in self.voices(engine) if x["id"] == vid), None)
        if v is None:
            return {}
        if v.get("kind") == "user":
            return {"ref": str(self.user_dir / f"{vid.split(':', 1)[1]}.wav")}
        if v.get("speaker"):
            return {"speaker": v["speaker"]}
        return {"ref": str(d / v["ref"])} if v.get("ref") else {}

    def voice_for(self, language, engine=None):
        """The voice chosen for a language (Voice page, per language), else the one chosen before languages had
        their own, else the pack's default; a voice of another language's speakers is not used for this one."""
        engine = engine or self.state.get("engine") or self.cfg.get("engine") or ""
        have = {v["id"]: v for v in self.voices(engine)}
        for vid in ((self.cfg.get("voices") or {}).get(language), self.cfg.get("voice"),
                    self.default_voice(engine, language)):
            v = have.get(vid or "")
            if v and (not v.get("lang") or v.get("lang") == language):
                return vid
        # no voice of this language in the pack: a studio voice (any language), else the engine's own ("")
        return next((v["id"] for v in have.values() if v.get("kind") == "studio"), "")

    def default_voice(self, engine, language=""):
        """The pack's default for an engine, for Aurora's language: a plain id is for every language, a dict is
        {language: id} ("*": the rest), so a Turkish speaker is the default only when Aurora speaks Turkish."""
        _, p = self.pack()
        d = (p.get("default") or {}).get(engine)
        if isinstance(d, dict):
            return d.get(language) or d.get("*") or ""
        return d or ""

    def preview_file(self, name):
        """A preview's file in the pack (served to the page)."""
        d, _ = self.pack()
        path = (d / "previews" / name).resolve()
        return path if (d / "previews").resolve() in path.parents and path.is_file() else None

    def add_voice(self, name, gender, wav_b64):
        """The user's own recording (a WAV the page made) as a voice."""
        import wave
        import io
        raw = base64.b64decode(wav_b64)
        with wave.open(io.BytesIO(raw)) as w:
            secs = w.getnframes() / max(1, w.getframerate())
        if secs < 4:
            raise ValueError("the recording is shorter than 4 seconds")
        self.user_dir.mkdir(parents=True, exist_ok=True)
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:30] or "voice"
        vid, n = slug, 2
        while (self.user_dir / f"{vid}.wav").exists():
            vid, n = f"{slug}-{n}", n + 1
        (self.user_dir / f"{vid}.wav").write_bytes(raw)
        (self.user_dir / f"{vid}.json").write_text(json.dumps({"name": name[:40], "gender": gender, "lang": "",
                                                              "seconds": round(secs, 1)}), encoding="utf-8")
        self._changed()
        return f"user:{vid}"

    def remove_voice(self, vid):
        if not vid.startswith("user:") or not VOICE_ID.match(vid):
            raise ValueError("only your own voices can be removed")
        for ext in ("wav", "json"):
            (self.user_dir / f"{vid[5:]}.{ext}").unlink(missing_ok=True)
        if self.cfg.get("voice") == vid:
            self.cfg["voice"] = ""
            self.save()
        self._changed()

    # installing ----------------------------------------------------------------------------------------------

    def env(self, engine):
        return self.root / engine

    def python(self, engine):
        v = self.env(engine) / ".venv"
        return v / "Scripts" / "python.exe" if os.name == "nt" else v / "bin" / "python"

    def installed(self, engine):
        return (self.env(engine) / "installed.json").is_file() and self.python(engine).is_file()

    def uv(self):
        exe = "uv.exe" if os.name == "nt" else "uv"
        for p in (self.app.parent / exe, self.app / exe):
            if p.is_file():
                return str(p)
        return shutil.which("uv") or ""

    def install(self, engine, accepted=False):
        e = ENGINES.get(engine)
        if e is None:
            raise ValueError("unknown engine")
        if e["accept"] and not accepted:
            raise ValueError("the licence must be accepted first")
        if self.state["installing"]:
            raise ValueError("an engine is being installed")
        if not self.uv():
            raise ValueError("uv is not found next to the app")
        threading.Thread(target=self._install, args=(engine,), name="tts-install", daemon=True).start()

    def _install(self, engine):
        e = ENGINES[engine]
        d = self.env(engine)
        d.mkdir(parents=True, exist_ok=True)
        logf = d / "install.log"
        uv = self.uv()
        env = {**os.environ, "UV_PYTHON_INSTALL_DIR": str(self.root / "python"), "UV_CACHE_DIR": str(self.root / "cache"),
               "UV_LINK_MODE": "copy"}
        py = str(self.python(engine))
        torch = TORCH if e["torch"] else []
        steps = [("Python", [uv, "venv", "--allow-existing", "--python", PY, str(d / ".venv")])]
        if torch:
            steps.append(("PyTorch (the largest part)", [uv, "pip", "install", "--python", py, *torch,
                                                          "--index-url", TORCH_INDEX]))
        steps.append((e["name"], [uv, "pip", "install", "--python", py, *e["pip"], *torch,
                                  "--extra-index-url", TORCH_INDEX, "--index-strategy", "unsafe-best-match"]))
        self.state.update(installing=engine, error="", step="")
        self._changed()
        try:
            with open(logf, "w", encoding="utf-8") as log_out:
                for title, cmd in steps:
                    self.state["step"] = title
                    self._changed()
                    log_out.write(f"$ {' '.join(cmd)}\n")
                    log_out.flush()
                    r = subprocess.run(cmd, stdout=log_out, stderr=subprocess.STDOUT, env=env, cwd=str(d),
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    if r.returncode:
                        raise RuntimeError(f"{title} could not be installed (see {logf})")
            (d / "installed.json").write_text(json.dumps({"engine": engine, "at": time.time()}), encoding="utf-8")
            log.info("voice engine %s installed", engine)
            if not self.cfg.get("engine"):
                self.cfg["engine"] = engine
                self.save()
            self.state.update(installing="", step="")
            self.start()
        except Exception as ex:      # noqa: BLE001 - shown on the page
            log.warning("voice engine %s: %s", engine, ex)
            self.state.update(installing="", step="", error=str(ex)[:300])
            self._changed()

    def remove(self, engine):
        if self.state.get("engine") == engine:
            self.stop()
        shutil.rmtree(self.env(engine), ignore_errors=True)
        if self.cfg.get("engine") == engine:
            self.cfg["engine"] = ""
            self.save()
        self._changed()

    # running -------------------------------------------------------------------------------------------------

    def start(self):
        """Start the chosen engine's worker and load its model (in the background)."""
        engine = self.cfg.get("engine") or ""
        self.stop()
        if not engine or not self.installed(engine):
            self.state.update(state="off", engine=engine)
            self._changed()
            return
        threading.Thread(target=self._start, args=(engine,), name="tts-start", daemon=True).start()

    def _start(self, engine):
        self.state.update(state="loading", engine=engine, error="")
        self._changed()
        # the models go to the user's usual caches (Hugging Face, Coqui): a cache of our own made the Hugging Face
        # library link files, which Windows refuses without developer mode (WinError 1314, 2026-11-21)
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1", "HF_HUB_DISABLE_SYMLINKS_WARNING": "1"}
        try:
            with self.lock:
                self.proc = subprocess.Popen([str(self.python(engine)), "-u", str(self.app / "tts_worker.py")],
                                             stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                             stderr=open(self.env(engine) / "worker.log", "w", encoding="utf-8"),
                                             env=env, text=True, encoding="utf-8",
                                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                r = self._ask({"op": "load", "engine": engine, "path": ENGINES[engine]["path"],
                               "device": "auto"})   # the worker's PyTorch decides
            if not r.get("ok"):
                raise RuntimeError(r.get("error") or "the engine did not load")
            self.speakers = r.get("speakers") or []
            self.state.update(state="ready", device=r.get("device") or "", vram_mb=r.get("vram_mb"), load_ms=r.get("ms"))
            log.info("voice engine %s ready on %s in %s ms", engine, r.get("device"), r.get("ms"))
        except Exception as ex:      # noqa: BLE001
            log.warning("voice engine %s: %s", engine, ex)
            self.state.update(state="error", error=str(ex)[:300])
            self.stop(keep_state=True)
        self._changed()

    def _ask(self, msg):
        p = self.proc
        if p is None or p.poll() is not None:
            raise RuntimeError("the voice engine is not running")
        p.stdin.write(json.dumps(msg) + "\n")
        p.stdin.flush()
        line = p.stdout.readline()
        if not line:
            raise RuntimeError("the voice engine stopped")
        return json.loads(line)

    def stop(self, keep_state=False):
        p, self.proc = self.proc, None
        if p is not None and p.poll() is None:
            try:
                p.stdin.write('{"op": "quit"}\n')
                p.stdin.flush()
                p.wait(5)
            except (OSError, subprocess.TimeoutExpired, ValueError):
                p.kill()
        if not keep_state:
            self.state.update(state="off")

    def ready(self):
        return self.state["state"] == "ready" and self.proc is not None

    def say(self, text, language, voice=None):
        """Text -> WAV bytes in the chosen (or given) voice."""
        engine = self.state["engine"]
        if not self.ready():
            raise RuntimeError("the voice engine is not ready")
        with self.lock:
            r = self._ask({"op": "say", "text": text[:2000], "language": language,
                           **self._resolve(voice or self.voice_for(language, engine), engine, language)})
        if not r.get("ok"):
            raise RuntimeError(r.get("error") or "no sound")
        self.state["last_ms"] = r.get("ms")
        return base64.b64decode(r["wav"])

    # what the page and the hub see ---------------------------------------------------------------------------

    def hardware(self):
        try:
            import aurora_stt
            return aurora_stt.hardware()
        except Exception:        # noqa: BLE001
            return {"cuda": False, "gpu": None, "vram_mb": None}

    def status(self, stt_on_gpu_mb=0, language=""):
        hw = self.hardware()
        total = hw.get("vram_mb") or 0
        free = max(0, total - stt_on_gpu_mb - 600) if hw.get("cuda") else 0
        engines = []
        for k, e in ENGINES.items():
            engines.append({"id": k, "name": e["name"], "license": e["license"], "license_url": e["license_url"],
                            "accept": e["accept"], "download": e["download"], "vram_mb": e["vram_mb"],
                            "default": e.get("default", False), "installed": self.installed(k),
                            "fits": bool(hw.get("cuda")) and free >= e["vram_mb"],
                            "languages": e["languages"], "own": e["own"]})
        engine = self.state.get("engine") or self.cfg.get("engine") or ""
        return {**self.state, "engines": engines, "gpu": hw.get("gpu"), "cuda": bool(hw.get("cuda")),
                "vram_mb": total, "free_mb": free,
                "cfg": {"engine": self.cfg.get("engine") or "", "voice": self.cfg.get("voice") or "",
                        "voices": dict(self.cfg.get("voices") or {}), "offer": self.cfg.get("offer", True)},
                "language": language, "preview_lang": self.pack()[1].get("preview_lang") or "tr",
                "chosen": {code: self.voice_for(code, engine) for code in
                           (ENGINES.get(engine) or {}).get("languages", [])} if engine else {},
                "voices": self.voices(engine) if engine else self.voices(),
                "default_voice": self.default_voice(engine, language) if engine else ""}

    def label(self):
        e = ENGINES.get(self.state.get("engine"), {})
        hw = self.hardware()
        where = (hw.get("gpu") or "GPU") if self.state.get("device") == "cuda" else "CPU"
        return f"{e.get('name', '')} · {where}"

    def service(self):
        """The ADP tool that offers this voice to Aurora (None when it is not ready or not offered)."""
        if not self.ready() or not self.cfg.get("offer", True):
            return None
        engine = self.state["engine"]
        voices = [{"id": v["id"], "name": v["name"], "gender": v.get("gender", ""), "lang": v.get("lang", "")}
                  for v in self.voices(engine)]
        return {"name": "tts_synthesize", "description": "Text to speech for Aurora: WAV audio.",
                "inputSchema": {"type": "object", "properties": {
                    "text": {"type": "string"}, "language": {"type": "string"}, "voice": {"type": "string"}},
                    "required": ["text"]},
                "risk": "low", "confirm": False,
                "_meta": {"aurora/service": "tts",
                          "aurora/tts": {"engine": engine, "device": self.state.get("device") or "",
                                         "label": self.label(), "voices": voices,
                                         "default": self.cfg.get("voice") or self.default_voice(engine, _language())}}}

    def _changed(self):
        if self.on_change:
            try:
                self.on_change()
            except Exception as e:     # noqa: BLE001
                log.debug("tts change: %s", e)
