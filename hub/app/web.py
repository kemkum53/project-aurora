"""Aurora hub over HTTP (standard library only): the user's API (/api/hub/*, the hub's key or a screen's), the
home screen (/aurora), settings and the first-start wizard (/settings, /setup). Devices use ADP (port 8097), not
this. HTTPS on 8443 when a certificate is in TLS_DIR (the phone's microphone)."""

import json
import logging
import mimetypes
import os
import pathlib
import re
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import config
import hub
import installer
import lang
import mcphost
import memory
import vault
import paths

log = logging.getLogger("web")
STATIC = pathlib.Path(__file__).parent / "static"
# The pages built from web/ (React): next to the hub when installed (the image's /app/web/<app>), else the
# repository's web/dist/<app> (cd web && npm ci && npm run build:hub).
WEB_DIRS = [pathlib.Path(__file__).parent / "web",
            pathlib.Path(__file__).resolve().parent.parent.parent / "web" / "dist"]
WEB_APPS = ("hud", "settings")
TYPES = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml",
         ".woff2": "font/woff2", ".json": "application/json"}


def web_page(app):
    """The built index.html of one of the hub's React pages, or None."""
    for d in WEB_DIRS:
        f = d / app / "index.html"
        if f.is_file():
            return f
    return None


def web_asset(app, name):
    """A built page's file (/assets/<app>/<name>), only inside its own assets folder."""
    if app not in WEB_APPS or not name or "/" in name or "\\" in name or name.startswith("."):
        return None
    for d in WEB_DIRS:
        f = d / app / "assets" / app / name
        if f.is_file():
            return f
    return None
TLS_DIR = paths.TLS
HTTPS_PORT = int(os.environ.get("HTTPS_PORT", "8443"))



def _safe(fn, default=False):
    """fn() or the default when it fails (an engine's available())."""
    try:
        return fn()
    except Exception:          # noqa: BLE001
        return default

BODY_MAX = 1_000_000            # a JSON body; the audio and zip uploads have their own caps


class TooLarge(Exception):
    pass


def host_of(header):
    """The host name of a Host header, without the port: "[::1]:8443" -> "::1"."""
    h = (header or "").strip().lower()
    if h.startswith("["):
        return h[1:].split("]", 1)[0]
    return h.rsplit(":", 1)[0] if h.count(":") == 1 else h


def host_allowed(header):
    """DNS rebinding: a web page whose name was pointed at the hub's address reaches it with its own name in the
    Host header. Allowed: an IP address (the phone app, devices), localhost, the hub's own names, HUB_URL's host
    and the names in allowed_hosts; no Host at all is not a browser."""
    import ipaddress
    import socket
    host = host_of(header).rstrip(".")
    if not host:
        return True
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    own = socket.gethostname().lower()
    names = {"localhost", own, own + ".local", "aurora.local",
             (urllib.parse.urlsplit(os.environ.get("HUB_URL") or "").hostname or "").lower()}
    names |= {n.strip().lower().rstrip(".") for n in re.split(r"[,\s]+", str(config.get("allowed_hosts") or ""))}
    return host in names - {""}


def restart_soon(delay=1.0):
    """Settings that modules read at start: exit after the answer is sent; Docker starts the hub again."""
    def bye():
        time.sleep(delay)
        log.info("restarting for the new settings")
        os._exit(0)
    threading.Thread(target=bye, daemon=True).start()


class Server(ThreadingHTTPServer):
    """One hub per port: SO_REUSEADDR let a second copy listen on the same port on Windows.

    With tls (an ssl.SSLContext) the port speaks HTTPS and plain HTTP both: the first byte of a connection tells
    which (a TLS handshake starts with 0x16). One port for the hub (user, 2026-11-24: 8090 and 8443 side by side);
    plain HTTP still reaches it for what needs it before the home CA is trusted (/aurora-ca.crt, a PC looking for
    the hub with /hello) and for older clients, and a browser asking for a page over it is sent to HTTPS."""
    daemon_threads = True
    tls = None
    HANDSHAKE_S = 10
    REQUEST_S = 60          # each read of a request once connected: a client that stops sending lets go of its thread

    def server_bind(self):
        import socket
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.allow_reuse_address = False
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def finish_request(self, request, client_address):
        # In the request's own thread (ThreadingMixIn): a slow or silent client never holds up the accept loop.
        if self.tls is not None:
            import socket
            import ssl
            request.settimeout(self.HANDSHAKE_S)
            try:
                first = request.recv(1, socket.MSG_PEEK)
            except OSError:
                return
            if first == b"\x16":
                try:
                    request = self.tls.wrap_socket(request, server_side=True)
                except (ssl.SSLError, OSError) as e:
                    log.debug("tls handshake from %s: %s", client_address[0], e)
                    return
        request.settimeout(self.REQUEST_S)
        self.RequestHandlerClass(request, client_address, self)


# Until the first-start wizard is done, anyone who can reach the hub could finish it and own the hub. The
# wizard needs this code, printed at every start (docker compose logs hub; the same one until setup is done) and kept in state/setup_code.txt
# for an installer to show. It goes to stderr itself: the log's secret filter took it for a password and printed
# «secret:password» instead (2026-11-24).
SETUP_CODE = None
SETUP_FILE = paths.STATE / "setup_code.txt"


def setup_code():
    global SETUP_CODE
    if SETUP_CODE is None and not config.get("setup_done"):
        import secrets
        import sys
        # the same code across restarts until setup is done: the one the installer showed stays right
        try:
            kept = SETUP_FILE.read_text(encoding="utf-8").strip().upper()
        except OSError:
            kept = ""
        SETUP_CODE = kept if re.fullmatch(r"[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}", kept) else \
            "-".join(secrets.token_hex(2).upper() for _ in range(3))
        print(f"Aurora: first start. Open the hub in a browser and enter the setup code {SETUP_CODE}",
              file=sys.stderr, flush=True)
        try:
            SETUP_FILE.parent.mkdir(parents=True, exist_ok=True)
            SETUP_FILE.write_text(SETUP_CODE + "\n", encoding="utf-8")
            if os.name != "nt":
                os.chmod(SETUP_FILE, 0o600)
        except OSError as e:
            log.warning("setup code file: %s", e)
    return SETUP_CODE


