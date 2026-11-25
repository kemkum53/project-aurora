"""OBS plugin: screen recording and the replay buffer, through obs-websocket 5 (built into OBS 28+)."""

import json
import logging
import os
import pathlib
import subprocess

from aurora_plugin import Plugin

p = Plugin("obs")
OBS_EXE = pathlib.Path(os.path.expanduser(p.settings.get("obs_exe") or
                                          r"C:\Program Files\obs-studio\bin\64bit\obs64.exe"))
OBS_CONFIG = pathlib.Path(os.environ["APPDATA"]) / "obs-studio" / "plugin_config" / "obs-websocket" / "config.json"
# obsws_python logs the OBS websocket password at INFO when it connects.
logging.getLogger("obsws_python").setLevel(logging.WARNING)


def obs_running():
    return "obs64.exe" in subprocess.run(["tasklist", "/fi", "imagename eq obs64.exe"], capture_output=True,
                                         text=True, creationflags=subprocess.CREATE_NO_WINDOW).stdout


def start_obs(flag):
    """Start OBS in the tray. A leftover run marker from a killed OBS makes OBS 32 ask
    about safe mode at start (and safe mode has no websocket); --disable-shutdown-check
    no longer exists, so clear the markers while no OBS runs."""
    for marker in (OBS_CONFIG.parents[2] / ".sentinel").glob("run_*"):
        marker.unlink(missing_ok=True)
    subprocess.Popen([str(OBS_EXE), flag, "--minimize-to-tray"], cwd=str(OBS_EXE.parent))


def obs_op(op):
    """op: record_start, record_stop, replay_start, replay_save, status."""
    if not obs_running():
        if op == "record_start":
            start_obs("--startrecording")
            return {"ok": True, "started_obs": True}
        if op in ("replay_start", "replay_save"):
            start_obs("--startreplaybuffer")
            return {"ok": True, "saved": False, "replay_started": True}
        return {"error": "OBS is not running"}
    import obsws_python as obsws
    cfg = json.loads(OBS_CONFIG.read_text(encoding="utf-8"))
    cl = obsws.ReqClient(host="127.0.0.1", port=cfg.get("server_port", 4455),
                         password=cfg.get("server_password", ""), timeout=5)
    try:
        if op == "record_start":
            cl.start_record()
        elif op == "record_stop":
            r = cl.stop_record()
            return {"ok": True, "file": getattr(r, "output_path", None)}
        elif op == "replay_start":
            cl.start_replay_buffer()
        elif op == "replay_save":
            if not cl.get_replay_buffer_status().output_active:
                cl.start_replay_buffer()
                return {"ok": True, "saved": False, "replay_started": True}
            cl.save_replay_buffer()
            return {"ok": True, "saved": True}
        status = cl.get_record_status()
        return {"ok": True, "recording": status.output_active, "duration": status.output_timecode}
    finally:
        cl.disconnect()


@p.tool("Screen recording with OBS on this PC: record_start, record_stop, replay_start (keep the last seconds), "
        "replay_save (save them), status. The camera's own event recording is not this.",
        {"op": {"type": "string", "enum": ["record_start", "record_stop", "replay_start", "replay_save", "status"]}},
        required=["op"])
def record(op):
    return obs_op(op)


if __name__ == "__main__":
    p.run()
