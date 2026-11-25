"""Where the user is: the phone on the home Wi-Fi, the satellites, and GPS only when needed.

At home or away comes from the network, not from the phone's GPS: the Pi (host network) asks the
phone's address once a minute and reads the kernel's neighbour table; a phone that answered in the
last CONSIDER_S is at home. The user did not want the phone polled for its location (2026-11-13).
Away from home, the Aurora phone app (ADP kind "phone", its service tool "locate") is asked for one
location an hour, and when Aurora needs it (locate(): distance and driving time home for "when will I
get home" or a job that waits for the user). Home Assistant has no part in it any more: it
controls the home's devices; Aurora only tells it home or away (sensor.aurora_home) so its own
automations (the camera's away mode) follow (user, 2026-11-19). The PC agent reports keyboard idle
time; the hub knows the satellite used last. Leaving and arriving fire the scheduler's "leave" /
"arrive" triggers; announcements go to the phone when the user is away or used the phone last.
"""

import json
import logging
import math
import os
import re
import socket
import threading
import time
import urllib.request

log = logging.getLogger("presence")

POLL_S = 60
CONSIDER_S = 300           # iPhones drop off the Wi-Fi for minutes while asleep (10 min felt too slow, 2026-11-20)
HA_EVERY_S = 300           # home or away told to Home Assistant again (its REST states do not survive a restart)
AWAY_LOCATE_S = 3600       # away: one location request an hour
PHONE_IP = os.environ.get("PHONE_IP", "")
PHONE_MAC = os.environ.get("PHONE_MAC", "").lower()
HOME = (os.environ.get("HOME_LAT"), os.environ.get("HOME_LON"))


KEEP_S = 6 * 3600           # home or away from before a restart counts for this long
# Leaving is not decided from the Wi-Fi alone. On 2026-11-23 the iPhone went quiet on the Wi-Fi 11 times while the
# user was at home (asleep, at the satellite, typing on the hub, talking to Aurora on the phone app itself), and the
# "left home" check ran each time. Now: a sign that someone is at home (input on a PC, a request from a home
# device, the phone app connected from the home network) keeps it home; else the phone app's location decides;
# without one, the phone must stay quiet for LEAVE_QUIET_S.
LEAVE_QUIET_S = 900
HOME_RADIUS_KM = 0.3
WIFI_TRIES = 3              # a sleeping iPhone misses some ARP questions: asked up to three times a check


def _mdns_names(ips, wait_s=1.5):
    """{ip: name} from the devices themselves: a reverse (PTR) question sent straight to each one's mDNS port
    (5353, a "legacy unicast" query, answered to the asking port). Apple devices and many others answer."""
    import struct
    sk = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sk.settimeout(0.2)
    asked = {}
    for n, ip in enumerate(ips):
        qid = (n + 1) & 0xFFFF
        q = b"".join(bytes([len(x)]) + x.encode() for x in (ip.split(".")[::-1] + ["in-addr", "arpa"])) + b"\0"
        try:
            sk.sendto(struct.pack(">HHHHHH", qid, 0, 1, 0, 0, 0) + q + struct.pack(">HH", 12, 1), (ip, 5353))
            asked[ip] = qid
        except OSError:
            pass

    def read_name(buf, at, depth=0):
        parts = []
        while at < len(buf) and depth < 10:
            ln = buf[at]
            if ln == 0:
                return parts, at + 1
            if ln & 0xC0 == 0xC0:
                sub, _ = read_name(buf, ((ln & 0x3F) << 8) | buf[at + 1], depth + 1)
                return parts + sub, at + 2
            parts.append(buf[at + 1:at + 1 + ln].decode("utf-8", "replace"))
            at += 1 + ln
        return parts, at

    out, end = {}, time.time() + wait_s
    while time.time() < end and len(out) < len(asked):
        try:
            buf, (src, _port) = sk.recvfrom(1500)
        except OSError:
            continue
        try:
            an = struct.unpack(">H", buf[6:8])[0]
            at = 12
            for _ in range(struct.unpack(">H", buf[4:6])[0]):            # skip the question(s)
                _, at = read_name(buf, at)
                at += 4
            for _ in range(an):
                _, at = read_name(buf, at)
                rtype, _cls, _ttl, rlen = struct.unpack(">HHIH", buf[at:at + 10])
                at += 10
                if rtype == 12:
                    target, _ = read_name(buf, at)
                    if target:
                        out[src] = target[0]
                        break
                at += rlen
        except (struct.error, IndexError, ValueError):
            pass
    sk.close()
    return out