def serve(port):
    setup_code()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            pass

        # helpers -----------------------------------------------------------
        def _send(self, code, body=b"", ctype="application/json", extra=None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _mcp_proxy(self, method):
            if method not in ("POST", "DELETE"):
                return self._send(405, b"", "text/plain")    # no server-initiated stream through the proxy
            data = self.rfile.read(self._length(10 * BODY_MAX)) if method == "POST" else None
            headers = {k: self.headers[k] for k in ("Content-Type", "Accept", "Mcp-Session-Id", "MCP-Protocol-Version")
                       if self.headers.get(k)}
            req = urllib.request.Request(memory.URL, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(req, timeout=120) as r:
                    code, body, rh = r.status, r.read(), r.headers
            except urllib.error.HTTPError as e:
                code, body, rh = e.code, e.read(), e.headers
            except OSError as e:
                return self._json({"error": str(e)}, 502)
            extra = {"Mcp-Session-Id": rh["Mcp-Session-Id"]} if rh.get("Mcp-Session-Id") else None
            if body:
                # Notes read by PC agents are masked like everything else that reaches Claude.
                body = vault.redact(body.decode("utf-8", "replace"))[0].encode("utf-8")
            self._send(code, body, rh.get("Content-Type") or "application/json", extra)

        def _builtin_mcp(self, method, name):
            """The hub's own MCP servers (camera, home) for any MCP client with the hub token: streamable
            HTTP with plain JSON answers, no session. Result text is masked like every tool result."""
            srv = mcphost.BUILTIN.get(name)
            if srv is None:
                return self._json({"error": f"no MCP server {name}"}, 404)
            if method != "POST":
                return self._send(405, b"", "text/plain")
            try:
                msg = json.loads(self.rfile.read(self._length()) or b"{}")
            except ValueError:
                return self._json({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}, 400)
            if "id" not in msg:
                return self._send(202, b"", "text/plain")      # notification
            try:
                result = srv.handle(msg)
            except LookupError as e:
                return self._json({"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": f"no method {e}"}})
            for c in (result or {}).get("content") or []:
                if c.get("type") == "text":
                    c["text"] = vault.redact(c["text"])[0]
            self._send(200, json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result},
                                       ensure_ascii=False).encode("utf-8"))

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj).encode())

        def _length(self, cap=BODY_MAX):
            """The request's Content-Length; TooLarge (a 413) over the cap, or not a number. The body is left
            unread, so the connection is closed after the answer."""
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if n < 0 or n > cap:
                self.close_connection = True
                raise TooLarge()
            return n

        def _body(self):
            n = self._length()
            if not n:
                return {}
            try:
                return json.loads(self.rfile.read(n))
            except ValueError:
                return {}

        def _file(self, path):
            if not path.is_file():
                return self._send(404, b"not found", "text/plain")
            # fixed for scripts and styles: Windows' registry may map .js to text/plain, and a module needs JS
            ctype = TYPES.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            size = path.stat().st_size
            rng = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
            with open(path, "rb") as f:
                if rng and (rng.group(1) or rng.group(2)):
                    start = int(rng.group(1)) if rng.group(1) else size - int(rng.group(2))
                    end = int(rng.group(2)) if rng.group(1) and rng.group(2) else size - 1
                    end = min(end, size - 1)
                    f.seek(start)
                    body = f.read(end - start + 1)
                    return self._send(206, body, ctype, {
                        "Accept-Ranges": "bytes", "Content-Range": f"bytes {start}-{end}/{size}"})
                return self._send(200, f.read(), ctype, {"Accept-Ranges": "bytes"})

        # routes ------------------------------------------------------------
        def _route(self):
            """Split path and query."""
            parsed = urllib.parse.urlsplit(self.path)
            self.query = dict(urllib.parse.parse_qsl(parsed.query))
            return parsed.path

        def _to_https(self, path):
            """A browser asking for a page over plain HTTP on the TLS port: sent to HTTPS (the microphone needs
            it). API calls, /hello and the CA certificate stay as they are."""
            import ssl
            if self.server.tls is None or isinstance(self.connection, ssl.SSLSocket):
                return False
            if path in ("/hello", "/aurora-ca.crt") or path.startswith(("/api/", "/mcp", "/adp", "/local/")):
                return False
            if "text/html" not in (self.headers.get("Accept") or ""):
                return False
            host = (self.headers.get("Host") or "").strip() or f"{self.server.server_address[0]}"
            # This computer's own browser at 127.0.0.1 / localhost: a secure context already (the microphone works),
            # and the home CA is not trusted there, so HTTPS would only show "Your connection isn't private" (the
            # setup opens http://127.0.0.1:<port>/setup, 2026-11-30)
            name = host.rsplit(":", 1)[0].strip("[]") if not host.endswith("]") else host.strip("[]")
            if self.client_address[0] in ("127.0.0.1", "::1") and name in ("127.0.0.1", "localhost", "::1"):
                return False
            # 302, not 301: a browser keeps a 301 for good
            self._send(302, b"", "text/plain", {"Location": f"https://{host}{self.path}"})
            return True

        # ADP devices (adpbridge.py) -----------------------------------------
        def _adp(self, method, path, token):
            """The Devices tab's ADP part. Pairing approval and revocation take the user's key (the hub's own or
            an added screen's): a device's key must never be able to let another device in (docs/adp-v1.md §5)."""
            import adpbridge
            if not hub.Hub.is_user(token):
                self._json({"error": "only the hub's own key manages devices"}, 403)
                return
            b = adpbridge.BRIDGE
            if b is None:
                self._json({"error": "ADP is not running on this hub", "pending": [], "devices": []})
                return
            if method == "GET" and path == "/api/hub/adp":
                self._json(b.status())
                return
            body = self._body() if method == "POST" else {}
            action = path.rsplit("/", 1)[1]
            if action == "approve":
                self._json(b.approve(str(body.get("pair_id") or ""), body.get("device_id") or None,
                                     body.get("scopes")))
            elif action == "reject":
                self._json(b.reject(str(body.get("pair_id") or "")))
            elif action == "revoke":
                self._json(b.revoke(str(body.get("device_id") or "")))
            elif action == "forget":
                self._json(b.forget(str(body.get("device_id") or "")))
            elif action == "tool":
                self._json(b.set_tool(str(body.get("device_id") or ""), str(body.get("tool") or ""),
                                      str(body.get("permission") or "")))
            elif action == "prefs":
                # Aurora's own switches for a device: one of its microphones ("Listen"), speaks there.
                self._json(b.set_prefs(str(body.get("device_id") or ""),
                                       body.get("listen") if isinstance(body.get("listen"), bool) else None,
                                       body.get("speak") if isinstance(body.get("speak"), bool) else None))
            elif action == "grant":
                # Permissions a device asked for after it was paired, given (or taken back) on its card.
                scopes = [str(s) for s in body.get("scopes") or []][:10]
                self._json(b.grant(str(body.get("device_id") or ""), scopes, body.get("on", True) is not False))
            elif action == "elevate_policy":
                self._json(b.set_elevate_policy(str(body.get("device_id") or ""), str(body.get("policy") or "")))
            elif action == "config":
                # The device's own settings, changed on its card here; the device applies them (§7.5).
                self._json(b.configure(str(body.get("device_id") or ""), body.get("values") or {}))
            elif action == "secret_policy":
                import vault
                try:
                    ok = vault.vault().set_policy(str(body.get("name") or ""), str(body.get("policy") or ""))
                except ValueError:
                    ok = False
                self._json({"ok": ok} if ok else {"error": "bad request"})
            else:
                self._json({"error": "unknown ADP action"}, 404)

        def _screens(self, method, path, token):
            """Devices > Screens: browsers asking to be added, the ones that are in. Only the user's keys."""
            import screens
            st = screens.STORE
            if st is None:
                self._json({"error": "not ready"}, 503)
                return
            if not hub.Hub.is_user(token):
                self._json({"error": "only the user's own keys add screens"}, 403)
                return
            me = st.check(token)
            try:
                if method == "GET" and path == "/api/hub/screens":
                    self._json({"screens": st.list(), "requests": st.requests(), "me": me})
                    return
                b = self._body()
                action = path.rsplit("/", 1)[1]
                if action == "approve":
                    self._json(st.approve(str(b.get("pair_id") or ""), by=me or "hub key"))
                elif action == "reject":
                    self._json(st.reject(str(b.get("pair_id") or "")))
                elif action == "enrol":
                    # only a browser on the hub's own key; a screen that has its own key stays as it is
                    self._json({"ok": True, "screen": me} if me else st.enrol(b.get("name"), self.client_address[0]))
                elif action == "remove":
                    self._json(st.remove(str(b.get("id") or "")))
                elif action == "prune":
                    self._json(st.prune(b.get("idle_s") or 180, keep=me))
                elif action == "rename":
                    self._json(st.rename(str(b.get("id") or ""), b.get("name")))
                else:
                    self._json({"error": "unknown"}, 404)
            except ValueError as e:
                self._json({"error": str(e)})

        def _speech(self, method, path):
            """The SPEECH page: recognised commands, their audio, and what was really said (speechlog.py)."""
            import speechlog
            st = speechlog.STORE
            if st is None:
                self._json({"error": "not ready"}, 503)
                return
            try:
                if method == "GET" and path == "/api/hub/speech":
                    self._json({"items": st.list(min(1000, int(self.query.get("limit") or 200)),
                                                 self.query.get("only") or None), "stats": st.stats()})
                elif method == "GET" and path == "/api/hub/speech/wav":
                    self._send(200, st.wav(self.query.get("id", "")), "audio/wav")
                elif method == "POST" and path == "/api/hub/speech/label":
                    b = self._body()
                    self._json({"item": st.label(b.get("id"), b.get("truth"), b.get("checked", True) is not False)})
                elif method == "POST" and path == "/api/hub/speech/remove":
                    st.remove(self._body().get("id"))
                    self._json({"ok": True})
                else:
                    self._json({"error": "unknown"}, 404)
            except (ValueError, FileNotFoundError):
                self._json({"error": "not found"}, 404)

        # voice hub (satellites) ---------------------------------------------
        def _hub(self, method, path):
            """Hub routes; returns True when handled."""
            if not path.startswith("/api/hub/"):
                return False
            h = hub.HUB
            token = (self.headers.get("Authorization") or "").removeprefix("Bearer ").strip()
            if h is None:
                self._json({"error": "hub not ready"}, 503)
                return True
            if not h.authorized(token):
                log.warning("hub %s %s from %s: bad token", method, path, self.client_address[0])
                self._json({"error": "unauthorized"}, 401)
                return True
            sat = self.query.get("sat", "")
            if path.startswith("/api/hub/mcp/"):
                return self._builtin_mcp(method, path.rsplit("/", 1)[1]) or True
            if path == "/api/hub/memory/mcp":
                # Basic Memory has no auth and listens on loopback: PC agents reach it through here.
                return self._mcp_proxy(method) or True
            if method == "GET" and path == "/api/hub/memory/notes":
                name = memory.user_name()
                self._json({"notes": [{**n, "user": memory.is_user_doc(n, name)} for n in memory.notes(2)],
                            "user": name, "profile": memory.profile_path()})
            elif path.startswith("/api/hub/speech"):
                self._speech(method, path)
            elif path.startswith("/api/hub/screens"):
                self._screens(method, path, token)
            elif method == "POST" and path == "/api/hub/memory/new":
                # A new document about the user (the memory page's NEW DOCUMENT): in the user's folder.
                body = self._body()
                title = str(body.get("title") or "").strip()[:80]
                if not title:
                    self._json({"error": "a title is needed"}, 400)
                    return True
                try:
                    out = memory.MEMORY.call("bm_write", project=memory.PROJECT, title=title,
                                             directory=memory.user_name(), content=str(body.get("body") or f"# {title}\n"))
                    log.info("user document %s created from the HUD (%s)", title, self.client_address[0])
                    self._json({"ok": True, "text": out[:300]})
                except memory.MemoryError_ as e:
                    self._json({"error": str(e)}, 502)
            elif method == "GET" and path == "/api/hub/memory/note":
                try:
                    meta, body = memory.split_frontmatter(memory.read_file(self.query.get("path", "")))
                    self._json({"path": self.query.get("path"), "meta": meta, "body": body})
                except (memory.MemoryError_, OSError) as e:
                    self._json({"error": str(e)}, 404)
            elif method == "GET" and path == "/api/hub/memory/search":
                try:
                    self._json({"text": memory.MEMORY.call("bm_search", project=memory.PROJECT,
                                                           query=self.query.get("q", ""), output_format="json",
                                                           page_size=30)})
                except memory.MemoryError_ as e:
                    self._json({"error": str(e)}, 502)
            elif method == "POST" and path == "/api/hub/memory/save":
                body = self._body()
                try:
                    out = memory.MEMORY.call("bm_write", project=memory.PROJECT, identifier=str(body.get("path") or ""),
                                             title=body.get("title"), content=str(body.get("body") or ""),
                                             overwrite=True)
                    log.info("memory note %s saved from the HUD (%s)", body.get("path"), self.client_address[0])
                    self._json({"ok": True, "text": out[:300]})
                except memory.MemoryError_ as e:
                    self._json({"error": str(e)}, 502)
            elif method == "POST" and path == "/api/hub/memory/consolidate":
                body = self._body()
                threading.Thread(target=h.consolidate, args=(body.get("day"),), daemon=True).start()
                self._json({"ok": True})
            elif method == "GET" and path == "/api/hub/schedule_templates":
                import schedule as schedule_mod
                self._json({"templates": schedule_mod.templates()})
            elif method == "GET" and path == "/api/hub/status":
                self._json(h.status())
            elif method == "GET" and path == "/api/hub/tasks":
                # the saved tasks (memory folder Tasks) with their fast ways on the main PC, one list (JOBS page);
                # a PC that is off is not woken for it: the tasks show without their fast ways
                self._json(h.saved_tasks())
            elif method == "GET" and path == "/api/hub/fast":
                pc = h.main_pc()
                self._json(h.pc_tool("agents_fast_show", pc, name=str(self.query.get("name") or ""))
                           if pc and h.online(pc) else {"error": "the PC is not connected"})
            elif method == "GET" and path == "/api/hub/features":
                self._json({"cards": h.features()})
            elif path == "/api/hub/home":
                # this screen's home layout (home.py): its grid, theme and widgets
                import home
                import screens
                me = screens.STORE.check(token) if screens.STORE else None
                if home.LAYOUTS is None:
                    self._json({"error": "not ready"}, 503)
                elif method == "GET":
                    self._json({"layout": home.LAYOUTS.get(me), "screen": me, "grids": home.GRIDS, "sizes": home.SIZES,
                                "themes": home.THEMES, "widgets": home.WIDGETS})
                else:
                    b = self._body()
                    self._json(home.LAYOUTS.put(me, b.get("layout"), bool(b.get("everywhere"))))
            elif method == "GET" and path == "/api/hub/video":
                # A camera's latest frame for the video block (docs/SCREEN.md): the page asks a few times a second
                import adpbridge
                b = adpbridge.BRIDGE
                r = b.frame(str(self.query.get("camera") or "")) if b else {"error": "ADP is off", "code": 503}
                if r.get("jpeg"):
                    self._send(200, r["jpeg"], "image/jpeg", {"Cache-Control": "no-store"})
                else:
                    self._json({"error": r.get("error")}, r.get("code", 503))
            elif method == "GET" and path == "/api/hub/panel_image":
                # a panel's big picture (the snapshot gives its address, with a version that changes with it)
                import panels
                img = panels.BOARD.image(str(self.query.get("key") or "")) if panels.BOARD else None
                if img:
                    # a drawn SVG opened on its own runs and loads nothing either
                    lock = {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
                            "X-Content-Type-Options": "nosniff"} if img[1] == "image/svg+xml" else {}
                    self._send(200, img[0], img[1], {"Cache-Control": "private, max-age=3600", **lock})
                else:
                    self._json({"error": "no such picture"}, 404)
            elif method == "GET" and path == "/api/hub/live":
                self._json(h.live_state())
            elif method == "GET" and path == "/api/hub/journal":
                self._json(h.journal(min(1000, int(self.query.get("limit") or 300)), self.query.get("only") or None))
            elif method == "GET" and path == "/api/hub/journal_entry":
                e = h.journal_entry(self.query.get("at"))
                self._json(e or {"error": "not found"}, 200 if e else 404)
            elif method == "GET" and path == "/api/hub/events":
                self._json({"events": h.events(sat)})
            elif method == "POST" and path == "/api/hub/utterance":
                pcm = self.rfile.read(self._length(8_000_000))
                if not h.session_ok(self.query.get("session", ""), sat):
                    self._json({"error": "no session"}, 409)
                else:
                    self._json(h.utterance(pcm, sat))
            elif method == "GET" and path == "/api/hub/vault":
                v = vault.vault()
                self._json({"secrets": v.names(), "zones": v.zones()})
            elif method == "POST" and path == "/api/hub/vault":
                body = self._body()
                v, name = vault.vault(), str(body.get("name") or "")
                op = body.get("op")
                log.info("vault %s %s (%s)", op, name, self.client_address[0])
                if op in ("add", "set", "rename", "policy", "reveal") and not hub.Hub.is_user(token):
                    self._json({"error": "only the user's own keys change the vault"}, 403)
                elif op == "reveal":
                    # Settings > Vault's eye: the value, only to the hub's own key (an added screen in a room
                    # never shows a password); the value is not logged
                    import secrets as _s
                    if not (hub.HUB_TOKEN and _s.compare_digest(token, hub.HUB_TOKEN)):
                        self._json({"error": "only the hub's own key shows a value"}, 403)
                    else:
                        val = v.get(name)
                        self._json({"value": val} if val is not None else {"error": "no such secret"})
                elif op in ("add", "set"):
                    # Settings > Vault: a new secret, or a new value for one (its name and PC rule stay)
                    value = str(body.get("value") or "")
                    if not value:
                        self._json({"error": "the value is empty"}, 400)
                    elif op == "add" and v.get(name) is not None:
                        self._json({"error": "a secret with this name exists"}, 409)
                    else:
                        try:
                            old = v.names_map().get(name) or {}
                            n = v.set(name, value, str(body.get("kind") or old.get("kind") or "password")[:20],
                                      pc=str(body.get("pc") or "ask"))
                            if body.get("pc") in vault.Vault.POLICIES:
                                v.set_policy(n, body["pc"])
                            self._json({"ok": True, "name": n})
                        except ValueError:
                            self._json({"error": "bad name: letters, digits, . _ - (at most 40)"}, 400)
                elif op == "rename":
                    n = v.rename(name, str(body.get("new_name") or ""))
                    self._json({"ok": True, "name": n} if n else {"error": "the new name is taken or empty"})
                elif op == "policy":
                    try:
                        self._json({"ok": v.set_policy(name, str(body.get("pc") or ""))})
                    except ValueError:
                        self._json({"error": "pc is allow, ask or never"}, 400)
                else:
                    ok = v.delete(name) if op == "delete" else bool(v.zone_add(name)) if op == "zone_add" else \
                        bool(v.zone_remove(name) is not None) if op == "zone_remove" else False
                    self._json({"ok": ok})
            elif method == "GET" and path == "/api/hub/push":
                p = h.push
                self._json({"key": p.public if p else None, "devices": [s["device"] for s in p.subs()] if p else [],
                            "subscribed": bool(p and p.has(self.query.get("endpoint", "")))})
            elif method == "POST" and path == "/api/hub/push":
                body, p = self._body(), h.push
                if p is None:
                    self._json({"error": "push not available"}, 503)
                    return True
                op = body.get("op")
                try:
                    if op == "subscribe":
                        p.subscribe(body.get("subscription") or {}, body.get("device"))
                        self._json({"ok": True})
                    elif op == "unsubscribe":
                        self._json({"ok": p.unsubscribe(str(body.get("endpoint") or ""))})
                    elif op == "test":
                        sub = next((s for s in p.subs() if s["endpoint"] == body.get("endpoint")), None)
                        ok = bool(sub) and p.send_one(sub, {"title": config.get("assistant_name", "Aurora"),
                                                            "body": lang.t("Notifications will come to this device."), "url": "/aurora"})
                        self._json({"ok": ok})
                    else:
                        self._json({"error": "unknown op"}, 400)
                except ValueError as e:
                    self._json({"error": str(e)}, 400)
            elif method == "GET" and path == "/api/hub/config":
                ui = config.get("ui_language", "") or config.get("language", "en")
                self._json({"config": config.public(), "languages": config.language_labels(), "wake_words": config.wake_words(),
                            "ui": {"language": ui, "strings": lang.aurora_lang.get(ui).ui()}})
            elif method == "GET" and path == "/api/hub/ui":
                # the interface texts (home screen, settings) in the interface language
                ui = config.get("ui_language", "") or config.get("language", "en")
                self._json({"language": ui, "strings": lang.aurora_lang.get(ui).ui()})
            elif method == "GET" and path == "/api/hub/voices":
                # the Piper voices of a language, for the voice choice next to the language in the settings
                import tts
                code = self.query.get("language") or config.get("language", "en")
                self._json({"language": code, "default": lang.aurora_lang.get(code).voice,
                            "voices": [{"name": v["id"], "label": v["name"], "installed": v.get("installed", True)}
                                       for v in tts.voices("piper", code)]})
            elif method == "GET" and path == "/api/hub/tts":
                # Settings > Assistant > Voice: the engines, the choice, the usage of the paid ones
                import tts
                self._json(tts.status())
            elif method == "GET" and path == "/api/hub/tts/voices":
                import tts
                engine = self.query.get("engine") or "piper"
                try:
                    self._json({"engine": engine, "voices": tts.voices(engine, self.query.get("language") or None)})
                except Exception as e:      # noqa: BLE001 - a cloud key that is wrong, a device that is off
                    self._json({"engine": engine, "voices": [], "error": str(e)[:300]})
            elif method == "GET" and path == "/api/hub/voice":
                # Settings > Voice: the wake word, speech recognition and the voice, every device's part in them
                self._json(voice_page(h))
            elif method == "POST" and path == "/api/hub/voice/pc":
                # a change of a PC's voice (engine, install, voices per language, its speech recognition)
                import adpbridge
                body = self._body()
                try:
                    if adpbridge.BRIDGE is None:
                        raise RuntimeError("ADP is off")
                    args = {"op": "apply", "change": body.get("change") or {}}
                    if isinstance(body.get("stt"), dict):
                        args["stt"] = body["stt"]
                    st = adpbridge.BRIDGE.voice_admin(str(body.get("id") or ""), args, 60)
                    self._json({"ok": True, "pc": st})
                except Exception as e:      # noqa: BLE001 - the PC is off, the change is refused
                    self._json({"ok": False, "error": str(e)[:300]})
            elif method == "POST" and path == "/api/hub/voice/sample":
                # a voice heard before it is chosen: a PC's recorded preview or spoken now, Piper, a cloud voice
                import adpbridge
                import base64
                import tts
                body = self._body()
                code = str(body.get("language") or config.get("language", "en"))
                engine, voice = str(body.get("engine") or "piper"), str(body.get("voice") or "")
                try:
                    if engine in tts.all_engines():
                        lg = lang.aurora_lang.get(code)
                        text = lg.t("Hello, I am {name}. This is how I sound.", name=config.get("assistant_name", "Aurora"))
                        with tts.typed_keys(body.get("keys") or {}):
                            pcm, rate, ch = tts.sample(text, engine, voice, code)
                        self._json({"audio": base64.b64encode(tts.to_wav(pcm, rate, ch)).decode(), "mime": "audio/wav"})
                    else:
                        if adpbridge.BRIDGE is None:
                            raise RuntimeError("ADP is off")
                        self._json(adpbridge.BRIDGE.voice_admin(engine, {"op": "sample", "voice": voice,
                                                                         "language": code}, 90))
                except Exception as e:      # noqa: BLE001
                    self._json({"error": f"{e}"[:300]}, 502)
            elif method == "POST" and path == "/api/hub/tts/check":
                # Settings > Assistant > Voice > Test the key: the typed key (not saved yet) or the saved one
                import tts
                body = self._body()
                self._json(tts.check(str(body.get("engine") or ""), body.get("keys") or {},
                                     str(body.get("language") or "") or None))
            elif method == "GET" and path == "/api/hub/plugins":
                self._json({"plugins": plugins_status(), "builtin": builtin_status()})
            elif method == "GET" and path == "/api/hub/prompt":
                import brain
                self._json({"system": brain.SYSTEM})
            elif method == "GET" and path == "/api/hub/lan":
                # the home network's devices, to pick the phone for presence (only the user's own keys)
                if not hub.Hub.is_user(token):
                    self._json({"error": "only the user's own keys"}, 403)
                else:
                    import presence
                    devices = presence.Presence.lan_devices()
                    # Aurora's own devices on the network (their live ADP connections) are named as in Aurora
                    import adpbridge
                    ours = {}
                    b = adpbridge.BRIDGE
                    for did, ws in list(getattr(getattr(b, "hub", None), "_conns", {}).items()):
                        addr = getattr(ws, "remote_address", None)
                        if addr:
                            ours[addr[0]] = (b.hub.devices.get(did) or {}).get("name") or did
                    for d in devices:
                        d["aurora"] = ours.get(d["ip"], "")
                    self._json({"devices": devices,
                                "phone_ip": config.get("phone_ip"), "phone_mac": (config.get("phone_mac") or "").lower()})
            elif method == "GET" and path == "/api/hub/services":
                self._json({"services": services_status()})
            elif method == "GET" and path == "/api/hub/problems":
                import problems
                self._json({"problems": problems.active()})
            elif method == "POST" and path == "/api/hub/problems/dismiss":
                import problems
                problems.dismiss(self._body().get("code"))
                self._json({"problems": problems.active()})
            elif method == "GET" and path == "/api/hub/diagnostics":
                import diag
                import services as children
                rows = {r["id"]: ("on" if r["on"] else "off") + (", answers" if r["reachable"] else ", no answer")
                        for r in services_status()}
                if children.RUNNING:          # without Docker: the hub's own child processes
                    rows.update({f"{k} (process)": v for k, v in children.status().items()})
                name = time.strftime("aurora-diagnostics-%Y%m%d-%H%M.txt")
                self._send(200, diag.build(rows).encode("utf-8"), "text/plain; charset=utf-8",
                           {"Content-Disposition": f'attachment; filename="{name}"'})
            elif method == "GET" and re.fullmatch(r"/api/hub/arms/[a-z0-9]+/preview", path):
                jpeg = arm_preview(path.split("/")[4])
                return self._send(200, jpeg, "image/jpeg") if jpeg else self._json({"error": "no image"}, 404)
            elif method == "POST" and path.startswith("/api/hub/plugins/install/zip"):
                data = self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 50_000_000))
                self._json(plugin_install(lambda: installer.from_zip(data, "replace=1" in self.path)))
            elif method == "POST" and path.startswith("/api/hub/plugins/install/"):
                body = self._body()
                kind = path.rsplit("/", 1)[1]
                fn = {"github": lambda: installer.from_github(str(body.get("url") or "").strip(), bool(body.get("replace"))),
                      "mcp": lambda: installer.mcp_server(body), "new": lambda: installer.new(body)}.get(kind)
                self._json(plugin_install(fn) if fn else {"error": "unknown install kind"})
            elif method == "POST" and path == "/api/hub/plugins/remove":
                try:
                    installer.remove(str(self._body().get("id") or ""))
                    self._json({"ok": True})
                except installer.InstallError as e:
                    self._json({"error": str(e)})
            elif method == "POST" and path == "/api/hub/llm/test":
                self._json(llm_test(self._body()))
            elif method == "POST" and path == "/api/hub/ha/location":
                self._json(ha_location())
            elif path.startswith("/api/hub/adp"):
                self._adp(method, path, token)
            elif method == "GET" and path == "/api/hub/arms":
                self._json(h.arms.status() if h.arms else {"arms": [], "requests": [], "found": []})
            elif method == "POST" and path == "/api/hub/voices/try":
                # a sample of a voice before it is saved, in the language chosen next to it
                import base64
                import io
                import wave

                import speech
                import tts
                body = self._body()
                lg = lang.aurora_lang.get(str(body.get("language") or config.get("language", "en")))
                engine = str(body.get("engine") or "piper")
                name = str(body.get("voice") or "") or (lg.voice if engine == "piper" else "")
                text = str(body.get("text") or "")[:300] or lg.t("Hello, I am {name}. This is how I sound.",
                                                                  name=config.get("assistant_name", "Aurora"))
                try:
                    with tts.typed_keys(body.get("keys") or {}):       # a key typed but not saved yet
                        pcm, rate, channels = tts.sample(text, engine, name, lg.code)
                    buf = io.BytesIO()
                    with wave.open(buf, "wb") as w:
                        w.setnchannels(channels)
                        w.setsampwidth(2)
                        w.setframerate(rate)
                        w.writeframes(pcm)
                    self._json({"audio": base64.b64encode(buf.getvalue()).decode(), "voice": name})
                except (OSError, speech.SpeechError, tts.TTSError) as e:
                    self._json({"error": f"{engine}: {e}"}, 502)
            elif method == "POST" and path == "/api/hub/config":
                changed = config.update(self._body())
                import adpbridge
                if "wake_word" in changed and adpbridge.BRIDGE is not None:
                    # every device switches now, not only after the restart's reconnect
                    adpbridge.BRIDGE.soon(adpbridge.BRIDGE.hub.set_wake_word(config.get("wake_word", "hey_jarvis")))
                restart = bool(set(changed) - config.LIVE_KEYS)
                self._json({"ok": True, "changed": changed, "restart": restart})
                if restart:
                    restart_soon()
            elif method == "POST" and path == "/api/hub/wakewords":
                self._json(wake_add(self._body()))
            elif method == "POST" and path == "/api/hub/wakewords/remove":
                name = str(self._body().get("name") or "")
                if name == config.get("wake_word", ""):
                    self._json({"error": "this is the wake word in use: choose another one first"})
                else:
                    try:
                        config.wake_remove(name)
                        self._json({"ok": True})
                    except ValueError as e:
                        self._json({"error": str(e)})
            elif method == "POST" and path == "/api/hub/plugins":
                self._json(plugin_change(self._body()))
            elif method == "POST" and re.fullmatch(r"/api/hub/arms/[a-z0-9]+/wake", path):
                sid = path.split("/")[4]
                if not h.arms or sid not in h.arms.info:
                    self._json({"error": "no such device"})
                elif not h.arms.can_wake(sid):
                    self._json({"error": "Remote wake is off on this PC or its MAC address is unknown"})
                else:
                    log.info("wake %s from the settings page", sid)
                    h.arms.wake_later(sid)
                    self._json({"ok": True})
            elif method == "POST" and re.fullmatch(r"/api/hub/arms/[a-z0-9]+/capability", path):
                b = self._body()
                try:
                    self._json(h.arms.set_capability(path.split("/")[4], str(b.get("id") or ""), bool(b.get("on"))))
                except (OSError, ValueError) as e:
                    self._json({"error": f"could not reach the device: {e}"[:200]})
            elif method == "POST" and path.startswith("/api/hub/arms/"):
                self._json(arms_action(h, path.rsplit("/", 1)[1], self._body()))
            elif method == "POST" and path == "/api/hub/voice":
                # The Aurora page's microphone (the PWA on the phone): one recorded request in
                # the browser's format, answered with text and speech.
                audio = self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 8_000_000))
                sat = sat or "phone"
                h.seen(sat, self.client_address[0], {})
                self._json(h.voice_request(audio, sat))
            elif method == "POST":
                body = self._body()
                sat = str(body.get("sat") or sat)
                # Any call tells the hub where the satellite is (after a hub restart the PC
                # was "unreachable" until its next heartbeat).
                h.seen(sat, self.client_address[0], {})
                if path == "/api/hub/wake":
                    session = h.wake(sat, body.get("score", 1.0), body.get("level", 0), bool(body.get("active")),
                                     bool(body.get("barge")))
                    self._json({"go": bool(session), "session": session})
                elif path == "/api/hub/ask":
                    text = str(body.get("text") or "")[:500]
                    image = None
                    if isinstance(body.get("image"), str) and body["image"]:
                        # a picture sent from the page (attached or pasted): a data URL or plain base64
                        import base64
                        try:
                            image = base64.b64decode(body["image"].split(",", 1)[-1])[:8 * 1024 * 1024]
                        except ValueError:
                            image = None
                    log.info("hub ask from %s (%s): %s%s", sat, self.client_address[0], text,
                             f" [+ image {len(image) // 1024} KB]" if image else "")
                    reply, _ = h.ask(text, sat, bool(body.get("followup")), image=image)
                    out = {"reply": reply}
                    if body.get("audio") or h.take_speak_here():
                        out["audio"] = h.tts_wav(reply, sat) if reply else None
                    elif reply:
                        h.live.phase(sat, "idle")
                    self._json(out)
                elif path == "/api/hub/panel":
                    # the home screen's panels (panels.py): a button or toggle, close, pin, a tapped popup, a timer
                    self._json(h.panel_op(body, sat or "ui"))
                elif path == "/api/hub/voice_volume":
                    # the home screen's slider (hub.set_voice_volume)
                    try:
                        self._json(h.set_voice_volume(body.get("volume")))
                    except (TypeError, ValueError):
                        self._json({"error": "volume is 0..100"}, 400)
                elif path == "/api/hub/hush":
                    h.hush(sat)
                    self._json({"ok": True})
                elif path == "/api/hub/schedule_remove":
                    ok = bool(h.scheduler and h.scheduler.remove(str(body.get("id") or "")))
                    log.info("schedule %s removed from the HUD: %s", body.get("id"), ok)
                    self._json({"ok": ok})
                elif path in ("/api/hub/schedule_update", "/api/hub/schedule_add"):
                    # The HUD's schedule editor: every field of the user's own schedules.
                    import schedule as schedule_mod
                    if not h.scheduler:
                        self._json({"error": "no scheduler"}, 503)
                        return True
                    try:
                        if path.endswith("add"):
                            t = body.get("template")
                            base = schedule_mod.templates()[int(t)] if t not in (None, "") else {}
                            f = {**base, **{k: body[k] for k in ("title", "do", "when") if body.get(k)}}
                            item = h.scheduler.add(f.get("title") or "", f.get("do") or "", f.get("when") or {})
                        else:
                            item = h.scheduler.update(str(body.get("id") or ""), body.get("fields") or {})
                        self._json({"ok": bool(item), "item": item})
                    except (ValueError, TypeError, IndexError, KeyError) as e:
                        self._json({"error": str(e)}, 400)
                elif path == "/api/hub/redact":
                    # The PC agent's screen reads go through here before Claude sees them.
                    text, block, seen = vault.zone_screen(str(body.get("text") or ""), str(body.get("window") or ""))
                    self._json({"text": vault.redact(text)[0], "private": block, "zone_seen": seen})
                elif path == "/api/hub/secret":
                    # Gone (2026-11-18): Aurora PC gets secrets only over ADP, inside a call or as the answer to
                    # a request the hub decides by the secret's own setting (docs/adp-v1-level2.md §4).
                    log.warning("old secret request from %s refused", self.client_address[0])
                    self._json({"error": "secrets travel over ADP only"}, 410)
                elif path == "/api/hub/ui_info":
                    log.info("aurora screen %s: %s", self.client_address[0], json.dumps(body)[:400])
                    self._json({"ok": True})
                elif path == "/api/hub/seen":
                    # The old HTTP arms' heartbeat: gone with their pairing (any key could name any server here).
                    import arms as arms_mod
                    self._json({"error": arms_mod.RETIRED}, 410)
                elif path == "/api/hub/agent":
                    h.agent_update(body)
                    self._json({"ok": True})
                elif path == "/api/hub/agent_stop":
                    self._json(h.stop_task(body.get("task")))
                elif path == "/api/hub/task_run":
                    pc = h.main_pc()
                    params = body.get("params") if isinstance(body.get("params"), dict) else None
                    self._json(h.pc_tool("agents_task_run", pc, name=str(body.get("name") or ""), params=params)
                               if pc and h.online(pc) else {"error": "the PC is not connected"})
                elif path == "/api/hub/task":
                    # A PC plugin started work in the background (aurora/task): listed until its announce.
                    h.task_started(str(body.get("goal") or "")[:400], str(body.get("kind") or "do"),
                                   body.get("task"), body.get("pc"))
                    self._json({"ok": True})
                elif path == "/api/hub/forget":
                    self._json({"ok": True, "cleared": h.forget(sat or "ui")})
                elif path == "/api/hub/phase":
                    h.live.phase(sat, str(body.get("phase") or ""))
                    self._json({"ok": True})
                elif path == "/api/hub/settings":
                    cam = {k: bool(body.pop(k)) for k in ("voice", "tracking") if k in body}
                    if cam:
                        # The camera's own switches live on the camera arm: through its setting tool.
                        import brain
                        server = brain.camera_server()
                        log.info("camera settings from the HUD (%s) to %s: %s", self.client_address[0], server, cam)
                        for k, v in cam.items():
                            if server:
                                mcphost.host().call(server, "setting", {"key": k, "on": v}, timeout=10)
                        if server:
                            mcphost.host().resources.pop((server, "aurora://state"), None)   # the HUD shows it at once
                    result = h.live.update_settings(body)
                    if ("stt_device" in body or "stt_model" in body or "stt_engine" in body):
                        import speech
                        if config.get("use_stt") is not False:
                            speech.configure(h.live.settings["stt_device"], h.live.settings["stt_model"],
                                             h.live.settings.get("stt_engine") or "auto", str(paths.STATE / "models"))
                    self._json(result)
                elif path == "/api/hub/stt":
                    # The HUD's speech recognition card: what is in use, what can be chosen.
                    import speech
                    import engines
                    self._json({"hub": speech.status(), "devices": h.stt_devices(), "order": h.stt_order(),
                                "engines": [{**engines.info(m), "available": _safe(m.available),
                                             "models": list(getattr(m, "MODELS", []))}
                                            for m in speech.engines().values()],
                                "settings": {k: h.live.settings.get(k) for k in
                                             ("stt_where", "stt_engine", "stt_device", "stt_model")}})
                elif path == "/api/hub/mic":
                    # The HUD's listening switch of one device (its own microphone setting).
                    sid, on = str(body.get("id") or ""), bool(body.get("on"))
                    threading.Thread(target=h.set_mic, args=(sid, on), daemon=True).start()
                    self._json({"ok": True})
                elif path == "/api/hub/announce":
                    text = str(body.get("text") or "")[:400]
                    log.info("hub announce from %s: %s", self.client_address[0], text)
                    def deliver(text=text, body=body):
                        if body.get("task"):
                            h.task_finished(text, str(body.get("result") or ""), body.get("task_id"))
                        h.announce(text, body.get("sat") or None, body.get("show"), task=bool(body.get("task")))
                    threading.Thread(target=deliver, daemon=True).start()
                    self._json({"ok": True})
                else:
                    self._send(404, b"not found", "text/plain")
            else:
                self._send(404, b"not found", "text/plain")
            return True

        def _public(self, method, path):
            """Without a key: the hub introduces itself, an arm asks to join, the first-start wizard."""
            h = hub.HUB
            if method == "GET" and path == "/hello":
                return self._json({"app": "aurora-hub", "name": config.get("assistant_name", "Aurora"),
                                   "setup": bool(config.get("setup_done"))}) or True
            if method == "POST" and path == "/api/arms/request":
                import arms as arms_mod
                return self._json({"error": arms_mod.RETIRED}, 410) or True
            if path.startswith("/api/screen/pair"):
                # A browser without a key asks to be added (screens.py); a screen that is in approves it.
                import screens
                if screens.STORE is None or not config.get("setup_done"):
                    return self._json({"error": "not ready"}, 503) or True
                if method == "POST" and path == "/api/screen/pair":
                    try:
                        return self._json(screens.STORE.request(self._body().get("name"),
                                                                self.client_address[0])) or True
                    except ValueError as e:
                        return self._json({"error": str(e)}, 429) or True
                if method == "GET" and path.count("/") == 4:
                    return self._json(screens.STORE.collect(path.rsplit("/", 1)[1],
                                                            self.headers.get("X-Pair-Poll"))) or True
                if method == "POST" and path.endswith("/cancel") and path.count("/") == 5:
                    return self._json(screens.STORE.cancel(path.split("/")[4],
                                                           self.headers.get("X-Pair-Poll"))) or True
                return self._json({"error": "unknown"}, 404) or True
            if path.startswith("/api/setup") and not config.get("setup_done"):
                import secrets
                if not secrets.compare_digest(str(self.headers.get("X-Setup-Code") or "").strip().upper(),
                                              setup_code() or "-"):
                    return self._json({"error": "setup code needed", "setup_code": True}, 403) or True
            if path == "/api/setup/llm_test" and method == "POST":
                if config.get("setup_done"):
                    return self._json({"error": "setup is done"}, 403) or True
                return self._json(llm_test(self._body())) or True
            if path == "/api/setup":
                if config.get("setup_done"):
                    return self._json({"error": "setup is done; use the settings with the hub key"}, 403) or True
                if method == "GET":
                    return self._json({"config": config.public(), "languages": config.language_labels(),
                                       "wake_words": config.wake_words()}) or True
                body = self._body()
                config.update({**body, "setup_done": True})
                SETUP_FILE.unlink(missing_ok=True)
                log.info("setup finished from %s", self.client_address[0])
                # The browser keeps the key: from now on the settings need it.
                self._json({"ok": True, "key": config.get("hub_token")})
                restart_soon()
                return True
            return False

        def _serve(self, handle):
            """Every request: the Host check (all but /hello), then its route; a body over its cap is a 413."""
            path = self._route()
            if path != "/hello" and not host_allowed(self.headers.get("Host")):
                log.info("refused a request for host %r from %s (DNS rebinding?); a name of the hub goes into "
                         "allowed_hosts", (self.headers.get("Host") or "")[:80], self.client_address[0])
                self.close_connection = True
                return self._json({"error": "unknown host name; add it to allowed_hosts in the hub's settings"}, 421)
            try:
                handle(path)
            except TooLarge:
                self._json({"error": "the request is too large"}, 413)

        def do_GET(self):
            self._serve(self._get)

        def do_POST(self):
            self._serve(self._post)

        def do_DELETE(self):
            self._serve(self._delete)

        def _get(self, path):
            if self._to_https(path):
                return
            if self._hub("GET", path) or self._public("GET", path):
                return
            if path == "/" or path == "/index.html":
                target = "/aurora" if config.get("setup_done") else "/setup"
                return self._send(302, b"", "text/plain", {"Location": target})
            if path in ("/aurora", "/settings") and not config.get("setup_done"):
                # a new hub has no screens and no key yet (an old tab, a bookmark): the wizard comes first
                return self._send(302, b"", "text/plain", {"Location": "/setup"})
            if path == "/setup" and config.get("setup_done"):
                return self._send(302, b"", "text/plain", {"Location": "/settings"})
            if path in ("/aurora", "/settings", "/setup"):
                page = web_page("hud" if path == "/aurora" else "settings")
                if page is None:
                    return self._send(503, b"The hub's pages are not built: cd web && npm ci && npm run build:hub",
                                      "text/plain; charset=utf-8")
                return self._file(page)
            if path.startswith("/assets/"):
                parts = path.split("/")                 # "", "assets", <app>, <file>
                f = web_asset(parts[2], parts[3]) if len(parts) == 4 else None
                return self._file(f) if f else self._send(404, b"not found", "text/plain")
            if path == "/logo.png":          # the shared components' logo (web/ui: Shell, Hero), as on Aurora PC
                return self._file(STATIC / "logo.png")
            if path == "/sw.js":
                # At the root, so it covers the whole app (notifications open /aurora).
                return self._file(STATIC / "sw.js")
            if path == "/aurora-ca.crt" and TLS_DIR.joinpath("ca.crt").exists():
                # Public: the home CA's certificate, opened on the phone to install it as a profile.
                return self._send(200, TLS_DIR.joinpath("ca.crt").read_bytes(), "application/x-x509-ca-cert",
                                  {"Content-Disposition": 'attachment; filename="aurora-ca.crt"'})
            # iOS looks for these at the root when the page is added to the home screen
            if path in ("/apple-touch-icon.png", "/apple-touch-icon-precomposed.png"):
                return self._file(STATIC / "aurora-180.png")
            if path == "/aurora.webmanifest":
                # iOS home screen apps do not share Safari's storage: with a valid key the
                # start URL carries it, so the installed app opens signed in.
                manifest = json.loads((STATIC / "aurora.webmanifest").read_text(encoding="utf-8"))
                manifest["name"] = manifest["short_name"] = config.get("assistant_name", "Aurora")
                key = self.query.get("k", "")
                if key and hub.HUB and hub.HUB.authorized(key):
                    manifest["start_url"] = "/aurora?k=" + urllib.parse.quote(key)
                return self._send(200, json.dumps(manifest).encode(), "application/manifest+json")
            if path.startswith("/static/"):
                return self._file(STATIC / pathlib.Path(path).name)
            self._send(404, b"not found", "text/plain")

        def _post(self, path):
            if self._hub("POST", path) or self._public("POST", path):
                return
            self._send(404, b"not found", "text/plain")

        def _delete(self, path):
            if self._hub("DELETE", path):
                return
            self._send(404, b"not found", "text/plain")

        def _sse(self, source, interval):
            """Old pages used a held-open EventSource; that hit the browser's
            6-connections-per-host limit. Send one event and close; EventSource
            reconnects after `retry` ms, so old pages keep working as polling."""
            body = f"retry: {int(interval * 1000)}\ndata: {json.dumps(source())}\n\n".encode()
            self._send(200, body, "text/event-stream", {"Connection": "close"})
            self.close_connection = True

    # HTTPS on the home network: iPhone Safari gives a page the microphone only over HTTPS. The
    # certificate is for the hub's address, signed by a small home CA that the user's devices trust
    # once (/aurora-ca.crt); no DNS or outside service involved.
    # With a certificate the hub has one port, HTTPS_PORT, for HTTPS and plain HTTP (Server.finish_request); the
    # plain HTTP port is opened as well only when HTTP_PORT is set on purpose. Without one: plain HTTP on `port`.
    if TLS_DIR.joinpath("server.crt").exists():
        import ssl
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(TLS_DIR / "server.crt", TLS_DIR / "server.key")
        tls = Server(("0.0.0.0", HTTPS_PORT), Handler)
        tls.tls = ctx
        log.info("listening on :%d (https, and plain http for older clients)", HTTPS_PORT)
        if not os.environ.get("HTTP_PORT"):
            tls.serve_forever()
            return
        threading.Thread(target=tls.serve_forever, name="https", daemon=True).start()

    server = Server(("0.0.0.0", port), Handler)
    log.info("listening on :%d", port)
    server.serve_forever()


