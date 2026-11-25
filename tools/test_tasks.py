"""Saved tasks wiring. Run from pc/:
    cd pc && python -I ../tools/test_tasks.py

The real saving goes through the memory MCP at run time, so this checks the wiring: the capability is a
built-in default-on switch, the Tasks rules are added to a task's prompt only while it is on, and the
off-message is added only while it is off (the two are mutually exclusive)."""
import json, os, pathlib, sys
sys.path.insert(0, ".")
import lang
lang._file = lambda: None           # the language is this test's, never the one this PC's Aurora keeps
lang.set_code("en", save=False)

# 1. the capability exists in the PC core, default on, grouped under System
import agent
cap = agent.CAPABILITIES.get("tasks")
assert cap, "no 'tasks' capability"
assert cap[2] == "system", cap
assert agent.can("tasks") is True, "saved tasks must default on"       # no config override means on
assert cap[0] and cap[1], "capability needs a title and a description"
print("capability: present, group", cap[2], "default on")

# 2. the agents plugin assembles the rules around the capability
os.environ.setdefault("AURORA_PLUGIN_ID", "agents")
sys.path.insert(0, "plugins/agents")
sys.path.insert(0, "../packages/plugin")        # the plugin kit, as the app puts it on the path
import server

assert "Tasks" in server.TASKS_RULES, "rules must name the Tasks folder"
assert "bm_write" in server.TASKS_RULES and "bm_search" in server.TASKS_RULES, "rules must use memory tools"
assert "tasks" in server.CAP_RULES and "switched off" in server.CAP_RULES["tasks"], server.CAP_RULES.get("tasks")
print("rules: ok")

# 3. on → the Tasks off-message is absent (so TASKS_RULES is what gets added in run_task)
server.p.can = lambda c: True
_, rules_on = server.capability_limits()
assert server.CAP_RULES["tasks"] not in rules_on, "on: no off-message"

# 4. off → the off-message is present, and run_task would not add TASKS_RULES
server.p.can = lambda c: c != "tasks"
_, rules_off = server.capability_limits()
assert server.CAP_RULES["tasks"] in rules_off, "off: off-message present"
print("on/off gating: ok")

# 5. what the agents say: a heading before the answer is dropped; a task is found by the words of its goal
said = []
server.p.notify = lambda method, params: said.append(params["text"])
server.announce("**Summary:** The mail is sent.")
assert said[-1] == "The mail is sent.", said
known = [{"task": "0", "goal": "Price Board token sync"}, {"task": "1", "goal": "Update the Weekend Deals prices"}]
assert server._pick_task(known, query="the job that updates weekend deals")["task"] == "1"

# the same in Turkish (language pack tr, cases in packages/lang/tests/fixtures/tr_pc.json)
FIXTURE = json.loads((pathlib.Path(__file__).resolve().parents[1] / "packages" / "lang" / "tests" / "fixtures"
                      / "tr_pc.json").read_text(encoding="utf-8"))
lang.set_code("tr", save=False)
for raw, want in FIXTURE["announce"]:
    server.announce(raw)
    assert said[-1] == want, (raw, said[-1])
search = FIXTURE["task_search"]
known = [{"task": str(i), "goal": g} for i, g in enumerate(search["goals"])]
for query, want in search["cases"]:
    hit = server._pick_task(known, query=query)
    assert (hit and hit["task"]) == (None if want is None else str(want)), (query, hit)
sp = FIXTURE["script_spoken"]
assert lang.t("{title} is done.", title=sp["title"]) == sp["done"]
assert lang.t("It took {secs} seconds.", secs=sp["secs"]) == sp["took"]
assert lang.t("{title} stopped at step {step}: {label}.", title=sp["title"], step=3,
              label=lang.t("Clicking")) == sp["stopped_at"]
lang.set_code("en", save=False)
print("spoken text and task search (en, tr): ok")

print("ALL OK")
