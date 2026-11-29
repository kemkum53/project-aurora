"""The demo hub's start (demo/docker-compose.yml): the setup a new hub would ask for is done here, then the normal
hub starts (main.py). Nothing in the hub's own code knows about the demo.

First start only (kept after that, so what you change in Settings stays):
    /state/aurora.json          Aurora, English, the user Alex, the demo key, no speech, voice or web search
    /state/home_layouts.json    a home screen with the demo home's widgets
    /state/schedules.json       a morning summary at 07:30
    /memory/basic-memory/       a few notes about Alex (made up)
Every start:
    /state/plugins/demohome     the virtual home plugin (demo/plugins/demohome, with the mail plugin's guard.py)
    the model                   LLM_URL, LLM_API_KEY, LLM_MODEL from demo/.env, when they are set there
"""

import json
import os
import pathlib
import shutil
import sys
import time

STATE = pathlib.Path(os.environ.get("STATE_DIR") or "/state")
MEMORY = pathlib.Path(os.environ.get("MEMORY_ROOT") or "/memory") / "basic-memory"
DEMO = pathlib.Path(__file__).resolve().parent
KEY = (os.environ.get("DEMO_KEY") or "aurora-demo").strip()
PORT = os.environ.get("DEMO_PORT") or "8090"


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def settings():
    path = STATE / "aurora.json"
    first = not path.exists()
    data = {}
    if not first:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            data = {}
    if first:
        data.update({
            "assistant_name": "Aurora", "user_name": "Alex", "language": "en", "setup_done": True,
            "hub_token": KEY, "presence": "off",
            # no speech recognition, voice or web search in the demo: text chat only, nothing to download
            "use_stt": False, "use_tts": False, "use_search": False, "use_memory": True,
            "memory_url": os.environ.get("MEMORY_URL") or "http://memory:8000/mcp",
        })
    url, key, model = (os.environ.get(k, "").strip() for k in ("LLM_URL", "LLM_API_KEY", "LLM_MODEL"))
    if url:
        data["llm_url"] = url.rstrip("/")
    if model:
        data["llm_model"] = model
    if key:
        data["llm_key"] = key
    elif url and model and not data.get("llm_key"):
        data["llm_key"] = "no-key"      # a local model (Ollama) needs none, the hub wants one set
    write_json(path, data)
    return data


def plugin():
    dest = STATE / "plugins" / "demohome"
    dest.mkdir(parents=True, exist_ok=True)
    for f in (DEMO / "plugins" / "demohome").iterdir():
        if f.is_file():
            shutil.copy2(f, dest / f.name)
    guard = DEMO / "guard.py"           # the mail plugin's analyst (store/hub/mail/guard.py)
    if guard.is_file():
        shutil.copy2(guard, dest / "guard.py")
    path = STATE / "plugins.json"
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    if "demohome" not in state:         # switched on once; switching it off in Settings stays
        state["demohome"] = {"enabled": True}
        write_json(path, state)


def home_screen():
    path = STATE / "home_layouts.json"
    if path.exists():
        return
    w = lambda i, kind, size, x, y, panel=None: {"id": i, "widget": kind, "size": size, "x": x, "y": y,  # noqa: E731
                                                  **({"panel": f"plugin:demohome:{panel}"} if panel else {})}
    layout = {"grid": "8x5", "theme": "aurora", "items": [
        w("clock", "clock", "s", 0, 0), w("lights", "panel", "m", 2, 0, "lights"), w("music", "panel", "s", 6, 0, "music"),
        w("today", "today", "s", 0, 2), w("agenda", "panel", "m", 2, 2, "agenda"), w("climate", "panel", "s", 6, 2, "climate"),
        w("parcels", "panel", "w", 0, 4, "parcels"), w("jobs", "jobs", "w", 4, 4)]}
    write_json(path, {"default": layout})


def schedules():
    path = STATE / "schedules.json"
    if path.exists():
        return
    write_json(path, [{
        "id": "demo0730", "title": "Morning summary", "enabled": True, "created": time.time(),
        "last_run": time.time(),        # not at once: the first one is tomorrow at 07:30
        "when": {"daily": "07:30"},
        "do": "Morning summary for Alex: today's calendar, parcels arriving today, important mail since yesterday "
              "(not the suspicious ones) and the heating. Short and warm, four sentences at most."}])


def memory():
    mark = STATE / "demo-memory-seeded"
    if mark.exists():
        return
    src = DEMO / "seed" / "memory"
    for f in src.rglob("*.md"):
        dest = MEMORY / f.relative_to(src)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists():
            shutil.copy2(f, dest)
    # the memory service runs as its own user and writes these notes too
    for d in [MEMORY, *[p for p in MEMORY.rglob("*") if p.is_dir()]]:
        os.chmod(d, 0o777)
    for f in MEMORY.rglob("*.md"):
        os.chmod(f, 0o666)
    mark.write_text(time.strftime("%Y-%m-%d %H:%M\n"), encoding="utf-8")


def main():
    data = settings()
    plugin()
    home_screen()
    schedules()
    try:
        memory()
    except OSError as e:
        print(f"demo: memory notes not seeded: {e}", file=sys.stderr, flush=True)
    model = data.get("llm_model") if data.get("llm_url") and data.get("llm_key") else None
    print("\n".join([
        "",
        "  Aurora demo (a made-up home; no devices needed)",
        f"  Open  http://localhost:{PORT}/aurora?k={data.get('hub_token') or KEY}",
        f"  Settings: http://localhost:{PORT}/settings  (the same key; demo only, the port is on this computer only)",
        f"  Model: {model}" if model else "  Model: none yet. Put LLM_URL, LLM_API_KEY and LLM_MODEL in demo/.env and start "
                                          "again, or set it in Settings > Assistant.",
        ""]), file=sys.stderr, flush=True)
    os.chdir("/app")
    os.execv(sys.executable, [sys.executable, "main.py"])


if __name__ == "__main__":
    main()