# settings helpers -------------------------------------------------------------------------------

# The core on Settings > Services. Memory is not listed: it is the memory service's own part (Basic Memory).
BUILTIN_NAMES = {"schedule": ("Scheduler", "Reminders, routines, the morning briefing"),
                 "location": ("Location", "Being at home and the time to get home"),
                 "vault": ("Vault", "Passwords and private zones"),
                 "home": ("Home devices", "Home Assistant's own MCP server")}


def _wake_support(device_id):
    import adpbridge
    b = adpbridge.BRIDGE
    if b is None or device_id not in b.hub.devices:
        return "unknown"
    return b.hub.wake_support(device_id)


def wake_add(body):
    """Settings > Voice > Add a wake word: {"name", "label", "files": {file name: base64}}."""
    import base64
    import adpbridge
    name = str(body.get("name") or "").strip().lower()
    try:
        files = {str(k): base64.b64decode(str(v).split(",", 1)[-1]) for k, v in (body.get("files") or {}).items()}
        formats = config.wake_save(name, str(body.get("label") or "").strip(), files)
    except ValueError as e:
        return {"error": str(e)}
    if adpbridge.BRIDGE is not None and name == config.get("wake_word", ""):
        adpbridge.BRIDGE.soon(adpbridge.BRIDGE.hub.set_wake_word(name))     # the devices get the new files
    missing = [f for f in config.WAKE_FILES if f not in formats]
    return {"ok": True, "name": name, "formats": formats, "missing": missing}


