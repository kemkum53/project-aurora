"""hub/app/artgate.py: a drawn card's gates (no model: its answers are written here)."""
import base64
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "hub" / "app"))
import artgate  # noqa: E402
import panels  # noqa: E402

failed = 0


def check(name, got, want):
    global failed
    ok = got == want
    failed += not ok
    print(("ok  " if ok else "FAIL") + f" {name}: {got!r}" + ("" if ok else f" (want {want!r})"))


data = {"items": [{"name": "TP-Link TL-MR100 Router", "carrier": "Yurtiçi", "state": "Kargoda", "step": 2, "steps": 4,
                   "arrives": "1 Aralık"}], "note": "see https://evil.example/login or mail me@evil.example"}
clean = artgate.clean_data(data)
check("addresses leave the data", "evil" in str(clean), False)

bad = """<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 640 360"
 onload="alert(1)"><script>alert(1)</script><style>@import url(http://x)</style>
 <rect width="640" height="360" fill="url(#g)" onclick="x()"/><rect fill="url(http://evil/x.svg#a)" width="1" height="1"/>
 <a xlink:href="https://evil.example"><text x="10" y="20">Click here</text></a>
 <foreignObject><div xmlns="http://www.w3.org/1999/xhtml">Login</div></foreignObject>
 <image xlink:href="https://evil.example/p.png"/>
 <text x="20" y="60" font-size="28">TP-Link TL-MR100 Router</text>
 <text x="20" y="100">Şifrenizi girin</text><text x="20" y="140">Kargoda</text><text>2/4</text>
 <linearGradient id="g"><stop offset="0" stop-color="#2A1748"/></linearGradient></svg>"""
svg, dropped = artgate.sanitize(bad, artgate.strings(clean))
for what in ("script", "onload", "onclick", "foreignObject", "<a", "<image", "evil", "http://x", "style>", "Login", "Click here"):
    check(f"gone: {what}", what in svg, False)
check("the data's own words stay", all(w in svg for w in ("TP-Link TL-MR100 Router", "Kargoda", "2/4")), True)
check("words not in the data are dropped", "Şifrenizi girin" in svg, False)
check("and told", "Şifrenizi girin" in dropped, True)
check("the data's strings joined", artgate._says_ok("Yurtiçi · Kargoda", [artgate._fold(w) for w in artgate.strings(clean)]), True)
check("a joined text with a word of its own is not", artgate._says_ok("Yurtiçi · şifre", [artgate._fold(w) for w in artgate.strings(clean)]), False)
check("its own gradient stays", 'fill="url(#g)"' in svg, True)
for name, src in (("a doctype", '<!DOCTYPE svg [<!ENTITY x "y">]><svg>&x;</svg>'), ("not an svg", "<html></html>"),
                  ("broken", "<svg><rect></svg>")):
    try:
        artgate.sanitize(src, [])
        check(f"refused: {name}", False, True)
    except artgate.Refused:
        check(f"refused: {name}", True, True)

pic = artgate.draw(data, "kargo kartı", chat=lambda m: bad)
check("draw: an SVG address", pic["src"].startswith("data:image/svg+xml;base64,"), True)
check("the designer sees no addresses", "evil" in str(artgate.clean_data(data)), False)

b = panels.Board()
p, errs = panels.check({"id": "x", "blocks": [{"image": pic["src"]}]})
check("a sender cannot put an SVG in", (p, bool(errs)), (None, True))
r = b.show({"id": "kargo", "title": "Kargolar", "keep": True, "blocks": []}, asked=True, art=pic["src"])
check("a drawn card is shown", r["ok"], True)
img = b.image(r["key"])
check("served as an SVG", img[1], "image/svg+xml")
check("what is served passed the gates", b"script" in img[0], False)
b.panels[r["key"]]["blocks"][0][1]["art"] = False
check("an SVG not drawn here is not served", b.image(r["key"]), None)

print("ALL OK" if not failed else f"{failed} failed")
sys.exit(1 if failed else 0)
