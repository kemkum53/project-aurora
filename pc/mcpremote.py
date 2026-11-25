"""A remote MCP server (one with an address, not a command) for PluginProc: the same request / notify / close.

- "http": Streamable HTTP (MCP 2025-03-26 and later). Every message is a POST; the answer is JSON or a short
  event stream; the server's Mcp-Session-Id goes back on every later POST. A session the server forgot (404) is
  started again once, transparently.
- "sse": the old HTTP+SSE transport. A GET opens an event stream whose first "endpoint" event says where to POST;
  answers come back on that stream.

A 401 is a RemoteError with .status and .www (the WWW-Authenticate header): the plugin then signs in by OAuth
(mcpoauth). With reauth set, a refused token is refreshed once and the message sent again. Keys in headers come
from Aurora's vault (agent.resolve_secrets), never from disk.
"""

import json
import logging
import threading
import urllib.error
import urllib.parse
import urllib.request

log = logging.getLogger("mcpremote")
# Cloudflare's browser-signature rule (error 1010) answers Python's default "Python-urllib/3.x" with 403 before the
# server sees the request: a user's own MCP behind Cloudflare refused every key (2026-11-19).
USER_AGENT = "aurora-pc/1.0 (MCP client)"


class RemoteError(RuntimeError):
    def __init__(self, message, status=None, www=""):
        super().__init__(message)
        self.status, self.www = status, www


def _events(resp):
    """(event, data) pairs from a text/event-stream response, as they arrive."""
    event, data = "message", []
    for raw in resp:
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        if not line:
            if data:
                yield event, "\n".join(data)
            event, data = "message", []
        elif line.startswith(":"):
            continue
        elif line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].lstrip())
    if data:
        yield event, "\n".join(data)


def _http_error(e, url):
    try:
        body = e.read(400).decode("utf-8", "replace")
    except Exception:
        body = ""
    host = urllib.parse.urlsplit(url).netloc
    if e.code == 403 and (e.headers.get("Server") or "").lower() == "cloudflare" and "error-10" in body:
        # Cloudflare's own rule, before the server: not a key problem (the key was never checked)
        return RemoteError(f"{host}: Cloudflare blocked the request before it reached the server ({body.split('error-')[1][:4]}); "
                           "check the security rule in Cloudflare", e.code)
    if e.code in (401, 403):
        return RemoteError(f"{host} asks for sign-in (HTTP {e.code})", e.code, e.headers.get("WWW-Authenticate") or "")
    return RemoteError(f"HTTP {e.code} {e.reason}: {body}".strip(), e.code)