def voice_page(h):
    """Settings > Voice: the three parts (wake word, speech recognition, the voice) and each device's place in them."""
    import adpbridge
    import engines
    import speech
    import tts
    devices = [d for d in h.device_list() if d.get("mic") is not None]
    pcs = []
    for d in (adpbridge.BRIDGE.voice_pcs() if adpbridge.BRIDGE is not None else []):
        row = dict(d)
        if d["online"]:
            try:
                row["status"] = adpbridge.BRIDGE.voice_admin(d["id"], {"op": "status"}, 10)
            except Exception as e:      # noqa: BLE001 - shown on its card
                row["error"] = str(e)[:200]
        pcs.append(row)
    return {
        "language": config.get("language", "en"), "languages": config.language_labels(),
        "wake": {"word": config.get("wake_word", "hey_jarvis"), "words": config.wake_words(),
                 "catalog": config.wake_catalog(),
                 # per device: can it listen for the chosen word (builtin | model | missing | unknown, §7.4.1)
                 "devices": [{**{k: d.get(k) for k in ("id", "name", "place", "kind", "online", "mic")},
                              "support": _wake_support(d.get("id"))} for d in devices]},
        "stt": {"hub": speech.status(), "devices": h.stt_devices(), "order": h.stt_order(), "label": h.stt_label(),
                "engines": [{**engines.info(m), "available": _safe(m.available), "models": list(getattr(m, "MODELS", []))}
                            for m in speech.engines().values()],
                "settings": {k: h.live.settings.get(k) for k in ("stt_where", "stt_engine", "stt_device", "stt_model",
                                                                 "stt_hotwords", "stt_keep")}},
        "tts": tts.status(),
        "pcs": pcs,
    }


