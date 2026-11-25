"""The first-run wizard's helpers (the PC page's Setup): find Aurora on the network, list the sound devices,
play a test sound.

Aurora answers GET /hello on its web port without a key: {"app": "aurora-hub", "name": ...}: 8443 (one port for
HTTPS and plain HTTP since 2026-11-24), or 8090 on an older hub or one without a certificate. The search asks
aurora.local first, then every address of this PC's /24 networks (64 at a time, 0.4 s each: about 2 s).
"""

import concurrent.futures
import ipaddress
import json
import logging
import socket
import urllib.request

log = logging.getLogger("setup")
HUB_PORTS = (8443, 8090)
HUB_PORT = HUB_PORTS[0]
TIMEOUT = 0.4


def _hello(host):
    for port in HUB_PORTS:
        try:
            with urllib.request.urlopen(f"http://{host}:{port}/hello", timeout=TIMEOUT) as r:
                d = json.load(r)
            if d.get("app") == "aurora-hub":
                return {"addr": host, "name": d.get("name") or "Aurora", "setup": bool(d.get("setup")), "port": port}
        except (OSError, ValueError):
            continue
    return None


def _networks():
    """This PC's IPv4 /24 networks (the one toward the internet first)."""
    addrs = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            addrs.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        addrs += [i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except OSError:
        pass
    nets = []
    for a in addrs:
        ip = ipaddress.ip_address(a)
        if ip.is_private and not ip.is_loopback and not a.startswith("169.254."):
            net = ipaddress.ip_network(f"{a}/24", strict=False)
            if net not in nets:
                nets.append(net)
    return nets[:3]


def _by_name():
    try:
        return _hello(socket.gethostbyname("aurora.local"))
    except OSError:
        return None


def find_hubs():
    """[{"addr", "name", "setup"}]: every Aurora this PC can see. The name lookup (slow when nothing answers it)
    runs next to the scan."""
    found = {}
    with concurrent.futures.ThreadPoolExecutor(128) as pool:
        named = pool.submit(_by_name)
        # The network toward the internet first; the virtual ones (WSL, Hyper-V) only when nothing answered there.
        for net in _networks():
            for hit in pool.map(_hello, [str(h) for h in net.hosts()]):
                if hit:
                    found.setdefault(hit["addr"], hit)
            if found:
                break
        try:
            hit = named.result(timeout=1.5)
            if hit:
                found.setdefault(hit["addr"], hit)
        except concurrent.futures.TimeoutError:
            pass
    log.info("hub search: %s", ", ".join(f"{h['name']} {h['addr']}" for h in found.values()) or "none")
    return list(found.values())


def audio_devices():
    """{"inputs": [names], "outputs": [names], "default_in", "default_out"}: Windows' own devices (WASAPI names,
    each once)."""
    try:
        import sounddevice as sd
    except ImportError:
        return {"inputs": [], "outputs": [], "default_in": None, "default_out": None}
    devs = sd.query_devices()
    apis = sd.query_hostapis()
    wasapi = next((i for i, a in enumerate(apis) if "WASAPI" in a["name"]), None)

    def names(kind):
        out = []
        for d in devs:
            if d[f"max_{kind}_channels"] > 0 and (wasapi is None or d["hostapi"] == wasapi) and d["name"] not in out:
                out.append(d["name"])
        return out
    ins, outs = names("input"), names("output")

    def full(i, among):
        # The default device comes with its short (MME) name: "Microphone (2- SteelSeries Arct".
        if i is None or i < 0:
            return None
        short = devs[i]["name"]
        return next((n for n in among if n.startswith(short)), short)
    try:
        di, do = sd.default.device
        default_in, default_out = full(di, ins), full(do, outs)
    except Exception:       # noqa: BLE001
        default_in = default_out = None
    return {"inputs": ins, "outputs": outs, "default_in": default_in, "default_out": default_out}


def test_sound():
    """A short rising chime on the default speaker."""
    import io
    import math
    import struct
    import wave
    import winsound
    rate, buf = 22050, io.BytesIO()
    frames = bytearray()
    for f, dur in ((660, 0.12), (880, 0.12), (1320, 0.22)):
        n = int(rate * dur)
        for i in range(n):
            env = min(1.0, i / 400, (n - i) / 800)
            frames += struct.pack("<h", int(9000 * env * math.sin(2 * math.pi * f * i / rate)))
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    winsound.PlaySound(buf.getvalue(), winsound.SND_MEMORY)
    return {"ok": True}