def _km(lat, lon, hlat, hlon):
    r = math.radians
    return 2 * 6371 * math.asin(math.sqrt(
        math.sin(r(hlat - lat) / 2) ** 2 + math.cos(r(lat)) * math.cos(r(hlat)) * math.sin(r(hlon - lon) / 2) ** 2))


class Presence:
    def __init__(self, hub, ha, path=None):
        self.hub, self.ha, self.path = hub, ha, path
        self.lock = threading.Lock()
        self.state = {"home": "unknown", "since": time.time(), "place": None, "battery": None,
                      "checked": 0.0, "wifi_seen": 0.0, "ip": PHONE_IP, "located": 0.0, "told_ha": 0.0}
        self.started = time.time()
        # Home or away survives a restart: it was "unknown" for ten minutes after one, and an announcement for a
        # user who was out went to the empty room (2026-11-20)
        try:
            with open(path, encoding="utf-8") as f:
                kept = json.load(f)
            if time.time() - float(kept.get("checked") or 0) < KEEP_S and kept.get("home") in ("home", "not_home"):
                self.state.update({k: kept[k] for k in ("home", "since", "wifi_seen", "place") if k in kept})
        except (OSError, ValueError, TypeError):
            pass

    def _keep(self):
        if not self.path:
            return
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({k: self.state[k] for k in ("home", "since", "wifi_seen", "place", "checked")}, f)
            os.replace(tmp, self.path)
        except OSError as e:
            log.debug("presence keep: %s", e)

    # Home Assistant: told home or away, nothing read from it -----------------------------------

    def _tell_ha(self, home):
        """sensor.aurora_home = home | not_home | unknown, for Home Assistant's automations (the camera's away mode).
        A state set over the REST API is gone after Home Assistant restarts, so it is sent again every HA_EVERY_S."""
        if not self.ha.enabled:
            return
        try:
            self.ha._req("POST", "states/sensor.aurora_home", {
                "state": home, "attributes": {"friendly_name": "Aurora: home", "icon": "mdi:home-account",
                                              "since": int(self.state["since"])}})
            self.state["told_ha"] = time.time()
        except Exception as e:
            log.debug("home assistant: %s", e)

    # the phone on the Wi-Fi ------------------------------------------------------------------

    @staticmethod
    def _neighbours():
        """{ip: mac} of the complete entries in the neighbour (ARP) table (netinfo: Linux or Windows)."""
        import netinfo
        return netinfo.neighbours()

    @classmethod
    def lan_devices(cls, wait_s=2.0):
        """Every device on the home network (Settings > Home: pick the phone from a list instead of typing its
        address): one empty datagram to each address of this /24 makes the kernel ask for it (ARP, nothing
        reaches an app), then the neighbour table is read. -> [{ip, mac, name, private, gateway}]"""
        me = cls._own_ip()
        if not me:
            return []
        net = me.rsplit(".", 1)[0]
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sk:
            for i in range(1, 255):
                ip = f"{net}.{i}"
                if ip != me:
                    try:
                        sk.sendto(b"", (ip, 9))
                    except OSError:
                        pass
        time.sleep(wait_s)
        table = {ip: mac for ip, mac in cls._neighbours().items() if ip.startswith(net + ".")}
        names = {}

        def name(ip):
            try:
                names[ip] = socket.gethostbyaddr(ip)[0].split(".")[0]
            except OSError:
                pass
        threads = [threading.Thread(target=name, args=(ip,), daemon=True) for ip in table]
        for t in threads:
            t.start()
        bonjour = _mdns_names(list(table))      # phones and Apple devices tell their own name ("Alexs-iPhone")
        end = time.time() + 2.0
        for t in threads:
            t.join(max(0.0, end - time.time()))
        for ip, n in bonjour.items():
            names[ip] = n
        gw = cls._gateway()
        out = [{"ip": ip, "mac": mac, "name": names.get(ip, ""),
                # a "private" (random) address: phones use one per Wi-Fi network (the second hex digit 2, 6, A, E)
                "private": len(mac) > 1 and mac[1] in "26ae", "gateway": ip == gw}
               for ip, mac in table.items()]
        return sorted(out, key=lambda d: tuple(int(x) for x in d["ip"].split(".")))

    @staticmethod
    def _own_ip():
        """This machine's address on the home network (the route to the internet; nothing is sent)."""
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sk:
                sk.connect(("1.1.1.1", 80))
                return sk.getsockname()[0]
        except OSError:
            return ""

    def wifi_check(self):
        """True if the phone answered on the home network just now."""
        ip = self.state["ip"]
        if not (ip or PHONE_MAC):
            return False
        for _ in range(WIFI_TRIES):
            if ip:
                try:
                    # Any datagram makes the kernel resolve the address (ARP); the phone answers ARP
                    # even when the screen is off. Nothing reaches an app on the phone.
                    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sk:
                        sk.sendto(b"", (ip, 9))
                except OSError:
                    pass
                time.sleep(1.5)
            table = self._neighbours()
            if PHONE_MAC:
                found = next((i for i, m in table.items() if m == PHONE_MAC), None)
                if found and found != ip:
                    log.info("phone moved to %s", found)
                    self.state["ip"] = ip = found
                if found is not None:
                    return True
            elif ip in table:
                return True
        return False

    @staticmethod
    def _gateway():
        """The home router's address (the default route; the hub runs on the host network), or None."""
        import netinfo
        return netinfo.gateway()

    def network_ok(self):
        """The home network itself answers (the router): without it every phone looks gone. A dead modem or a cut
        cable must not read as "the user left" (leave schedules, the camera's away mode)."""
        gw = self._gateway()
        if not gw:
            return True                                # nothing to check against: as before
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sk:
                sk.sendto(b"", (gw, 9))
        except OSError:
            return False
        time.sleep(1.0)
        return gw in self._neighbours()

    # tracking ---------------------------------------------------------------------------

    def loop(self):
        while True:
            try:
                self.poll()
            except Exception as e:
                log.debug("presence poll: %s", e)
            time.sleep(POLL_S)

    def poll(self):
        now = time.time()
        if self.wifi_check():
            self.state["wifi_seen"] = now
            self.state.pop("asked_gps", None)          # a new quiet spell may ask the phone app again
            self.state.pop("gps_home_at", None)
        if not (PHONE_IP or PHONE_MAC):
            home = "unknown"
        elif now - self.state["wifi_seen"] < CONSIDER_S:
            home = "home"
        elif now - self.started < CONSIDER_S:
            return                                     # just started: give the phone time to answer
        elif not self.network_ok():
            if not self.state.get("net_down"):
                log.warning("the home network does not answer (router): home or away left as it is")
            self.state["net_down"] = True
            return
        else:
            if self.state.pop("net_down", None):
                log.info("the home network answers again")
            home = "not_home"
            if self.state["home"] == "home" and self._still_home(now):
                return
        self.state.pop("held", None)
        if home == "not_home" and now - self.state["located"] > AWAY_LOCATE_S:
            self.state["located"] = now
            threading.Thread(target=self._phone_fix, daemon=True).start()
        with self.lock:
            before = self.state["home"]
            self.state["checked"] = now
            if home != before:
                # left: since the phone went quiet, not since the wait for it ended
                gone = self.state["wifi_seen"] if home == "not_home" and self.state["wifi_seen"] else now
                self.state.update(home=home, since=gone)
        if home == before:
            if now - self.state["told_ha"] > HA_EVERY_S:
                self._tell_ha(home)
                self._keep()
            return
        self._tell_ha(home)
        self._keep()
        log.info("presence: %s -> %s", before, home)
        # unknown -> anything is the first reading, not a move
        if before == "home" and home not in ("home", "unknown", "unavailable"):
            self._event("leave")
        elif home == "home" and before not in ("home", "unknown", "unavailable"):
            self._event("arrive")

    def _still_home(self, now):
        """The phone is quiet on the Wi-Fi, but is the user really gone? True keeps "home" for now."""
        why = self._home_evidence(now)
        if why is None and self.state.get("gps_home_at", 0) > now - LEAVE_QUIET_S:
            why = "the phone app's location was at home"
        if why is None and now - self.state.get("asked_gps", 0) > LEAVE_QUIET_S:
            self.state["asked_gps"] = now               # at most once in LEAVE_QUIET_S of a quiet spell
            fix = self._phone_fix(20)
            km = self._km_home(fix)
            if km is not None and km <= HOME_RADIUS_KM:
                self.state["gps_home_at"] = now
                why = f"the phone app is {int(km * 1000)} m from home"
            elif km is not None:
                log.info("presence: the phone is quiet and %.1f km from home: left", km)
                return False
        if why is None and now - self.state["wifi_seen"] < LEAVE_QUIET_S:
            why = f"quiet for {int((now - self.state['wifi_seen']) // 60)} min, waiting {LEAVE_QUIET_S // 60} min"
        if why is None:
            return False
        if self.state.get("held") != why.split(" ")[0]:
            self.state["held"] = why.split(" ")[0]
            log.info("presence: the phone is quiet on the Wi-Fi, still home: %s", why)
        return True

    def _home_evidence(self, now):
        """Why someone is surely at home now, or None: input on a PC, a request from a device in the home, the
        phone app connected from the home network."""
        h = self.hub
        try:
            desk = h.desk() if hasattr(h, "desk") else None
            if desk:
                return f"input on {h.label(desk)}"
            sid = getattr(h, "last_sat", None)
            if sid and now - float(getattr(h, "last_user_at", 0) or 0) < CONSIDER_S and self._home_device(sid):
                return f"a request from {h.label(sid)}"
            lan = self._phone_on_lan()
            if lan:
                return f"the phone app is connected from the home network ({lan})"
        except Exception as e:        # noqa: BLE001 - no evidence then
            log.debug("presence evidence: %s", e)
        return None

    @staticmethod
    def _home_device(sid):
        """A device that stays in the home (a satellite, a camera, a PC), not the phone or a web page."""
        if sid in ("phone", "web", "ui", "schedule", "notify", "unknown", "test"):
            return False
        import adpbridge
        b = adpbridge.BRIDGE
        rec = (b.hub.devices.get(sid) if b is not None else None) or {}
        return rec.get("kind") != "phone"

    def _phone_on_lan(self):
        """The address of a phone app connected over the home network now, or None."""
        import adpbridge
        b = adpbridge.BRIDGE
        if b is None:
            return None
        me = self._own_ip()
        net = me.rsplit(".", 1)[0] + "." if me else None
        for did, rec in list(b.hub.devices.items()):
            if rec.get("kind") != "phone" or not b.hub.online(did):
                continue
            conn = getattr(b.hub, "_conns", {}).get(did)
            addr = (getattr(conn, "remote_address", None) or [None])[0]
            if addr and net and addr.startswith(net):
                return addr
        return None

    @staticmethod
    def _km_home(fix):
        """Distance of a phone fix from home in km, or None (no fix, no home set)."""
        if not isinstance(fix, dict) or fix.get("error") or fix.get("lat") is None or not (HOME[0] and HOME[1]):
            return None
        return _km(fix["lat"], fix["lon"], float(HOME[0]), float(HOME[1]))

    def _event(self, name):
        s = self.hub.scheduler
        if s:
            s.event(name)

    # GPS only when needed, from the Aurora phone app ---------------------------------------------

    def _phone(self):
        """(bridge, device id) of a connected Aurora phone app that answers "locate", or (bridge, None)."""
        import adpbridge
        b = adpbridge.BRIDGE
        if b is None:
            return None, None
        for did, rec in list(b.hub.devices.items()):
            tools = (rec.get("manifest") or {}).get("tools", [])
            if rec.get("kind") == "phone" and b.hub.online(did) and any(t.get("name") == "locate" for t in tools):
                return b, did
        return b, None

    def _phone_fix(self, wait_s=30):
        """One location from the phone app: {lat, lon, accuracy_m, place, battery} or {"error": ...}."""
        b, did = self._phone()
        if did is None:
            return {"error": "the Aurora phone app is not connected (on the iPhone it connects only while open)"}
        try:
            content = b.hub.call_threadsafe(did, "locate", {}, timeout=wait_s)
            fix = json.loads(next((c.get("text") for c in content if c.get("type") == "text"), "") or "{}")
        except Exception as e:
            return {"error": f"the phone gave no location: {e}"}
        if fix.get("error"):
            return fix
        self.state["located"] = time.time()
        if fix.get("place"):
            self.state["place"] = fix["place"]
        if fix.get("battery") is not None:
            self.state["battery"] = fix["battery"]
        return fix

    def locate(self, wait_s=30):
        """Where the phone is now: at home from the Wi-Fi; away, one fresh GPS fix from the phone app with the
        distance and driving time home."""
        if self.state["home"] == "home":
            return {"home": True, "since_min": int((time.time() - self.state["since"]) // 60)}
        fix = self._phone_fix(wait_s)
        if fix.get("error") or fix.get("lat") is None:
            return {"home": False, "error": fix.get("error") or "the phone sent no location"}
        out = {"home": False, "accuracy_m": fix.get("accuracy_m")}
        if fix.get("place"):
            out["place"] = fix["place"]
        if HOME[0] and HOME[1]:
            lat, lon, hlat, hlon = fix["lat"], fix["lon"], float(HOME[0]), float(HOME[1])
            out["distance_km"] = round(_km(lat, lon, hlat, hlon), 1)
            try:
                # OSRM's public router: driving time home, no key, no account.
                url = f"https://router.project-osrm.org/route/v1/driving/{lon},{lat};{hlon},{hlat}?overview=false"
                with urllib.request.urlopen(url, timeout=8) as resp:
                    route = json.load(resp)["routes"][0]
                out.update(road_km=round(route["distance"] / 1000, 1), drive_min=round(route["duration"] / 60))
            except Exception as e:
                log.debug("route: %s", e)
        return out

    # for the hub and the prompt -----------------------------------------------------------

    def away(self):
        return self.state["home"] not in ("home", "unknown", "unavailable")

    def note(self):
        """One line for the LLM: where the user is right now."""
        st, now = self.state, time.time()
        mins = int((now - st["since"]) // 60)
        if st["home"] == "home":
            where = f"at home (for {mins} min)" if mins < 600 else "at home"
        elif st["home"] in ("unknown", "unavailable"):
            where = "home or away not known yet"
        else:
            zone = "" if st["home"] == "not_home" else f" in the zone '{st['home']}'"
            where = f"away from home{zone} (for {mins} min)"
        parts = [where]
        if st["place"]:
            place = re.sub(r"\s+", " ", st["place"])[:120]
            parts.append(f"phone near: {place}")
        h = self.hub
        desk = h.desk()
        if desk:
            parts.append(f"at {h.label(desk)}")
        else:
            idle = [s for s in list(h.sats.values()) if s.idle_s is not None and h.online(s.id, 60)]
            parts.append("; ".join(f"{h.label(s.id)} on, untouched for {int(s.idle_s // 60)} min" for s in idle)
                         or "at no device")
        if h.last_sat:
            parts.append(f"spoke last through: {h.last_sat}")
        if st["battery"]:
            parts.append(f"phone battery {st['battery']}%")
        return "; ".join(parts)