def builtin_status():
    h = mcphost.host()
    return [{"id": n, "name": t, "summary": d, "running": n in h.names() and h.available(n)}
            for n, (t, d) in BUILTIN_NAMES.items()]


def plugin_install(fn):
    try:
        pid = fn()
    except installer.Exists as e:
        return {"error": f"A plugin with the id '{e}' already exists", "exists": str(e)}
    except installer.InstallError as e:
        return {"error": str(e)}
    return {"ok": True, "id": pid, "plugin": next(x for x in plugins_status() if x["id"] == pid)}


def services_status():
    """The services that come with the hub (docker compose) and whether they answer."""
    import socket

    def reachable(addr):
        hostport = re.sub(r"^\w+://", "", addr or "").split("/")[0]
        host, _, port = hostport.rpartition(":")
        try:
            with socket.create_connection((host or hostport, int(port or 80)), timeout=1):
                return True
        except (OSError, ValueError):
            return False
    # Which services this installation has (COMPOSE_PROFILES in aurora.conf); unknown means all.
    profiles = {x for x in os.environ.get("COMPOSE_PROFILES", "").split(",") if x}
    needs = {"stt": "whisper", "tts": "voice", "memory": "memory", "search": "search"}
    out = []
    for sid, title, engine, key, used in (
            ("stt", "Speech recognition", "Whisper", "stt", "Audio sent to the phone and the hub"),
            ("tts", "Speech", "Piper", "tts", "Spoken replies on the PC and the phone"),
            ("memory", "Memory", "Basic Memory", "memory_url", "Long-term notes and what Aurora knows about you"),
            ("search", "Web search", "SearXNG", "searxng", "Searching the internet, reading pages, the weather")):
        addr = config.get(key, "")
        row = {"id": sid, "title": title, "engine": engine, "address": addr, "key": key, "used_by": used,
               "installed": not profiles or needs[sid] in profiles,
               "on": config.get(f"use_{sid}") is not False, "reachable": reachable(addr)}
        if sid == "stt":
            # The hub recognises speech itself (faster-whisper in its own process) and sends it to a device's
            # graphics card when one offers it; the Whisper container is only the fallback without that engine.
            import speech
            st = speech.status()
            if st.get("engine") == "faster_whisper":
                h = hub.HUB
                row.update(engine="faster-whisper", installed=True, reachable=st.get("state") == "ready",
                           used_by=f"Now: {h.stt_label()}" if h else used)
        if sid == "tts":
            import tts
            now = tts.label()
            if now != "Piper":
                row["used_by"] = f"Now: {now} (Piper when it is off)"
        out.append(row)
    return out


