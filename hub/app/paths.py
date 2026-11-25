"""Where the hub keeps its files. Three places, each also settable on its own (STATE_DIR, TLS_DIR, MEMORY_ROOT):

    state/    settings, devices, plugins, the vault, models: everything the hub writes
    tls/      the HTTPS certificate and the vault's key (kept apart from state/, so a copy of state/ alone
              does not open the vault)
    memory/   the long-term memory notes (the memory service writes them)

In the Docker image they are the mounts /state, /tls and /memory. Installed without Docker they are under one
folder: $AURORA_DATA, else %ProgramData%\\Aurora\\hub on Windows, /var/lib/aurora for a system service on
Linux, ~/.local/share/aurora for a user. Nothing here may import the hub's other modules: config.py reads it
first.
"""

import os
import pathlib


def _root():
    """The folder of an install without Docker, or None in the Docker image (its fixed mounts)."""
    if os.environ.get("AURORA_DATA"):
        return pathlib.Path(os.environ["AURORA_DATA"])
    if pathlib.Path("/state").is_dir() and os.name != "nt":
        return None
    if os.name == "nt":
        return pathlib.Path(os.environ.get("PROGRAMDATA") or "C:/ProgramData") / "Aurora" / "hub"
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        return pathlib.Path("/var/lib/aurora")
    return pathlib.Path(os.environ.get("XDG_DATA_HOME") or pathlib.Path.home() / ".local" / "share") / "aurora"


ROOT = _root()
DOCKER = ROOT is None


def _dir(env, name):
    if os.environ.get(env):
        return pathlib.Path(os.environ[env])
    return pathlib.Path("/" + name) if DOCKER else ROOT / name


STATE = _dir("STATE_DIR", "state")
TLS = _dir("TLS_DIR", "tls")
MEMORY = _dir("MEMORY_ROOT", "memory")


def ffmpeg():
    """The ffmpeg program: the system's (Docker image, Linux), else the one the imageio-ffmpeg package brings
    (the Windows install, where ffmpeg is rarely on the PATH)."""
    import shutil
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError):
        return "ffmpeg"
