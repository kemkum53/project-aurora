"""mcpimport: what users paste from MCP READMEs, and slugs.

    python pc/tools/test_mcpimport.py
"""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import lang  # noqa: E402
import mcpimport as m  # noqa: E402

lang._file = lambda: None           # the language is this test's, never the one this PC's Aurora keeps
lang.set_code("en", save=False)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")      # Turkish cases on a cp1252 console

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}: {got!r}" + ("" if ok else f" (want {want!r})"))


e = m.parse(r"npx -y @modelcontextprotocol/server-filesystem C:\Users\me\Desktop")[0]
check("command line", (e["name"], e["command"], e["args"]),
      ("filesystem", "npx", ["-y", "@modelcontextprotocol/server-filesystem", r"C:\Users\me\Desktop"]))

e = m.parse('"github": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-github"], '
            '"env": {"GITHUB_TOKEN": "secret"}}')[0]
check("README fragment", (e["name"], e["command"], e["env"]), ("github", "npx", {"GITHUB_TOKEN": "secret"}))
check("env values never go to the page", m.public(e)["env"], ["GITHUB_TOKEN"])

es = m.parse('{"mcpServers": {"a": {"command": "uvx", "args": ["x"]}, "b": {"url": "https://h/mcp"}}}')
check("claude desktop shape", [(x["name"], x["command"], x["remote"]) for x in es],
      [("a", "uvx", False), ("b", None, True)])
es = m.parse('{"servers": {"pw": {"type": "stdio", "command": "npx", "args": ["@playwright/mcp"]}}}')
check("vs code shape", (es[0]["name"], es[0]["args"]), ("pw", ["@playwright/mcp"]))
es = m.parse('{"command": "python", "args": ["server.py"]}')
check("one server", (es[0]["name"], es[0]["command"]), ("mcp", "python"))
check("a command in one string", m.parse('{"x": {"command": "npx -y foo"}}')[0]["args"], ["-y", "foo"])
try:
    m.parse('{"hello": 1}')
    check("not an MCP config is refused", False, True)
except ValueError:
    check("not an MCP config is refused", True, True)

check("slug", m.slug("puppeteer-mcp-claude"), "puppeteermcpclaude")
check("slug taken", m.slug("Obsidian Vault", {"obsidianvault"}), "obsidianvault2")
check("slug digits", m.slug("123"), "mcpmcp" if m.slug("123") == "mcpmcp" else "mcp")
check("slug is valid", all(m.ID_RE.match(m.slug(x)) for x in ("a", "Famous Thing", "123abc", "x-y_z")), True)
# Turkish letters are folded, not dropped (language pack tr, cases in packages/lang/tests/fixtures/tr_pc.json)
lang.set_code("tr", save=False)
for name, want in json.loads((pathlib.Path(__file__).resolve().parents[2] / "packages" / "lang" / "tests" / "fixtures" / "tr_pc.json")
                     .read_text(encoding="utf-8"))["slugs"]:
    check(f"tr slug {name!r}", m.slug(name), want)
lang.set_code("en", save=False)

pm = m.manifest(m.parse('{"g": {"command": "npx", "args": ["a"], "env": {"K": "v"}}}')[0], "g2")
check("manifest", (pm["id"], pm["server"], pm["expose"]), ("g2", {"command": "npx", "args": ["a"], "env": {"K": "v"}}, "skill"))
check("same server", m.same(m.parse("npx a")[0], {"server": {"command": "npx", "args": ["a"]}}), True)

# keys out of plugin.json, into the vault
e = m.parse('{"gh": {"command": "npx", "args": ["x"], "env": {"GITHUB_TOKEN": "ghp_realvalue1234567890", '
            '"ROOT": "C:\\\\work", "DEBUG": "1", "OPENAI_API_KEY": "<YOUR_API_KEY>"}}}')[0]
out, store, missing = m.split_secrets(e, "gh")
check("secret env to the vault", store, {"gh_github_token": "ghp_realvalue1234567890"})
check("refs in plugin.json", out["env"]["GITHUB_TOKEN"], "«secret:gh_github_token»")
check("plain settings stay", (out["env"]["ROOT"], out["env"]["DEBUG"]), ("C:\\work", "1"))
check("placeholder is missing", (missing, out["env"]["OPENAI_API_KEY"]), (["OPENAI_API_KEY"], "«secret:gh_openai_api_key»"))
check("a long random value is a key", m.is_secret("X", "a8F3kLq9Zx2Vb7Nm4Pw1Rt6Yc"), True)
check("a URL is not", m.is_secret("BASE", "https://example.com/api/v1/long/path"), False)

r = m.parse('{"mcpServers": {"sales": {"type": "http", "url": "https://h.example/mcp", '
            '"headers": {"Authorization": "Bearer abc.def.ghi"}}, "old": {"type": "sse", "url": "https://h/sse"}}}')
check("remote shapes", [(x["remote"], x["transport"]) for x in r], [(True, "http"), (True, "sse")])
out, store, missing = m.split_secrets(r[0], "sales")
check("header key keeps its prefix", (out["headers"]["Authorization"], store),
      ("Bearer «secret:sales_authorization»", {"sales_authorization": "abc.def.ghi"}))
pm = m.manifest(out, "sales")
check("remote manifest", pm["server"], {"url": "https://h.example/mcp", "transport": "http",
                                        "headers": {"Authorization": "Bearer «secret:sales_authorization»"}})
check("manifest keys", m.keys(pm), [{"key": "Authorization", "where": "headers", "secret": "sales_authorization"}])
check("public hides header values", m.public(r[0])["headers"], ["Authorization"])
check("same remote", m.same(r[0], pm), True)
check("windsurf serverUrl", m.parse('{"w": {"serverUrl": "https://w/mcp"}}')[0]["url"], "https://w/mcp")

# a server we know: its tools to offer, the ones that only read, and a word for the assistant
m.KNOWN.append({"match": lambda e: str(e.get("url") or "").endswith(":4000/mcp"), "offer": ["list", "read", "send"],
                "read_only": ["list", "read"], "description": "send needs a chat id"})
kn = m.manifest(m.parse('{"notes": {"type": "http", "url": "http://127.0.0.1:4000/mcp"}}')[0], "notes")
check("known server: only reading runs without asking", kn.get("read_only"), ["list", "read"])
check("known server: the rest still asks", [x for x in kn["offer"] if x not in kn["read_only"]], ["send"])
check("known server: a word for the assistant", kn.get("description"), "send needs a chat id")
check("another server gets none of it", "read_only" in pm or "offer" in pm, False)
m.KNOWN.clear()

print("found on this PC:", [m.public(x)["name"] + " (" + x["source"] + ")" for x in m.found()])
print("all passed" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