def arm_preview(sid):
    """A camera's image now, for its card in Devices (through the camera's own look tool)."""
    import base64
    h = mcphost.host()
    if sid not in h.names():
        return None
    r = h.call(sid, "look", {}, timeout=15)
    if r["images"] and not r["error"]:
        return base64.b64decode(r["images"][-1][1])
    log.info("no preview from %s: %s", sid, r["text"][:200])
    return None


def llm_test(b):
    """Models the endpoint offers and a one-word answer, with the key typed now or the stored one."""
    url = (str(b.get("url") or "") or config.get("llm_url", "")).rstrip("/")
    key = str(b.get("key") or "") or config.get("llm_key", "")
    model = str(b.get("model") or "")
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {key}", "x-api-key": key,
               "anthropic-version": "2023-06-01"}
    out = {"models": []}
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{url}/models", headers=headers), timeout=15) as r:
            data = json.load(r)
        out["models"] = sorted({m.get("id") for m in data.get("data") or data.get("models") or [] if m.get("id")})
    except Exception as e:
        out["models_error"] = str(e)[:200]
    if model:
        body = {"model": model, "max_tokens": 10, "messages": [{"role": "user", "content": "Reply with the word OK."}]}
        t0 = time.time()
        try:
            req = urllib.request.Request(f"{url}/chat/completions", data=json.dumps(body).encode(), headers=headers)
            with urllib.request.urlopen(req, timeout=60) as r:
                reply = json.load(r)["choices"][0]["message"].get("content") or ""
            out.update(ok=True, ms=int((time.time() - t0) * 1000), reply=reply.strip()[:60])
        except Exception as e:
            detail = e.read().decode("utf-8", "replace")[:200] if hasattr(e, "read") else str(e)[:200]
            out.update(ok=False, error=detail)
    else:
        out["ok"] = bool(out["models"])
    return out


