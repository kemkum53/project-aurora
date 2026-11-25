"""Arms: devices with Aurora software that lend the brain their tools (a PC running Aurora PC, a
camera running the Aurora camera arm, anything that follows the same protocol).

Pairing, so nothing joins without the user:
- the hub scans the local network (GET http://<ip>:<port>/hello on the arm ports) and lists what
  answers; "Add" sends the arm a pairing request (POST /pair with the hub's address and a key made
  for that arm), and the arm joins once the user approves it on the arm's own screen;
- or the arm asks first (POST /api/arms/request from its screen) and the user approves it on the
  hub's screen, which then sends the same pairing request, already approved.

A paired arm reports every 20 s (/api/hub/seen with its key, kind, MCP path and MAC) and becomes an
MCP server named after its id ("pc", "laptop", "camera"). The last tool list is kept on disk, so a PC
that is off still has its tools: calling one wakes it (Wake-on-LAN, one packet however many requests
ask) and waits a little. A PC that takes longer keeps the request: it runs by itself, and its answer is
announced, once the PC is up. Windows that answers on the network while Aurora PC does not is at the
sign-in screen (Aurora PC starts after sign-in).
"""

import concurrent.futures
import ipaddress
import json
import logging
import os
import re
import secrets
import socket
import threading
import time
import urllib.request

import mcphost

log = logging.getLogger("arms")
WAKE_S = 120               # devices__wake: how long the background wait for a PC lasts
CALL_WAIT_S = 20           # a tool call on a PC that is off: how long it waits before the request is kept
RESEND_S = 90              # one magic packet per PC in this window (five requests sent five, 2026-11-15)
KEEP_S = 600               # a kept request is dropped when the PC is not up by then
ARM_PORTS = tuple(int(p) for p in os.environ.get("AURORA_ARM_PORTS", "8790,8091").split(","))  # PC, camera
ARM_ID = re.compile(r"^[a-z][a-z0-9]*$")


class ArmServer(mcphost.HttpServer):
    def __init__(self, registry, sid):
        self.registry, self.sid = registry, sid
        info = registry.info[sid]
        super().__init__(f"http://{info['addr']}:{info['port']}{info.get('mcp') or '/mcp'}",
                         {"Authorization": f"Bearer {info['token']}"})      # its own key, never the hub's

    def request(self, method, params=None, timeout=30):
        reg = self.registry
        if not reg.online(self.sid):
            if method == "tools/list":
                return {"tools": reg.info[self.sid].get("tools") or []}
            if method != "tools/call":
                raise mcphost.MCPError(f"{self.sid} is off")
            err = reg.wake(self.sid, CALL_WAIT_S)
            if err:
                kept = reg.hub.keep_for(self.sid) if hasattr(reg.hub, "keep_for") else False
                raise mcphost.MCPError(err + (". The user's request is kept: it runs by itself when the PC is up and "
                                              "its answer is announced. Tell the user that in one short sentence and "
                                              "do not call this PC's tools again now." if kept else ""))
        r = super().request(method, params, timeout)
        if method == "tools/list" and r is not None:
            reg.remember_tools(self.sid, r.get("tools") or [])
        return r


def _get_json(url, timeout=1.0, body=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def local_ip():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]


# The old HTTP pairing (a key sent to whatever answered /hello, no code to compare) is retired: devices pair over
# ADP from their own page, with a code the user compares (docs/adp-v1.md).
RETIRED = "devices pair over ADP now: start the pairing on the device's own page"


