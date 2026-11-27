"""This PC's widgets for Aurora's home screen (docs/SCREEN.md, the plugin kit's p.widget): how the PC is doing (CPU,
memory, graphics card, disk) and what is playing (any app that tells Windows: Spotify, a browser's YouTube, the media
player), with its buttons. The hub may run elsewhere (a Pi): these let any screen show this PC. The user adds them
from the home screen's gallery; they carry this PC's name. Sent only when something changed."""

import asyncio
import base64
import ctypes
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from collections import deque

import lang

log = logging.getLogger("widgets")

STATUS_ID, MEDIA_ID = "status", "media"
STATUS_EVERY_S = 5           # the PC's numbers this often
MEDIA_EVERY_S = 2            # what is playing this often (sent only when it changed, its position at most every 10 s)
HISTORY = 36                 # the CPU chart: the last 3 minutes
_cpu_hist = deque(maxlen=HISTORY)


# ---------------------------------------------------------------------------------------------- the PC's numbers

class _FILETIME(ctypes.Structure):
    _fields_ = [("lo", ctypes.c_uint32), ("hi", ctypes.c_uint32)]


class _MEMSTAT(ctypes.Structure):
    _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32), ("total", ctypes.c_uint64),
                ("avail", ctypes.c_uint64), ("pagetotal", ctypes.c_uint64), ("pageavail", ctypes.c_uint64),
                ("virttotal", ctypes.c_uint64), ("virtavail", ctypes.c_uint64), ("extavail", ctypes.c_uint64)]


_last_times = None


def cpu_percent():
    """Busy share of all cores since the last call (GetSystemTimes)."""
    global _last_times
    idle, kernel, user = _FILETIME(), _FILETIME(), _FILETIME()
    if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
        return None
    now = [(t.hi << 32) | t.lo for t in (idle, kernel, user)]
    last, _last_times = _last_times, now
    if not last:
        return None
    d_idle, d_kernel, d_user = (a - b for a, b in zip(now, last))
    total = d_kernel + d_user                      # kernel time includes idle time
    return round(100 * (total - d_idle) / total) if total > 0 else None


def memory():
    """(used %, used GB, total GB)."""
    m = _MEMSTAT()
    m.length = ctypes.sizeof(_MEMSTAT)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
        return None
    gb = 1024 ** 3
    return m.load, (m.total - m.avail) / gb, m.total / gb


def disk():
    """(used %, free GB) of the system drive."""
    try:
        u = shutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\")
    except OSError:
        return None
    return round(100 * u.used / u.total), u.free / 1024 ** 3


_nvsmi = shutil.which("nvidia-smi")


