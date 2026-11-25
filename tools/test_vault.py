"""Secret masking and the vault (no hub, no LLM). Run: python tools/test_vault.py"""
import os
import sys
import tempfile

from cryptography.fernet import Fernet

tmp = tempfile.mkdtemp()
open(os.path.join(tmp, "vault.key"), "wb").write(Fernet.generate_key())
os.environ["VAULT_KEY_FILE"] = os.path.join(tmp, "vault.key")
os.environ["VAULT_FILE"] = os.path.join(tmp, "vault.enc")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "hub", "app"))
import vault  # noqa: E402

failed = 0


def check(name, got, want):
    global failed
    ok = got == want
    failed += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}: {got!r}" + ("" if ok else f" (want {want!r})"))


def masked(text):
    return vault.redact(text)[0]


# must be masked
check("password after a keyword", "alex123" in masked("wifi password alex123 save it"), False)
check("password with colon", "Xy9!kQ2" in masked("password: Xy9!kQ2"), False)
check("verification code", "482913" in masked("verification code 482913"), False)
check("bank SMS code", "482913" in masked("Acme Bank: Your verification code 482913. Do not share it."), False)
check("passcode", "Ab12cd34" in masked("New passcode: Ab12cd34"), False)
check("IBAN", "0006" in masked("IBAN TR33 0006 1005 1978 6457 8413 26 account"), False)
check("card (Luhn)", "4111" in masked("card 4111 1111 1111 1111 expires 12/28"), False)
check("ID number", "10000000146" in masked("ID 10000000146"), False)
check("API key", "sk-ant-" in masked("key sk-ant-api03-AbCdEf1234567890xyzXYZ"), False)
check("random token", "9fA3kL0qZx7pW2mN8vB4tY6r" in masked("token is 9fA3kL0qZx7pW2mN8vB4tY6r"), False)
check("long random key without keyword", "Qm9vZ2xlS2V5MTIzNDU2Nzg5MGFiY2Rl" in masked("enter this Qm9vZ2xlS2V5MTIzNDU2Nzg5MGFiY2Rl"), False)
# same value later, without the keyword: still masked (it is in the vault)
check("known value anywhere", "alex123" in masked("type alex123 for Sam"), False)
# must stay
for text in ("password what?", "change the password", "meeting at 14:30 today", "Acme order 48217",
             "tracking number 412358790146", "make it 20 percent", "I wrote the code but it did not work",
             "open https://shop.example.com", "phone 0212 555 01 23",
             "D:/Projects/demo-app created", r"C:\Users\alex\.aurora\inbox\20261113-144212.md",
             "print-tracker-production-2026 image", "commit 3c9e1d7 and b84f20e are live",
             "thread mcp:594b5333-942a-40dc-a843-b67f880761b5",
             # memory notes that the first version masked
             "copy the Secret python script to the server with scp", "developer.apple.com token list",
             "a wrong signature or an expired token is refused", "Cloudflare token: (CF_DNS_API_TOKEN) on the server",
             r"code in D:\acme\shop", "wanted to learn the password", "refresh token can be used"):
    check(f"untouched: {text}", masked(text), text)
# labels and unmask
m, found = vault.redact("password: hunter22x")
check("label in text", "«secret:" in m and len(found) == 1, True)
check("unmask gives the value back", vault.unmask(m), "password: hunter22x")
v = vault.vault()
name = found[0]
check("rename", v.rename(name, "Office Wifi"), "office_wifi")
check("renamed label unmasks", vault.unmask("«secret:office_wifi»"), "hunter22x")
# encrypted at rest, reloaded
raw = open(os.environ["VAULT_FILE"], "rb").read()
check("vault file is encrypted", b"hunter22x" in raw, False)
vault.VAULT = None
check("reloaded from disk", vault.vault().get("office_wifi"), "hunter22x")
# private zones
vault.vault().zone_add("Mom")
check("zone hit", vault.private_hits("WhatsApp - mom: come for dinner tonight"), ["Mom"])
check("no zone hit", vault.private_hits("Sam: ok"), [])
screen = "Chats\nMom: come tonight\nSam: all right\nSam\ndid you upload the site"
t, block, seen = vault.zone_screen(screen, "WhatsApp")
check("chat list line hidden, rest kept", ("come tonight" in t, "all right" in t, block, seen), (False, True, [], True))
t, block, seen = vault.zone_screen("Mom\nMom: come tonight\nyou: ok", "WhatsApp")
check("open private chat blocked", block, ["Mom"])
check("private window title blocked", vault.zone_screen("account", "Bank - mom")[1], ["Mom"])
# hub plugins' results (mail): a private zone's items left out, a private object withheld
import json  # noqa: E402
mails = json.dumps({"mails": [{"from": "Mom <mom@example.com>", "subject": "tonight"}, {"from": "Acme", "subject": "parcel"}]})
out = json.loads(vault.zone_filter(mails))
check("a private sender's mail left out", ([m["from"] for m in out["mails"]], "private_left_out" in out), (["Acme"], True))
check("one private mail withheld", "private" in json.loads(vault.zone_filter(json.dumps({"from": "Mom", "body": "come"}))), True)
check("nothing private: unchanged", vault.zone_filter(json.dumps({"mails": [{"from": "Acme"}]})), json.dumps({"mails": [{"from": "Acme"}]}))

