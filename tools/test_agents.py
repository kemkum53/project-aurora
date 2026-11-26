"""The agents plugin: which agent runs a task (never asked: the default, else Claude Code, then Codex), project folders, and a
Codex task end to end with a fake codex (its JSON events, the steps file, a correction resuming the session).
Run from pc/:
    cd pc && python -I ../tools/test_agents.py"""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, ".")
import lang  # noqa: E402

lang._file = lambda: None           # the language is this test's, never the one this PC's Aurora keeps
lang.set_code("en", save=False)
TMP = pathlib.Path(tempfile.mkdtemp())
os.environ["AURORA_HOME"] = str(TMP / "home")
(TMP / "home").mkdir()
os.environ.setdefault("AURORA_PLUGIN_ID", "agents")
sys.path.insert(0, "plugins/agents")
sys.path.insert(0, "../packages/plugin")        # the plugin kit, as the app puts it on the path
import server  # noqa: E402

REAL_RUN_TASK = server.run_task
fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(("ok  " if ok else "FAIL") + f" {name}: {got!r}" + ("" if ok else f" (want {want!r})"))


# which agent ------------------------------------------------------------------------------------------------
here = {"claude": "C:/claude.exe", "codex": "C:/codex.exe"}
server._exe = lambda a: here.get(a)
server.S["agent"] = ""
check("two agents, no default: Claude Code, no question", server.pick_agent(), ("claude", None))
check("the one the user named", server.pick_agent("codex")[0], "codex")
check("named by its maker's name", server.pick_agent("ChatGPT")[0], "codex")
server.S["agent"] = "codex"
check("the default", server.pick_agent()[0], "codex")
here.pop("codex")
check("default not installed, one left: that one", server.pick_agent()[0], "claude")
check("asked for one not installed", "error" in server.pick_agent("codex")[1], True)
here.clear()
check("none installed", server.pick_agent()[1]["error"], "no_agent")
here.update(claude="C:/claude.exe", codex="C:/codex.exe")
server.S["agent"] = ""

saved, started = [], []
server.p.save_settings = lambda v: (saved.append(v), server.S.update(v))
server.run_task = lambda goal, kind, project, label, agent: started.append(agent) or {"ok": True, "task": "t"}
server.task("do", "open the mail", label="Mail", agent="codex", make_default=True)
check("make_default keeps the choice", (saved, started[-1], server.S["agent"]),
      ([{"agent": "codex"}], "codex", "codex"))
server.task("do", "open the mail", label="Mail")
check("then it is used without asking", started[-1], "codex")
server.S["agent"] = ""
server.task("do", "open the mail", label="Mail")
check("no default: it starts at once", started[-1], "claude")

# a plugin that offers itself as an agent (a coding-chat app's plugin: project work in its chat)
chatdir = TMP / "plugins" / "devchat"
chatdir.mkdir(parents=True)
(chatdir / "plugin.json").write_text(json.dumps({"id": "devchat", "name": "Dev Chat", "provides_agent": {
    "title": "Dev Chat", "tool": "run_project", "kinds": ["project"]}}))
server.p.enabled_plugins = lambda: {"devchat": str(chatdir), "agents": "plugins/agents"}
check("project work: Dev Chat can do it", sorted(server.agents_for("project")), ["claude", "codex", "devchat"])
check("other work: it cannot", sorted(server.agents_for("do")), ["claude", "codex"])
check("project work without a default: still Claude Code", server.pick_agent(None, "project")[0], "claude")
check("named by its title", server.pick_agent("dev chat", "project")[0], "devchat")
handed = []
server.p.call_tool = lambda pid, tool, args, timeout=20: handed.append((pid, tool, args)) or {"ok": True, "task": "devchat-1"}
r = server.task("project", "add a login page", project="shop-site", label="Shop login", agent="devchat", make_default=True)
check("handed to the plugin's tool", (handed[-1][:2], handed[-1][2]["goal"], r.get("task")),
      (("devchat", "run_project"), "add a login page", "devchat-1"))
check("projects keep their own default", (saved[-1], server.S.get("agent")), ({"project_agent": "devchat"}, ""))
check("then projects go there without asking", server.pick_agent(None, "project")[0], "devchat")
check("and other work keeps its own", server.pick_agent(None, "do")[0], "claude")
server.S["project_agent"] = ""
server.p.enabled_plugins = lambda: {}
server.run_task = REAL_RUN_TASK