def gpu():
    """(busy %, temperature °C, memory used %) of the first NVIDIA card, or None (no NVIDIA, no driver tool)."""
    if not _nvsmi:
        return None
    try:
        out = subprocess.run([_nvsmi, "--query-gpu=utilization.gpu,temperature.gpu,memory.used,memory.total",
                              "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        busy, temp, used, total = (float(x) for x in out.splitlines()[0].split(","))
        return round(busy), round(temp), round(100 * used / total) if total else 0
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


def _tone(pct, warn=80, bad=92):
    return "bad" if pct >= bad else "warn" if pct >= warn else None


def status_panel():
    cpu = cpu_percent()
    if cpu is not None:
        _cpu_hist.append(cpu)
    tiles, parts = [], []
    if cpu is not None:
        parts.append({"id": "cpu", "label": lang.t("Processor"), "block": 0, "item": len(tiles)})
        tiles.append({"icon": "chip", "label": lang.t("Processor"), "value": f"%{cpu}", "tone": _tone(cpu, 85, 97)})
    m = memory()
    if m:
        parts.append({"id": "memory", "label": lang.t("Memory"), "block": 0, "item": len(tiles)})
        tiles.append({"icon": "memory", "label": lang.t("Memory"), "value": f"%{m[0]}", "tone": _tone(m[0], 85, 94)})
    g = gpu()
    if g:
        parts.append({"id": "gpu", "label": lang.t("Graphics"), "block": 0, "item": len(tiles)})
        tiles.append({"icon": "pc", "label": lang.t("Graphics"), "value": f"%{g[0]} · {g[1]}°",
                      "tone": "bad" if g[1] >= 87 else "warn" if g[1] >= 80 else None})
    d = disk()
    if d:
        parts.append({"id": "disk", "label": lang.t("Disk"), "block": 0, "item": len(tiles)})
        tiles.append({"icon": "disk", "label": lang.t("Disk"), "value": lang.t("{n} GB free", n=round(d[1])),
                      "tone": _tone(d[0], 90, 96)})
    blocks = [{"tiles": tiles}]
    if len(_cpu_hist) >= 3:
        blocks.append({"chart": {"kind": "line", "values": list(_cpu_hist), "unit": "%"}})
        parts.append({"id": "chart", "label": lang.t("Processor chart"), "block": 1})
    # every size but the smallest ones has the chart under the tiles; the user hides what they do not want
    both = [0, 1] if len(blocks) > 1 else [0]
    return {"id": STATUS_ID, "title": lang.t("PC status"), "icon": "pc", "widget": True, "blocks": blocks,
            "sizes": {"xs": [0], "s": [0], "w": [0], "m": both, "l": both, "xl": both}, "parts": parts}


# ---------------------------------------------------------------------------------------------- what is playing

def _media_now():
    """{title, artist, app, playing, pos, end, thumb (JPEG/PNG bytes or None)} of Windows' current media session, or
    None. Windows' media controls (GlobalSystemMediaTransportControls), the same the volume flyout shows."""
    from winsdk.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager
    from winsdk.windows.storage.streams import Buffer, InputStreamOptions

    async def read():
        mgr = await Manager.request_async()
        s = mgr.get_current_session()
        if s is None:
            return None
        props = await s.try_get_media_properties_async()
        info, tl = s.get_playback_info(), s.get_timeline_properties()
        thumb = None
        if props.thumbnail is not None:
            try:
                stream = await props.thumbnail.open_read_async()
                size = min(int(stream.size), 600_000)
                buf = Buffer(size)
                await stream.read_async(buf, size, InputStreamOptions.READ_AHEAD)
                thumb = bytes(memoryview(buf))[:buf.length]
            except Exception:  # noqa: BLE001 - an app without a picture
                thumb = None
        return {"title": props.title or "", "artist": props.artist or props.album_title or "",
                "app": _app_name(str(s.source_app_user_model_id or "")),
                "playing": int(info.playback_status) == 4,
                "pos": tl.position.total_seconds() if hasattr(tl.position, "total_seconds") else 0,
                "end": tl.end_time.total_seconds() if hasattr(tl.end_time, "total_seconds") else 0,
                "thumb": thumb}
    return asyncio.run(read())


def _app_name(aumid):
    """"Spotify.exe" -> Spotify, "Microsoft.ZuneMusic_8wekyb3d8bbwe!Microsoft.ZuneMusic" -> ZuneMusic; a browser's
    hash ("F0DC299D809B9700") -> nothing."""
    name = aumid.split("!")[-1].removesuffix(".exe").split(".")[-1]
    return "" if re.fullmatch(r"[0-9A-Fa-f]{12,}", name) else name[:24]


def _small(data, side=360):
    """An album cover at most side pixels, as JPEG (a 4K cover is megabytes)."""
    try:
        import io
        from PIL import Image
        im = Image.open(io.BytesIO(data)).convert("RGB")
        im.thumbnail((side, side))
        out = io.BytesIO()
        im.save(out, "JPEG", quality=78)
        return out.getvalue()
    except Exception:  # noqa: BLE001
        return data


def media_control(button):
    """A button on the widget: prev / play / next."""
    from winsdk.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager

    async def go():
        s = (await Manager.request_async()).get_current_session()
        if s is None:
            return False
        if button == "prev":
            return await s.try_skip_previous_async()
        if button == "next":
            return await s.try_skip_next_async()
        return await s.try_toggle_play_pause_async()
    return asyncio.run(go())


def _mmss(s):
    s = max(0, int(s))
    return f"{s // 60}:{s % 60:02d}"


def media_panel(now):
    if not now or not now.get("title"):
        blocks = [{"text": lang.t("Nothing is playing")}]
        return {"id": MEDIA_ID, "title": lang.t("Now playing"), "icon": "music", "widget": True, "blocks": blocks,
                "sizes": {k: [0] for k in ("xs", "s", "w", "m", "l", "xl")}}
    sub = " · ".join(x for x in (now["artist"], now["app"]) if x)
    # the title at its normal size and cut: a video's long title in big type pushed the buttons out of a small tile
    title = now["title"] if len(now["title"]) <= 70 else now["title"][:69] + "…"
    blocks = [{"text": title}, {"text": {"value": sub or " ", "size": "small"}}]
    if now["end"] > 1:
        blocks.append({"progress": {"value": min(1, now["pos"] / now["end"]),
                                    "label": f"{_mmss(now['pos'])} / {_mmss(now['end'])}"}})
    else:
        blocks.append({"text": {"value": lang.t("Playing") if now["playing"] else lang.t("Paused"), "size": "small"}})
    blocks.append({"buttons": [{"id": "prev", "label": "⏮"},
                               {"id": "play", "label": "⏸" if now["playing"] else "▶"},
                               {"id": "next", "label": "⏭"}]})
    if now.get("thumb"):
        blocks.append({"image": {"src": "data:image/jpeg;base64," + base64.b64encode(_small(now["thumb"])).decode(),
                                 "alt": now["title"]}})
    n = len(blocks)
    pic = [n - 1] if now.get("thumb") else []
    parts = [{"id": "title", "label": lang.t("Title"), "block": 0}, {"id": "artist", "label": lang.t("Artist and app"), "block": 1},
             {"id": "progress", "label": lang.t("Progress"), "block": 2}, {"id": "buttons", "label": lang.t("Buttons"), "block": 3}]
    if pic:
        parts.append({"id": "cover", "label": lang.t("Cover"), "block": n - 1})
    return {"id": MEDIA_ID, "title": lang.t("Now playing"), "icon": "music", "widget": True, "blocks": blocks,
            "sizes": {"xs": [0, 3], "s": [0, 1, 3], "w": pic + [0, 3], "m": [0, 1, 2, 3],
                      "l": pic + [0, 1, 2, 3], "xl": pic + [0, 1, 2, 3]}, "parts": parts}


# ---------------------------------------------------------------------------------------------- the loop

def start(p):
    """Keep both widgets on Aurora's screen while the PC is connected (a panel the hub does not have yet is sent
    again: the hub forgets a device's panels when it goes)."""
    @p.on_action
    def _pressed(panel_id, button, label):
        if panel_id.endswith(MEDIA_ID) and button in ("prev", "play", "next"):
            try:
                media_control(button)
            except Exception:  # noqa: BLE001
                log.exception("media button")
            _wake.set()

    _wake = threading.Event()

    def loop():
        sent = {}
        last_status, last_pos = 0.0, 0.0
        while True:
            now = time.time()
            try:
                if now - last_status >= STATUS_EVERY_S:
                    last_status = now
                    _send(p, status_panel(), sent, force=False)
                m = None
                try:
                    m = _media_now()
                except Exception:  # noqa: BLE001 - no media API on this Windows, an app's odd session
                    m = None
                key = (m or {}).get("title"), (m or {}).get("artist"), (m or {}).get("playing"), bool((m or {}).get("thumb"))
                moved = m and m.get("end", 0) > 1 and now - last_pos >= 10
                # and once a minute anyway: the hub forgets a device's panels when it reconnects
                if key != sent.get("media_key") or moved or now - last_pos >= 60:
                    sent["media_key"] = key
                    last_pos = now
                    _send(p, media_panel(m), sent, force=True)
            except Exception:  # noqa: BLE001 - never let the widgets stop the plugin
                log.exception("widgets")
            _wake.wait(MEDIA_EVERY_S)
            _wake.clear()

    threading.Thread(target=loop, name="widgets", daemon=True).start()


def _send(p, panel, sent, force):
    import json
    body = json.dumps(panel["blocks"], sort_keys=True)
    if not force and sent.get(panel["id"]) == body:
        return
    try:
        r = p.show(panel)
        if r.get("ok"):
            sent[panel["id"]] = body
    except RuntimeError:
        sent.pop(panel["id"], None)          # not connected now: sent again once it is