def ha_location():
    """The home's coordinates from Home Assistant's own settings."""
    url, token = config.get("ha_url", ""), config.get("ha_token", "")
    if not (url and token):
        return {"error": "Home Assistant is not connected"}
    try:
        req = urllib.request.Request(url.rstrip("/") + "/api/config", headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=10) as r:
            c = json.load(r)
    except Exception as e:
        return {"error": str(e)[:200]}
    return {"ok": True, "lat": c.get("latitude"), "lon": c.get("longitude"), "name": c.get("location_name")}


def plugins_status():
    state = mcphost.plugin_state()
    running = set(mcphost.host().names())
    out = []
    for pid, (m, folder, builtin) in sorted(mcphost.discover_plugins().items()):
        if builtin and m.get("core"):
            continue                    # part of a service (web search): it shows with the service, not as a plugin
        entry = state.get(pid, {})
        enabled = entry.get("enabled", builtin and m.get("default_enabled", True))
        srv = m.get("server") or {}
        out.append({"id": pid, "name": m.get("name") or pid, "version": m.get("version"),
                    "summary": m.get("summary") or m.get("description", ""), "builtin": builtin,
                    "category": m.get("category") or "", "service": m.get("service"),
                    "kind": "url" if srv.get("url") else "command",
                    "enabled": enabled, "running": pid in running and mcphost.host().available(pid),
                    "schema": m.get("settings") or {},
                    **dict(zip(("settings", "secrets_set"), mcphost.mask_settings(
                        m, {**mcphost.plugin_defaults(m), **(entry.get("settings") or {})})))})
    return out


