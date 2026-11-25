"""Aurora PC's plugin steps for saved-task scripts (pc/agent.py host_request, manifest "script_tools"): only the
agents plugin may call them, only the tools a plugin lists, a secret value only in the fields the tool declares
secret; script-only tools are kept from the assistant. Run: python tools/test_script_tools.py"""

import os
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
os.environ["AURORA_HOME"] = tempfile.mkdtemp()
sys.path.insert(0, str(ROOT / "pc"))
import agent  # noqa: E402

fails = 0


def check(name, got, want=True):
    global fails
    ok = got == want
    fails += not ok
    print(("ok  " if ok else "FAIL"), name, "" if ok else f"-> {got!r}")


def refused(params, pid="agents"):
    try:
        agent.host_request(pid, "aurora/call_tool", params)
        return False
    except (PermissionError, RuntimeError) as e:
        return str(e)


STEAM = {"id": "steam", "script_tools": {"sign_in": {"secret": ["login", "password"]}, "not_playing": {},
                                         "open_page": {}}}


class Proc:
    def __init__(self, pid, manifest, tools):
        self.id, self.manifest, self.state = pid, manifest, "running"
        self.tools = [{"name": t, "description": t, "inputSchema": {"type": "object", "properties": {}}}
                      for t in tools]
        self.calls = []

    def request(self, method, params, timeout):
        self.calls.append((params["name"], params["arguments"], timeout))
        return {"content": [{"type": "text", "text": "{}"}]}


steam = Proc("steam", STEAM, ["sign_in", "not_playing", "open_page", "helper"])
agent.PLUGINS.found = {"steam": (STEAM, None, False), "agents": ({"id": "agents"}, None, True)}
agent.PLUGINS.procs = {"steam": steam}

agent.host_request("agents", "aurora/call_tool", {"plugin": "steam", "name": "sign_in", "timeout": 130,
                                                  "arguments": {"login": "a", "password": "b"},
                                                  "secret_args": ["login", "password"]})
check("the agents plugin calls a script tool, with its secret fields", steam.calls[-1][0], "sign_in")
check("a script tool may take longer than 120 s", steam.calls[-1][2], 130)
check("a tool that is not a script tool is refused",
      "not a script tool" in str(refused({"plugin": "steam", "name": "helper"})))
check("a secret into a field the tool does not declare secret is refused",
      "takes no secret value" in str(refused({"plugin": "steam", "name": "open_page", "secret_args": ["page"]})))
check("another plugin may not call script tools",
      "uses" in str(refused({"plugin": "steam", "name": "sign_in"}, pid="obs")))
listed = agent.host_request("agents", "aurora/script_tools", {})
check("the script tools are listed with their secret fields",
      (sorted(listed["steam"]), listed["steam"]["sign_in"]["secret"]),
      (["not_playing", "open_page", "sign_in"], ["login", "password"]))
check("script-only tools are kept from the assistant",
      [t["name"] for t in agent.PLUGINS.tools()], ["steam_helper"])
print("\nall passed" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