# project folders ----------------------------------------------------------------------------------------
projects, other = TMP / "Projects", TMP / "work"
(projects / "08-print-tracker").mkdir(parents=True)
(projects / "08-print-tracker" / "app.py").write_text("x")
(projects / "09-shop-site").mkdir()                               # empty: the real one is elsewhere
(other / "shop-site").mkdir(parents=True)
(other / "shop-site" / "index.html").write_text("x")
(other / "aurora" / "packages" / "plugin").mkdir(parents=True)
(other / "aurora" / "packages" / "plugin" / "aurora_plugin.py").write_text("x")    # Aurora's own code: never a project
server.PROJECTS, server.ROOTS = projects, [other]
check("numbered folder by its name", server.project_dir("print tracker"), (projects / "08-print-tracker", False))
check("by its number", server.project_dir("08")[0], projects / "08-print-tracker")
check("empty numbered folder loses to the one with code", server.project_dir("shop-site")[0], other / "shop-site")
check("the list", server.project_dirs(), ["08-print-tracker", "shop-site"])
path, created = server.project_dir("new idea")
check("a new one is numbered next", (path.name, created), ("10-new-idea", True))

# Codex events -> steps, MCP config -> -c ----------------------------------------------------------------
step = server._codex_step
check("command", step({"type": "item.started", "item": {"type": "command_execution", "command": "npm test\nx"}}),
      {"label": "Command", "detail": "npm test"})
check("desk tool", step({"type": "item.started", "item": {"type": "mcp_tool_call", "server": "desk", "tool": "click",
                                                          "arguments": {"text": "Send"}}}),
      {"label": "Clicking", "detail": "Send"})
check("file change", step({"type": "item.completed",
                           "item": {"type": "file_change", "changes": [{"path": "C:/p/src/app.py", "kind": "update"}]}}),
      {"label": "Editing", "detail": "app.py"})
check("message", step({"type": "item.completed", "item": {"type": "agent_message", "text": " Done. "}}),
      {"label": "Note", "detail": "Done."})
check("reasoning is not a step", step({"type": "item.completed", "item": {"type": "reasoning", "text": "hm"}}), None)
mcp = TMP / "mcp.json"
mcp.write_text(json.dumps({"mcpServers": {"desk": {"command": "py", "args": ["-m", "desk"], "env": {"A": "1"}},
                                          "mem": {"type": "http", "url": "http://x/mcp", "headers": {"K": "v"}}}}))
flags = server._codex_mcp([str(mcp)], ["mcp__desk__click", "Bash"])
check("MCP servers as -c", [f for f in flags if f != "-c"], [
    'mcp_servers.desk.command="py"', 'mcp_servers.desk.args=["-m", "desk"]', 'mcp_servers.desk.env={"A" = "1"}',
    "mcp_servers.desk.startup_timeout_sec=90", "mcp_servers.desk.tool_timeout_sec=900",
    'mcp_servers.desk.disabled_tools=["click"]',
    'mcp_servers.mem.url="http://x/mcp"', 'mcp_servers.mem.http_headers={"K" = "v"}',
    "mcp_servers.mem.startup_timeout_sec=90", "mcp_servers.mem.tool_timeout_sec=900"])
check("both transcript formats", [len(server._line_steps(json.dumps(x))) for x in (
    {"at": "t", "label": "Command", "detail": "ls"},
    {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "input": {"command": "ls"}}]}},
    {"type": "user"})], [1, 1, 0])

# a Codex task end to end, with a fake codex ----------------------------------------------------------------
FAKE = TMP / "fake_codex.py"
CALLS = TMP / "calls.jsonl"
FAKE.write_text(r'''
import json, sys, time
args = sys.argv[2:]
prompt = sys.stdin.read()
open(sys.argv[1], "a").write(json.dumps({"args": args[:4], "prompt": prompt[:80],
    "instructions": any(a.startswith("developer_instructions=") for a in args)}) + "\n")
say = lambda **e: print(json.dumps(e), flush=True)
say(type="thread.started", thread_id="th-1")
say(type="item.started", item={"type": "command_execution", "command": "dir"})
if "STOP." not in prompt and "slow" in prompt:
    time.sleep(30)                  # stopped by the correction before this ends
say(type="item.completed", item={"type": "agent_message", "text": "Working on it."})
say(type="item.completed", item={"type": "agent_message", "text": "The mail is sent to Ali."})
''')
real_popen = subprocess.Popen


def popen(cmd, *a, **kw):
    if cmd and cmd[0] == "FAKE-CODEX":
        cmd = [sys.executable, str(FAKE), str(CALLS), *cmd[1:]]
    return real_popen(cmd, *a, **kw)


server.subprocess.Popen = popen
server._exe = lambda a: "FAKE-CODEX" if a == "codex" else None
server.logins.status = lambda pid=None: {}
server.WORK = TMP / "home" / "work"
server.WORK.mkdir(parents=True)
said = []
server.p.notify = lambda method, params: said.append((method, params))
server.p.progress = lambda *a, **k: None
server.p.task_started = lambda *a, **k: None
server.p.can = lambda c: True


def wait_done(tid, timeout=40):
    end = time.time() + timeout
    while time.time() < end and server._tasks[tid]["state"] == "running":
        time.sleep(0.2)
    return server._tasks[tid]