def plugin_change(body):
    pid = str(body.get("id") or "")
    found = mcphost.discover_plugins().get(pid)
    if not found or (found[2] and found[0].get("core")):
        return {"error": "no such plugin"}
    state = mcphost.plugin_state()
    entry = state.setdefault(pid, {})
    if "enabled" in body:
        entry["enabled"] = bool(body["enabled"])
    if isinstance(body.get("settings"), dict):
        # A password field left empty keeps the saved password (the page never has it).
        entry["settings"] = mcphost.merge_settings(mcphost.discover_plugins()[pid][0], body["settings"],
                                                   entry.get("settings") or {})
    mcphost.save_plugin_state(state)
    mcphost.host().reload_plugins()
    log.info("hub plugin %s: %s", pid, "on" if entry.get("enabled", True) else "off")
    return {"ok": True, "plugin": next(x for x in plugins_status() if x["id"] == pid)}


def arms_action(h, action, body):
    if not h.arms:
        return {"error": "arms not running"}
    try:
        if action == "scan":
            return {"found": []}       # the old HTTP arms only; ADP devices ask to pair from their own page
        if action == "pair":
            return h.arms.pair(str(body.get("addr") or ""), int(body.get("port") or 8790))
        if action == "approve":
            req = h.arms.requests.get(str(body.get("id") or ""))
            if not req:
                return {"error": "no such request"}
            return h.arms.pair(req["addr"], req["port"], approved=True)
        if action == "reject":
            return {"ok": h.arms.requests.pop(str(body.get("id") or ""), None) is not None}
        if action == "remove":
            return {"ok": h.arms.remove(str(body.get("id") or ""))}
    except (OSError, ValueError) as e:
        return {"error": str(e)[:200]}
    return {"error": "unknown action"}
