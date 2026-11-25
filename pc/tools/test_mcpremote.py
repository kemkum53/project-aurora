"""mcpremote against a fake server on this machine: Streamable HTTP (JSON and event-stream answers, a session the
server forgets, a key in a header, 401) and the old HTTP+SSE transport.

    python pc/tools/test_mcpremote.py
"""
import json
import pathlib
import queue
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import mcpremote  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}: {got!r}" + ("" if ok else f" (want {want!r})"))


SESSIONS = {"n": 0, "live": set()}
SSE_OUT = queue.Queue()
NOTES = []


def answer(msg):
    m = msg.get("method")
    if m == "initialize":
        return {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "instructions": "a test server"}
    if m == "tools/list":
        return {"tools": [{"name": "echo", "description": "Echo", "annotations": {"readOnlyHint": True}}]}
    if m == "tools/call":
        return {"content": [{"type": "text", "text": msg["params"]["arguments"]["text"]}]}
    return {}


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, code, body=b"", ctype="application/json", headers=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        msg = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path.startswith("/msg"):                   # old SSE transport: the answer goes on the stream
            if "id" in msg:
                SSE_OUT.put({"jsonrpc": "2.0", "id": msg["id"], "result": answer(msg)})
            return self._send(202)
        if self.headers.get("Authorization") != "Bearer k":
            return self._send(401, b'{"error":"no"}')
        if msg.get("method") == "initialize":
            SESSIONS["n"] += 1
            sid = f"s{SESSIONS['n']}"
            SESSIONS["live"].add(sid)
            body = json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": answer(msg)}).encode()
            return self._send(200, body, headers={"Mcp-Session-Id": sid})
        sid = self.headers.get("Mcp-Session-Id")
        if sid not in SESSIONS["live"]:
            return self._send(404, b"{}")
        if "id" not in msg:
            return self._send(202)
        if msg["method"] == "tools/list":                  # an event stream: a notification first, then ours
            body = ("event: message\ndata: " + json.dumps({"jsonrpc": "2.0", "method": "notifications/message",
                                                            "params": {"data": "hi"}})
                    + "\n\ndata: " + json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": answer(msg)})
                    + "\n\n").encode()
            return self._send(200, body, "text/event-stream")
        return self._send(200, json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": answer(msg)}).encode())

    def do_DELETE(self):
        SESSIONS["live"].discard(self.headers.get("Mcp-Session-Id"))
        self._send(200)

    def do_GET(self):
        if self.path != "/sse":
            return self._send(404)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        self.wfile.write(b"event: endpoint\ndata: /msg?session=1\n\n")
        self.wfile.flush()
        while True:
            m = SSE_OUT.get()
            if m is None:
                return
            self.wfile.write(b"event: message\ndata: " + json.dumps(m).encode() + b"\n\n")
            self.wfile.flush()


srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
srv.daemon_threads = True
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_port}"
INIT = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}

r = mcpremote.Remote(base + "/mcp", "http", {"Authorization": "Bearer k"}, lambda m, p: NOTES.append(m), "t")
r.open()
init = r.request("initialize", INIT, 5)
r.notify("notifications/initialized")
check("initialize", (init["instructions"], r.sid, r.version), ("a test server", "s1", "2025-06-18"))
check("tools/list from an event stream", [t["name"] for t in r.request("tools/list", {}, 5)["tools"]], ["echo"])
threading.Event().wait(0.2)
check("notification on the stream", NOTES, ["notifications/message"])
SESSIONS["live"].clear()                                # the server restarted and forgot the session
out = r.request("tools/call", {"name": "echo", "arguments": {"text": "hello"}}, 5)
check("forgotten session started again", (out["content"][0]["text"], r.sid), ("hello", "s2"))
r.close()
check("closing ends the session", SESSIONS["live"], set())

bad = mcpremote.Remote(base + "/mcp", "http", {}, lambda m, p: None, "t")
try:
    bad.request("initialize", INIT, 5)
    check("401 is refused", False, True)
except mcpremote.RemoteError as e:
    check("401 says a key is needed", "asks for sign-in" in str(e), True)

old = mcpremote.Remote(base + "/sse", "sse", {}, lambda m, p: None, "t")
old.open(5)
check("old SSE endpoint", old.endpoint, base + "/msg?session=1")
old.request("initialize", INIT, 5)
old.notify("notifications/initialized")
out = old.request("tools/call", {"name": "echo", "arguments": {"text": "hi"}}, 5)
check("old SSE call", out["content"][0]["text"], "hi")
SSE_OUT.put(None)
old.close()

try:
    mcpremote.Remote("http://127.0.0.1:9/mcp", "http", {}, lambda m, p: None, "t").request("initialize", INIT, 3)
except mcpremote.RemoteError as e:
    check("unreachable says so", "could not be reached" in str(e), True)

srv.shutdown()
print("all passed" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
