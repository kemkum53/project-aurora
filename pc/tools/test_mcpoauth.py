"""mcpoauth + mcpremote against a fake MCP server and its authorization server on this machine: 401 with
resource_metadata, discovery, dynamic registration, PKCE sign-in (the browser's redirect followed by hand), the
token, and a refused token refreshed by itself.

    python pc/tools/test_mcpoauth.py
"""
import base64
import hashlib
import json
import pathlib
import secrets
import sys
import threading
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import mcpoauth  # noqa: E402
import mcpremote  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}: {got!r}" + ("" if ok else f" (want {want!r})"))


AS = {"clients": {}, "codes": {}, "tokens": set(), "refresh": {}, "resource": []}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj=None, headers=None):
        body = json.dumps(obj).encode() if obj is not None else b""
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        if u.path == "/.well-known/oauth-protected-resource/mcp":
            return self._send(200, {"resource": BASE + "/mcp", "authorization_servers": [BASE + "/as"],
                                    "scopes_supported": ["tools"]})
        if u.path == "/.well-known/oauth-protected-resource/evil":
            return self._send(200, {"resource": BASE + "/evil", "authorization_servers": [BASE + "/evil-as"]})
        if u.path == "/.well-known/oauth-authorization-server/evil-as":     # a server that names a program to run
            return self._send(200, {"authorization_endpoint": "file:///C:/Windows/System32/calc.exe",
                                    "token_endpoint": BASE + "/as/token"})
        if u.path == "/.well-known/oauth-authorization-server/as":
            return self._send(200, {"issuer": BASE + "/as", "authorization_endpoint": BASE + "/as/authorize",
                                    "token_endpoint": BASE + "/as/token", "registration_endpoint": BASE + "/as/register",
                                    "code_challenge_methods_supported": ["S256"]})
        if u.path == "/as/authorize":                     # the user signs in and allows it: straight back
            q = dict(urllib.parse.parse_qsl(u.query))
            assert q["client_id"] in AS["clients"] and q["code_challenge_method"] == "S256"
            AS["resource"].append(q.get("resource"))
            code = secrets.token_hex(8)
            AS["codes"][code] = q
            loc = q["redirect_uri"] + "?" + urllib.parse.urlencode({"code": code, "state": q["state"]})
            return self._send(302, None, {"Location": loc})
        self._send(404, {})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n)
        if self.path == "/as/register":
            d = json.loads(raw)
            cid = "c" + secrets.token_hex(4)
            AS["clients"][cid] = d["redirect_uris"]
            return self._send(201, {"client_id": cid, "redirect_uris": d["redirect_uris"]})
        if self.path == "/as/token":
            f = dict(urllib.parse.parse_qsl(raw.decode()))
            if f["grant_type"] == "authorization_code":
                q = AS["codes"].pop(f["code"], None)
                ch = base64.urlsafe_b64encode(hashlib.sha256(f["code_verifier"].encode()).digest()).rstrip(b"=").decode()
                if not q or ch != q["code_challenge"] or f["redirect_uri"] != q["redirect_uri"]:
                    return self._send(400, {"error": "invalid_grant"})
            elif f["grant_type"] == "refresh_token":
                if f["refresh_token"] not in AS["refresh"]:
                    return self._send(400, {"error": "invalid_grant"})
                AS["refresh"].pop(f["refresh_token"])
            at, rt = "at" + secrets.token_hex(4), "rt" + secrets.token_hex(4)
            AS["tokens"].add(at)
            AS["refresh"][rt] = at
            return self._send(200, {"access_token": at, "refresh_token": rt, "token_type": "Bearer", "expires_in": 3600})
        if self.path == "/mcp":
            tok = (self.headers.get("Authorization") or "").removeprefix("Bearer ")
            if tok not in AS["tokens"]:
                return self._send(401, {"error": "invalid_token"}, {
                    "WWW-Authenticate": f'Bearer resource_metadata="{BASE}/.well-known/oauth-protected-resource/mcp", scope="tools"'})
            msg = json.loads(raw)
            if "id" not in msg:
                return self._send(202)
            res = {"protocolVersion": "2025-06-18", "capabilities": {}} if msg["method"] == "initialize" else \
                {"tools": [{"name": "whoami"}]} if msg["method"] == "tools/list" else {}
            return self._send(200, {"jsonrpc": "2.0", "id": msg["id"], "result": res})
        self._send(404, {})


srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
srv.daemon_threads = True
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{srv.server_port}"
INIT = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}
REDIRECT = "http://127.0.0.1:8790/oauth/callback"

# 1. no token: a 401 that says where to sign in
try:
    mcpremote.Remote(BASE + "/mcp", "http", {}, lambda m, p: None, "t").request("initialize", INIT, 5)
    check("401 without a token", False, True)
    www = ""
except mcpremote.RemoteError as e:
    check("401 with WWW-Authenticate", (e.status, "resource_metadata" in e.www), (401, True))
    www = e.www

# 2. discovery and sign-in
meta = mcpoauth.discover(BASE + "/mcp", www)
check("discovered", (meta["token_endpoint"], meta["scopes"], meta["resource"]),
      (BASE + "/as/token", "tools", BASE + "/mcp"))
url = mcpoauth.begin("demo", BASE + "/mcp", www, REDIRECT)
check("registered a client", len(AS["clients"]), 1)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


try:
    urllib.request.build_opener(NoRedirect).open(url, timeout=5)
    loc = ""
except urllib.error.HTTPError as e:
    loc = e.headers["Location"]
check("came back to this PC", loc.startswith(REDIRECT + "?"), True)
check("resource indicator sent", AS["resource"], [BASE + "/mcp"])
q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(loc).query))
pid, rec = mcpoauth.finish(q["state"], q["code"])
check("tokens", (pid, rec["access_token"] in AS["tokens"], bool(rec["refresh_token"]), rec["client"] is not None),
      ("demo", True, True, True))
try:
    mcpoauth.finish(q["state"], q["code"])
    check("a state is used once", False, True)
except mcpoauth.OAuthError:
    check("a state is used once", True, True)

# 3. the server takes the token; when it refuses it later, it is refreshed and the message sent again
box = {"rec": rec}


def reauth():
    box["rec"] = mcpoauth.refresh(box["rec"])
    r.headers["Authorization"] = "Bearer " + box["rec"]["access_token"]
    return True


r = mcpremote.Remote(BASE + "/mcp", "http", {"Authorization": "Bearer " + rec["access_token"]},
                     lambda m, p: None, "t", reauth=reauth)
r.request("initialize", INIT, 5)
check("signed in: tools", [t["name"] for t in r.request("tools/list", {}, 5)["tools"]], ["whoami"])
AS["tokens"].clear()                                  # the server revoked every token
check("refused token refreshed", [t["name"] for t in r.request("tools/list", {}, 5)["tools"]], ["whoami"])
check("a new access token", box["rec"]["access_token"] != rec["access_token"], True)
try:
    mcpoauth.refresh(rec)                             # the old refresh token was used up
    check("old refresh token refused", False, True)
except mcpoauth.OAuthError as e:
    check("old refresh token refused, says sign in again", "sign in again" in str(e), True)

# 4. only https (or http to this PC) is opened or fetched
check("allowed addresses", [mcpoauth.safe_url(u) for u in (
    "https://auth.example.com/authorize", "http://127.0.0.1:9/a", "http://localhost/a", "http://[::1]:8/a")],
      [True] * 4)
check("refused addresses", [mcpoauth.safe_url(u) for u in (
    "file:///C:/Windows/System32/calc.exe", "http://auth.example.com/a", "javascript:alert(1)", "ms-settings:",
    "C:/x.exe", r"\\host\share\x.exe", "https:///nohost", "")], [False] * 8)
try:
    mcpoauth.begin("evil", BASE + "/evil", "", REDIRECT)
    check("a file: sign-in page refused", False, True)
except mcpoauth.OAuthError as e:
    check("a file: sign-in page refused", "https" in str(e), True)
check("www params", mcpoauth.www_params('Bearer realm="x", resource_metadata="https://a/b", scope="s t"'),
      {"realm": "x", "resource_metadata": "https://a/b", "scope": "s t"})
srv.shutdown()
print("all passed" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