class Registry:
    def __init__(self, hub, path, token, hub_url=None):
        self.hub, self.path, self.token = hub, path, token
        self.hub_url = hub_url
        self.lock = threading.Lock()
        try:
            self.info = json.loads(open(path, encoding="utf-8").read())
        except (OSError, ValueError):
            self.info = {}
        self.requests = {}          # arms that asked to join from their own screen: id -> info
        self.waking = {}            # sid -> monotonic time the last magic packet went out
        self._windows = {}          # sid -> (monotonic time, Windows answers on the network)
        self.found = []             # last scan
        for sid in list(self.info):
            self._attach(sid)

    # state ----------------------------------------------------------------------------------

    def _save(self):
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.info, f, ensure_ascii=False)
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)
        except OSError as e:
            log.warning("arms not saved: %s", e)

    def _attach(self, sid):
        if self.info.get(sid, {}).get("adp"):
            return                  # an ADP device: adpbridge serves its tools
        if not self.info.get(sid, {}).get("token"):
            return                  # an old HTTP arm without a key of its own: never called with the hub's key
        mcphost.host().add(sid, ArmServer(self, sid), {"expose": "always", "context": True, "arm": True,
                                                       "pc": self.kind(sid) == "pc"})

        def prefetch():
            try:
                mcphost.host().list_tools(sid)      # the screen shows the tools at once
            except mcphost.MCPError as e:
                log.info("%s tools not listed yet: %s", sid, e)
        if self.info.get(sid, {}).get("seen"):
            threading.Thread(target=prefetch, daemon=True).start()

    def kind(self, sid):
        return self.info.get(sid, {}).get("kind", "pc")

    def ids(self, kind=None):
        return [sid for sid, i in self.info.items() if kind is None or i.get("kind", "pc") == kind]

    def primary(self, kind="pc"):
        """The device of this kind marked main on its own side, else the first; None when there is none."""
        same = self.ids(kind)
        return next((sid for sid in same if self.info[sid].get("primary")), same[0] if same else None)

    def addrs(self):
        return {i["addr"] for i in self.info.values() if i.get("addr")}

    def online(self, sid, within_s=60):
        return self.hub.online(sid, within_s)

    # heartbeats -----------------------------------------------------------------------------

    def seen(self, sid, addr, body, token=None):
        """A heartbeat from a paired arm. token: the key it used: the hub calls the arm with that same key
        (a pairing that was sent but never approved left the hub calling with the unused new key and every
        camera tool failed with 401, 2026-11-14)."""
        new = {"addr": addr, "port": int(body.get("port") or 8790), "mcp": body.get("mcp") or "/mcp",
               "mac": body.get("mac"), "name": body.get("name") or sid, "primary": bool(body.get("primary")),
               "kind": body.get("kind") or "pc",
               # bumped by the arm when its tools change (a plugin or capability switched): re-list them now
               "tools_rev": body.get("tools_rev")}
        with self.lock:
            old = self.info.get(sid, {})
            changed = any(old.get(k) != v for k, v in new.items() if k != "mac" or v)
            self.info[sid] = {**old, **{k: v for k, v in new.items() if v is not None}, "seen": time.time()}
            if token is not None:
                used = None if (self.token and secrets.compare_digest(token, self.token)) else token
                if used and used == old.get("pending_token"):
                    self.info[sid].pop("pending_token", None)
                if self.info[sid].get("token") != used:
                    self.info[sid]["token"] = used
                    changed = True
            caps = body.get("caps") or {}
            # The device's microphone and speaker (its own switches); shown and changed on its card.
            audio = {**(caps.get("audio") or {}), "voice": bool(caps.get("voice"))} if "audio" in caps else None
            if audio is not None and self.info[sid].get("audio") != audio:
                self.info[sid]["audio"] = audio
                self._save()
            # Wake-on-LAN: the PC's own switch (Aurora PC > Connection > Remote wake) and its readiness.
            if "wake" in caps and self.info[sid].get("wake") != caps["wake"]:
                self.info[sid]["wake"] = caps["wake"]
                self._save()
            plugins = [p.get("id") for p in caps.get("plugins") or []]
            if plugins != old.get("plugins"):
                self.info[sid]["plugins"] = plugins
                changed = True
            if changed:
                self._save()
        if changed:
            log.info("%s %s (%s) at %s:%s, plugins: %s", new["kind"], sid, new["name"], addr, new["port"],
                     ", ".join(plugins))
            self._attach(sid)

    def adp_update(self, sid, fields):
        """An ADP device (Aurora PC on ADP) as an arm: its name, MAC, address, Wake-on-LAN switch, plugins and
        tools come from its manifest and state events instead of a heartbeat."""
        with self.lock:
            old = self.info.get(sid, {})
            new = {**old, **fields, "adp": True, "kind": fields.get("kind") or old.get("kind") or "pc",
                   "seen": time.time()}
            if new != old:
                self.info[sid] = new
                self._save()

    def adp_forget(self, sid):
        with self.lock:
            if self.info.pop(sid, None) is not None:
                self._save()

    def remember_tools(self, sid, tools):
        with self.lock:
            if sid in self.info and self.info[sid].get("tools") != tools:
                self.info[sid]["tools"] = tools
                self._save()

    # finding and pairing --------------------------------------------------------------------

    def scan(self):
        """Aurora arms on the local network (the hub's /24), paired or not. About 1-2 s."""
        try:
            net = ipaddress.ip_network(f"{local_ip()}/24", strict=False)
        except OSError as e:
            log.warning("scan: no network (%s)", e)
            return []

        def probe(target):
            ip, port = target
            try:
                with socket.create_connection((str(ip), port), timeout=0.35):
                    pass
                hello = _get_json(f"http://{ip}:{port}/hello", 1.5)
            except (OSError, ValueError):
                return None
            if not str(hello.get("app", "")).startswith("aurora-"):
                return None
            # Paired by id: a camera on the hub's own machine reports from 127.0.0.1, the scan finds it at the
            # LAN address, and it showed as not connected (2026-11-14).
            known = self.info.get(hello.get("id"), {})
            return {**hello, "addr": str(ip), "port": port,
                    "paired": bool(known.get("seen")) and int(known.get("port") or 0) == port}
        targets = [(ip, port) for ip in net.hosts() for port in ARM_PORTS]
        with concurrent.futures.ThreadPoolExecutor(64) as pool:
            found = [f for f in pool.map(probe, targets) if f]
        self.found = found
        log.info("scan: %d aurora arm(s) on %s", len(found), net)
        return found

    def pair(self, addr, port, approved=False):
        """Ask an arm to join this hub; it joins when its user approves (or at once when it asked)."""
        raise ValueError(RETIRED)
        hello = _get_json(f"http://{addr}:{port}/hello", 3)
        sid = re.sub(r"[^a-z0-9]", "", str(hello.get("id") or "").lower())
        if not ARM_ID.match(sid):
            raise ValueError("the device has no valid id")
        token = self.info.get(sid, {}).get("pending_token") or secrets.token_urlsafe(32)
        with self.lock:
            # The new key waits until the arm uses it (it may never be approved on the device).
            entry = self.info.setdefault(sid, {})
            entry.update(pending_token=token, port=port, name=entry.get("name") or hello.get("name") or sid,
                         kind=hello.get("kind") or "pc")
            entry.setdefault("addr", addr)
            self._save()
        r = _get_json(f"http://{addr}:{port}/pair", 5, {
            "hub_url": self.hub_url, "hub_name": self.hub.name() if hasattr(self.hub, "name") else "Aurora",
            "token": token, "approved": approved, "request_id": self.requests.get(sid, {}).get("request_id")})
        self.requests.pop(sid, None)
        log.info("pairing request sent to %s at %s:%s: %s", sid, addr, port, r.get("state"))
        return {"id": sid, "state": r.get("state", "waiting")}

    def request(self, addr, body):
        """An arm asks to join from its own screen: listed on the hub's screen until approved."""
        raise ValueError(RETIRED)
        sid = re.sub(r"[^a-z0-9]", "", str(body.get("id") or "").lower())
        if not ARM_ID.match(sid):
            raise ValueError("invalid id")
        self.requests[sid] = {"id": sid, "addr": addr, "port": int(body.get("port") or 8790),
                              "name": body.get("name") or sid, "kind": body.get("kind") or "pc",
                              "request_id": body.get("request_id"), "at": time.time()}
        log.info("%s at %s asks to join", sid, addr)
        return {"state": "waiting"}

    def remove(self, sid):
        with self.lock:
            gone = self.info.pop(sid, None)
            self._save()
        if gone:
            mcphost.host().remove(sid)
            log.info("arm %s removed", sid)
        return bool(gone)

    def can_wake(self, sid):
        """Wake-on-LAN allowed: the PC's switch is on (a PC that never reported it: allowed) and its MAC is known."""
        info = self.info.get(sid, {})
        return bool(info.get("mac")) and (info.get("wake") or {}).get("on", True) is not False

    def wake_later(self, sid):
        """Send the magic packet and wait for the PC in the background: the spoken answer comes at once."""
        threading.Thread(target=self.wake, args=(sid,), name=f"wake-{sid}", daemon=True).start()

    def can_speak(self, sid):
        """False for a device whose user switched its speaker off (announcements go elsewhere)."""
        return (self.info.get(sid, {}).get("audio") or {}).get("speaker", True) is not False

    def set_capability(self, sid, cid, on):
        """Switch a capability on the device itself (its microphone, speaker, ...)."""
        info = self.info.get(sid)
        if not info:
            raise ValueError("no such device")
        if info.get("adp"):
            # Aurora PC's capabilities are its own settings (ADP §7.5): through its channel.
            import adpbridge
            r = adpbridge.BRIDGE.configure(sid, {cid: bool(on)}) if adpbridge.BRIDGE else {"error": "ADP is off"}
            return {"ok": True} if r.get("ok") else r
        if not info.get("token"):
            raise ValueError("this device has no key of its own: pair it again over ADP")
        r = _get_json(f"http://{info['addr']}:{info['port']}/remote/capability", 10, {"id": cid, "on": bool(on)},
                      info["token"])
        if r.get("ok") and cid in ("mic", "speaker"):
            with self.lock:
                info.setdefault("audio", {})[cid] = bool(on)
                self._save()
        return r

    # waking ---------------------------------------------------------------------------------

    def wake(self, sid, wait_s=WAKE_S):
        """None when the arm is up, else why not. The magic packet goes out once per RESEND_S, however many
        requests ask; each waits up to wait_s."""
        if self.online(sid, 10):
            return None
        if getattr(self.hub._ctx, "no_wake", False):
            return f"{sid} is off (not woken for a routine)"
        info = self.info.get(sid, {})
        name = info.get("name") or sid
        if (info.get("wake") or {}).get("on", True) is False:
            return f"{name} is off and remote power-on is switched off on it"
        mac = (info.get("mac") or "").replace("-", "").replace(":", "")
        if len(mac) != 12:
            return f"{sid} is off and its MAC address is unknown"
        if self.windows_up(sid):
            return self.signin_note(sid)
        with self.lock:
            send = time.monotonic() - self.waking.get(sid, -RESEND_S) >= RESEND_S
            if send:
                self.waking[sid] = time.monotonic()
        if send:
            packet = bytes([0xFF]) * 6 + bytes.fromhex(mac) * 16
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                for target in ("255.255.255.255", ".".join(info.get("addr", "").split(".")[:3] + ["255"])):
                    try:
                        s.sendto(packet, (target, 9))
                    except OSError:
                        pass
            log.info("wake-on-lan sent to %s (%s)", sid, name)
        until = time.monotonic() + wait_s
        while not self.online(sid, 10) and time.monotonic() < until:
            time.sleep(2)
        if self.online(sid, 10):
            return None
        if self.windows_up(sid):
            return self.signin_note(sid)
        return f"{name} is starting (Wake-on-LAN sent); Windows takes one or two minutes"

    def signin_note(self, sid):
        name = self.info.get(sid, {}).get("name") or sid
        return (f"{name} is on but at the Windows sign-in or lock screen: Aurora PC starts after the user signs in, "
                f"so its tools wait until then")

    def windows_up(self, sid, max_age_s=10):
        """Windows is running on the PC: its network card answers ARP (a PC that is off does not; the firewall
        does not matter). The neighbour table comes from netinfo (Linux or Windows)."""
        info = self.info.get(sid, {})
        addr, mac = info.get("addr"), (info.get("mac") or "").replace("-", ":").lower()
        if not addr or not mac:
            return False
        at, up = self._windows.get(sid, (-max_age_s, False))
        if time.monotonic() - at < max_age_s:
            return up
        up = False
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.sendto(b"\0", (addr, 9))          # makes the kernel ask ARP for the address
            import netinfo
            for _ in range(8):
                time.sleep(0.25)
                if netinfo.neighbours().get(addr) == mac:
                    up = True
                    break
        except OSError:
            up = False
        self._windows[sid] = (time.monotonic(), up)
        return up

    # for the prompt and the screen ----------------------------------------------------------

    def note(self):
        """For the prompt: every arm, on or off."""
        kinds = {"pc": "PC", "camera": "Camera"}
        out = []
        for sid, i in self.info.items():
            if not i.get("seen"):
                continue                 # paired but never reported yet
            s = self.hub.sats.get(sid)
            if not self.online(sid) and i.get("kind", "pc") == "pc" and self.windows_up(sid, 30):
                state = ("on, at the Windows sign-in or lock screen: Aurora PC starts after the user signs in, its "
                         "tools wait until then")
            elif not self.online(sid):
                state = "off" + (" (can be turned on: devices__wake, or by using one of its tools)"
                                 if self.can_wake(sid) else " (cannot be turned on from here)")
            elif i.get("kind", "pc") == "pc" and s and s.idle_s is not None and s.idle_s < self._desk_s():
                state = "on, the user is at it"
            elif i.get("kind", "pc") == "pc":
                state = f"on, idle {int((s.idle_s or 0) if s else 0) // 60} min"
            else:
                state = "on"
            out.append(f"{kinds.get(i.get('kind', 'pc'), 'Device')} '{i.get('name') or sid}' (tools {sid}__...)"
                       f"{' (main)' if i.get('primary') else ''}: {state}")
        return "\n".join(out)

    def _desk_s(self):
        live = getattr(self.hub, "live", None)
        return float((getattr(live, "settings", None) or {}).get("desk_idle_s") or 120)

    def status(self):
        """For the hub's screen."""
        def shown(i):
            """The address people know: a device on the hub's own machine reports from 127.0.0.1."""
            addr = i.get("addr") or ""
            if addr.startswith("127."):
                try:
                    return local_ip()
                except OSError:
                    pass
            return addr

        def page(i):
            # devices with their own settings page: the camera arm and the voice satellite (ESP32)
            return f"http://{shown(i)}:{i.get('port')}/" if i.get("kind") in ("camera", "satellite") else None
        return {"arms": [{"id": sid, "name": i.get("name"), "kind": i.get("kind", "pc"), "addr": shown(i),
                          "online": self.online(sid), "primary": bool(i.get("primary")),
                          "plugins": i.get("plugins") or [], "tools": [t.get("name") for t in i.get("tools") or []],
                          "audio": i.get("audio"),
                          "wake": {**(i.get("wake") or {}), "allowed": self.can_wake(sid)} if i.get("kind", "pc") == "pc" else None,
                          "page": page(i), "seen": i.get("seen")} for sid, i in self.info.items()
                         if not i.get("adp")],          # ADP devices are listed by the ADP section
                "requests": list(self.requests.values()), "found": self.found}