def calls():
    return [json.loads(x) for x in CALLS.read_text().splitlines()]


r = server.run_task("send the mail", "do", None, "Mail", "codex")
t = wait_done(r["task"])
check("codex task done with its last message", (t["state"], t["summary"]), ("done", "The mail is sent to Ali."))
check("its session id kept", t["session"], "th-1")
check("announced with its label", said[-1][1]["text"], "Mail: The mail is sent to Ali.")
steps = server._trace(server.STEPS / f"{r['task']}.jsonl")
check("steps file", [s["label"] for s in steps], ["Command", "Note", "Note"])
check("prompt on stdin, rules as developer instructions",
      (calls()[-1]["args"][:2], calls()[-1]["prompt"], calls()[-1]["instructions"]),
      (["exec", "-"], "send the mail", True))

time.sleep(1.1)                     # task ids are per second
r = server.run_task("slow job", "do", None, "Slow", "codex")
time.sleep(2)
check("a correction stops it", server.task_note("do it in the group", r["task"]).get("applied"), "now")
t = wait_done(r["task"])
check("and resumes the same session", (calls()[-1]["args"][:4], calls()[-1]["prompt"].startswith("STOP.")),
      (["exec", "resume", "th-1", "-"], True))
check("then it finishes", t["state"], "done")

# npm's claude.cmd: cmd.exe would read the task's text, so the program inside the package is run, or nothing
npm = TMP / "npm"
pkg = npm / "node_modules" / "@anthropic-ai" / "claude-code"
pkg.mkdir(parents=True)
(npm / "claude.cmd").write_text("@node %~dp0\\node_modules\\@anthropic-ai\\claude-code\\cli.js %*")
(npm / "node.exe").write_text("")
server._exe = lambda a: str(npm / "claude.cmd") if a == "claude" else None
# a fast task (script) says how it ended: a run that went well is "done", a trial says so too
import taskscripts  # noqa: E402
taskscripts.save(taskscripts.validate({"name": "tiny", "title": "Tiny", "steps": [{"do": "pause", "seconds": 1}]}))
for dry, want in ((False, "Tiny is done."), (True, "Tiny is done.")):
    time.sleep(1.1)
    r = server.run_script("tiny", dry=dry)
    t = wait_done(r["task"])
    check(f"script {'trial' if dry else 'run'} said done", (t["state"], said[-1][1]["text"].startswith(want),
                                                             ("trial" in said[-1][1]["text"]) == dry),
          ("done", True, True))

# one run tool: a saved task's fast way when it has one, else the agent from its note (2026-11-26)
taskscripts.save(taskscripts.validate({"name": "modem-check", "title": "Modem kontrolü", "note": "Tasks/Modem Kontrolü",
                                       "steps": [{"do": "pause", "seconds": 1}]}))
check("fast way by its name", (server.fast_way("modem-check") or {}).get("name"), "modem-check")
check("by its title, folded", (server.fast_way("modem kontrolu") or {}).get("name"), "modem-check")
check("by its task note", (server.fast_way("Modem Kontrolü") or {}).get("name"), "modem-check")
check("none for another task", server.fast_way("Weekly report"), None)
started = []
real_task, server.task = server.task, lambda kind, goal, **k: (started.append((kind, goal, k.get("label"))), {"ok": True})[1]
time.sleep(1.1)
r = server.task_run("Modem kontrolü")
wait_done(r["task"])
check("a task with a fast way runs it", (r.get("script"), started), ("modem-check", []))
server.task_run("Weekly report", wish="add the new shop")
check("one without: the agent, from its note", (started[-1][0], "saved task \"Weekly report\"" in started[-1][1],
                                                "add the new shop" in started[-1][1], started[-1][2]),
      ("do", True, True, "Weekly report"))
server.task_run("Modem kontrolü", slow=True)
check("slow: the agent even with a fast way", started[-1][0], "do")
check("no trial without a fast way", "error" in server.task_run("Weekly report", dry=True), True)
server.task = real_task

was_windows, server.system.WINDOWS = server.system.WINDOWS, True
check("a claude.cmd without its program: refused", (server._claude_argv()[0],
                                                      "error" in server.run_task("say hi & echo x", "do")),
      (None, True))
(pkg / "cli.js").write_text("")
check("older package: node with cli.js", server._claude_argv(), ([str(npm / "node.exe"), str(pkg / "cli.js")], None))
(pkg / "bin").mkdir()
(pkg / "bin" / "claude.exe").write_text("")
check("newer package: its claude.exe", server._claude_argv(), ([str(pkg / "bin" / "claude.exe")], None))
server._exe = lambda a: "C:/x/claude.exe" if a == "claude" else None
check("a claude.exe as it is", server._claude_argv(), (["C:/x/claude.exe"], None))
server.system.WINDOWS = was_windows

print("ALL OK" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
