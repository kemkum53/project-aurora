"""Hub plugins asking the hub (aurora_plugin's p.host(): secrets, settings, another plugin's tool), runs_on, and the
tools a PC on the hub's own computer offers once. No LLM, no network. Run: python tools/test_plugin_host.py"""
import json
import os
import pathlib
import sys
import tempfile

from cryptography.fernet import Fernet

ROOT = pathlib.Path(__file__).resolve().parent.parent
tmp = pathlib.Path(tempfile.mkdtemp())
(tmp / "vault.key").write_bytes(Fernet.generate_key())
os.environ.update({"AURORA_PLUGINS": str(tmp / "plugins"), "AURORA_PLUGIN_STATE": str(tmp / "plugins.json"),
                   "VAULT_KEY_FILE": str(tmp / "vault.key"), "VAULT_FILE": str(tmp / "vault.enc"),
                   "MCP_CONFIG": str(tmp / "mcp.json"), "STATE_DIR": str(tmp / "state")})
sys.path[:0] = [str(ROOT / "hub" / "app"), str(ROOT / "packages" / "plugin")]
import mcphost  # noqa: E402

failed = 0


def check(name, got, want):
    global failed
    ok = got == want
    failed += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}: {got!r}" + ("" if ok else f" (want {want!r})"))


def plugin(pid, manifest, code):
    d = tmp / "plugins" / pid
    d.mkdir(parents=True)
    (d / "plugin.json").write_text(json.dumps({"id": pid, "name": pid, "version": "0.1.0",
                                               "server": {"command": "python", "args": ["server.py"]}, **manifest}))
    (d / "server.py").write_text(code, encoding="utf-8")


plugin("helper", {}, '''
from aurora_plugin import Plugin
p = Plugin()

@p.tool("Twice a number.", {"n": {"type": "integer"}}, required=["n"])
def twice(n):
    return {"twice": n * 2}

p.run()
''')
plugin("demo", {"uses": ["helper"], "settings": {"type": "object", "properties": {"mode": {"type": "string"}}}}, '''
from aurora_plugin import Plugin
p = Plugin()

@p.tool("Everything the hub answers.")
def all_of_it():
    out = {}
    p.put_secret("token", "s3cret-value")
    out["secret"] = p.get_secret("token")
    out["missing"] = p.get_secret("nothing")
    p.save_settings({"mode": "fast"})
    out["setting"] = p.settings.get("mode")
    out["helper"] = p.call_tool("helper", "twice", {"n": 21})
    for bad in (lambda: p.save_settings({"nope": 1}), lambda: p.call_tool("other", "x", {})):
        try:
            bad()
            out.setdefault("refused", []).append(False)
        except RuntimeError as e:
            out.setdefault("refused", []).append(str(e)[:40])
    return out

p.run()
''')
plugin("pconly", {"runs_on": ["pc"]}, "")
state = {pid: {"enabled": True} for pid in ("helper", "demo", "pconly")}
mcphost.save_plugin_state(state)

found = mcphost.discover_plugins()
check("a PC-only plugin is not loaded on the hub", "pconly" in found, False)
check("runs_on left out: both", mcphost.runs_on({}), ["hub", "pc"])

host = mcphost.Host({k: v for k, v in mcphost.plugin_servers().items() if k in ("helper", "demo")})
mcphost.host = lambda: host                 # host_request's call_tool reaches the other plugin through it
r = host.call("demo", "all_of_it", {}, timeout=60)
check("the call worked", r["error"], False)
out = json.loads(r["text"]) if not r["error"] else {}
check("its own secret back", out.get("secret"), "s3cret-value")
check("a secret it never put", out.get("missing"), None)
check("its setting kept", out.get("setting"), "fast")
check("the setting in plugins.json", mcphost.plugin_state()["demo"]["settings"], {"mode": "fast"})
check("another plugin's tool (in uses)", out.get("helper"), {"twice": 42})
check("a setting it does not have, a plugin not in uses: refused",
      [bool(x) and x is not False for x in out.get("refused", [])], [True, True])

import vault  # noqa: E402
check("the secret is named after the plugin", vault.vault().get("demo_token"), "s3cret-value")
check("removing the plugin forgets its secrets", mcphost.forget_plugin_secrets("demo"), ["demo_token"])
check("gone from the vault", vault.vault().get("demo_token"), None)

import installer  # noqa: E402
try:
    installer._place(tmp / "plugins" / "pconly")
    check("installing a PC-only plugin on the hub is refused", False, True)
except installer.InstallError as e:
    check("installing a PC-only plugin on the hub is refused", "not the hub" in str(e), True)

# one computer for both: a PC that talks from a loopback address offers the hub's own plugins once
import adpbridge  # noqa: E402


class FakeHub:
    def __init__(self, addr):
        self.addr = addr

    def address(self, _):
        return self.addr


class FakeBridge:
    is_pc = staticmethod(lambda did: True)

    def __init__(self, addr):
        self.hub = FakeHub(addr)


check("a PC on this computer: the hub's plugins are twins",
      adpbridge.Bridge.twin_plugins(FakeBridge("127.0.0.1"), "pc") >= {"helper", "demo"}, True)
check("a PC elsewhere: none", adpbridge.Bridge.twin_plugins(FakeBridge("192.0.2.77"), "pc"), set())
for s in host.servers.values():
    s.close()
print("all passed" if not failed else f"{failed} FAILED")
sys.exit(1 if failed else 0)