class Remote:
    def __init__(self, url, transport, headers, on_notification, name="", reauth=None):
        self.url, self.transport, self.headers = url, transport, dict(headers or {})
        self.reauth = reauth             # () -> bool: a fresh token is in self.headers, send again
        self.on_notification, self.name = on_notification, name
        self.sid = None                  # Mcp-Session-Id
        self.version = None              # MCP-Protocol-Version after initialize
        self.init = None                 # the initialize params, to start a forgotten session again
        self.ids = iter(range(1, 1 << 62))
        self.closed = False
        # the old SSE transport
        self.endpoint, self.stream, self.waiting = None, None, {}
        self.ready = threading.Event()

    # -- the API PluginProc uses ------------------------------------------------------------------

    def open(self, timeout=30):
        if self.transport == "sse":
            threading.Thread(target=self._listen, name=f"mcp-sse-{self.name}", daemon=True).start()
            if not self.ready.wait(timeout) or not self.endpoint:
                raise RemoteError(self._sse_error or "the server did not send its connection address (SSE endpoint)")

    def request(self, method, params, timeout=60):
        if self.closed:
            raise RemoteError("connection closed")
        if method == "initialize":
            self.init = params
        msg = {"jsonrpc": "2.0", "id": next(self.ids), "method": method, "params": params}
        out = self._sse_request(msg, timeout) if self.transport == "sse" else self._post(msg, timeout)
        if method == "initialize" and isinstance(out, dict):
            self.version = (out.get("result") or {}).get("protocolVersion")
        if out is None:
            raise RemoteError(f"{method}: no answer")
        if "error" in out:
            raise RemoteError(str(out["error"])[:300])
        return out.get("result")

    def notify(self, method, params=None):
        msg = {"jsonrpc": "2.0", "method": method, **({"params": params} if params else {})}
        if self.transport == "sse":
            self._post_to(self.endpoint, msg, 15)
        else:
            self._post(msg, 15)

    def close(self):
        self.closed = True
        if self.transport == "http" and self.sid:
            try:                                                   # the spec's way to end a session
                urllib.request.urlopen(urllib.request.Request(self.url, headers=self._headers(), method="DELETE"),
                                       timeout=5).close()
            except Exception:
                pass
        if self.stream is not None:
            try:
                self.stream.close()
            except Exception:
                pass
        for slot in list(self.waiting.values()):
            slot[0].set()

    # -- Streamable HTTP --------------------------------------------------------------------------

    def _headers(self, extra=None):
        h = {"Accept": "application/json, text/event-stream", "User-Agent": USER_AGENT, **self.headers, **(extra or {})}
        if self.sid:
            h["Mcp-Session-Id"] = self.sid
        if self.version:
            h["MCP-Protocol-Version"] = self.version
        return h

    def _post(self, msg, timeout, again=True):
        req = urllib.request.Request(self.url, json.dumps(msg, ensure_ascii=False).encode("utf-8"),
                                     self._headers({"Content-Type": "application/json"}), method="POST")
        try:
            resp = urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            if e.code == 401 and again and self.reauth is not None and self.reauth():
                return self._post(msg, timeout, again=False)
            if e.code == 404 and self.sid and again and self.init is not None and msg.get("method") != "initialize":
                log.info("%s: the session ended on the server, starting a new one", self.name)
                self.sid, self.version = None, None
                self.request("initialize", self.init, timeout)
                self.notify("notifications/initialized")
                return self._post(msg, timeout, again=False)
            raise _http_error(e, self.url) from None
        except urllib.error.URLError as e:
            raise RemoteError(f"{urllib.parse.urlsplit(self.url).netloc} could not be reached: {e.reason}") from None
        with resp:
            self.sid = resp.headers.get("Mcp-Session-Id") or self.sid
            if "id" not in msg or resp.status == 202:
                return None
            ctype = resp.headers.get("Content-Type", "")
            if "text/event-stream" in ctype:
                for _, data in _events(resp):
                    try:
                        m = json.loads(data)
                    except ValueError:
                        continue
                    if isinstance(m, dict) and m.get("id") == msg["id"] and ("result" in m or "error" in m):
                        return m
                    if isinstance(m, dict) and "method" in m and "id" not in m:
                        self._note(m)
                return None
            body = resp.read()
            if not body:
                return None
            m = json.loads(body)
            if isinstance(m, list):                                  # a batch: ours is in it
                m = next((x for x in m if isinstance(x, dict) and x.get("id") == msg["id"]), None)
            return m

    def _note(self, m):
        threading.Thread(target=self.on_notification, args=(m["method"], m.get("params") or {}), daemon=True).start()

    # -- the old HTTP+SSE transport ---------------------------------------------------------------

    _sse_error = None

    def _listen(self):
        req = urllib.request.Request(self.url, headers={"User-Agent": USER_AGENT, **self.headers,
                                                         "Accept": "text/event-stream"})
        try:
            self.stream = urllib.request.urlopen(req, timeout=60)
            for event, data in _events(self.stream):
                if event == "endpoint":
                    self.endpoint = urllib.parse.urljoin(self.url, data.strip())
                    self.ready.set()
                    continue
                try:
                    m = json.loads(data)
                except ValueError:
                    continue
                if not isinstance(m, dict):
                    continue
                if m.get("id") in self.waiting:
                    slot = self.waiting[m["id"]]
                    slot[1] = m
                    slot[0].set()
                elif "method" in m and "id" not in m:
                    self._note(m)
        except urllib.error.HTTPError as e:
            self._sse_error = str(_http_error(e, self.url))
        except Exception as e:
            if not self.closed:
                self._sse_error = f"connection lost: {e}"
                log.warning("%s: event stream ended: %s", self.name, e)
        finally:
            self.ready.set()
            self.closed = True
            for slot in list(self.waiting.values()):
                slot[0].set()

    def _post_to(self, url, msg, timeout):
        req = urllib.request.Request(url, json.dumps(msg, ensure_ascii=False).encode("utf-8"),
                                     {"User-Agent": USER_AGENT, **self.headers, "Content-Type": "application/json"},
                                     method="POST")
        try:
            urllib.request.urlopen(req, timeout=timeout).close()
        except urllib.error.HTTPError as e:
            raise _http_error(e, url) from None
        except urllib.error.URLError as e:
            raise RemoteError(f"{urllib.parse.urlsplit(url).netloc} could not be reached: {e.reason}") from None

    def _sse_request(self, msg, timeout):
        slot = [threading.Event(), None]
        self.waiting[msg["id"]] = slot
        try:
            self._post_to(self.endpoint, msg, timeout)
            if not slot[0].wait(timeout):
                raise RemoteError(f"no answer within {timeout} s")
        finally:
            self.waiting.pop(msg["id"], None)
        if slot[1] is None:
            raise RemoteError(self._sse_error or "connection lost")
        return slot[1]