# Labels are never masked again (2026-11-23: «secret:«secret:«secret:password»»»1 in a plugin's tool results). Old vault
# entries whose value holds a label stay in the vault, untouched, and are not matched.
v = vault.vault()
v.data["secrets"]["password7"] = {"value": "«secret:password»1", "kind": "password", "at": 0}
v.data["secrets"]["«secret:password»x"] = {"value": "zz9Qwerty!", "kind": "password", "at": 0}
v.data["secrets"]["passwordlong"] = {"value": "secret:password", "kind": "password", "at": 0}
before = json.dumps(v.data["secrets"], sort_keys=True)
for text in ("«secret:password»1 is the old one", "token «secret:office_wifi» and «secret:password»",
             "nested «secret:«secret:password»»1 left as it is", "password: «secret:office_wifi»"):
    check(f"a label stays as it is: {text}", masked(text), text)
check("a value with a label is not matched, an ordinary one still is",
      masked("wifi «secret:password»1 then hunter22x"), "wifi «secret:password»1 then «secret:office_wifi»")
check("a value inside a label is not matched", masked("see «secret:password» and secret:password here"),
      "see «secret:password» and «secret:passwordlong» here")
check("redacting twice changes nothing", masked(masked("password: Zx81!qwe and hunter22x")),
      masked("password: Zx81!qwe and hunter22x"))
check("an entry with a label in its name is not matched", "zz9Qwerty!" in masked("zz9Qwerty! there"), True)
check("old entries are not deleted or rewritten", json.dumps({k: v.data["secrets"][k] for k in json.loads(before)},
                                                             sort_keys=True), before)
check("pieces of a nested label", vault._pieces("a «secret:«secret:x»»1 b «secret:y» c"),
      [("a ", False), ("«secret:«secret:x»»", True), ("1 b ", False), ("«secret:y»", True), (" c", False)])
for k in ("password7", "«secret:password»x", "passwordlong"):
    v.data["secrets"].pop(k)

# The same in the user's language: keywords, joiners and stop words from the language pack, the cases from a fixture.
import config  # noqa: E402
import lang  # noqa: E402
fx = json.loads(open(os.path.join(os.path.dirname(__file__), "..", "packages", "lang", "tests", "fixtures", "tr_hub.json"),
                     encoding="utf-8").read())
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
config.VALUES["language"], code = fx["language"], fx["language"]
f = fx["vault"]
for text, secret in f["masked"]:
    check(f"{code}: masked: {text}", secret in masked(text), False)
m, found = vault.redact(f["code_kind"])
check(f"{code}: a code after the language's code word", found[-1:] and found[-1].startswith("code"), True)
for text in f["kept"]:
    check(f"{code}: untouched: {text}", masked(text), text)
check(f"{code}: a label is read in the language", vault.spoken("«secret:office_wifi»"), lang.t("a secret"))
check(f"{code}: ... the pack's words", f["spoken"] in vault.spoken("«secret:office_wifi»"), True)
vault.vault().zone_add(f["zone"])
check(f"{code}: zone hit", vault.private_hits(f["zone_hit"]), [f["zone"]])
check(f"{code}: zone hit in capitals (the language's lower case)", vault.private_hits(f["zone_hit_upper"]), [f["zone"]])
check(f"{code}: no zone hit", vault.private_hits(f["no_zone_hit"]), [])
t, block, seen = vault.zone_screen(f["screen"])
check(f"{code}: chat list line hidden, rest kept", (f["screen_hidden"] in t, f["screen_kept"] in t, block, seen),
      (False, True, [], True))
check(f"{code}: private window title blocked", vault.zone_screen(*f["title_block"])[1], [f["zone"]])
config.VALUES["language"] = "en"
print("all passed" if not failed else f"{failed} failed")
sys.exit(1 if failed else 0)
