"""The satellite's wiring in one picture (the final build: amplifier on 5V, LED ring, button), pins as in
../../README.md. Writes wiring_overview.html; with --png also ../../images/wiring_schematic.webp (Playwright)."""
import math
import pathlib
import sys

OUT = pathlib.Path(__file__).with_name("wiring_overview.html")
IMG = pathlib.Path(__file__).parents[2] / "images" / "wiring_schematic.webp"
W = 1460

C = {"sck": "#3b82f6", "ws": "#a855f7", "sd": "#22c55e", "bclk": "#06b6d4", "lrc": "#ec4899", "din": "#facc15",
     "led": "#f97316", "btn": "#e2e8f0", "3v3": "#fb923c", "5v": "#ef4444", "gnd": "#94a3b8", "spk": "#e5e7eb"}

svg = []
add = svg.append


def wire(points, color, width=4):
    d = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in points)
    add(f'<path d="{d}" fill="none" stroke="#0b0814" stroke-width="{width + 6}" stroke-linejoin="round" stroke-linecap="round"/>')
    add(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{width}" stroke-linejoin="round" stroke-linecap="round" filter="url(#glow)"/>')


def dot(x, y, color, r=6):
    add(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{color}" stroke="#0b0814" stroke-width="2"/>')


def pill(x, y, net, anchor="end"):
    col = C[net.lower()]
    w = 14 + 11 * len(net)
    x0 = x - w if anchor == "end" else x
    add(f'<rect x="{x0}" y="{y - 13}" width="{w}" height="26" rx="13" fill="{col}22" stroke="{col}" stroke-width="2"/>')
    add(f'<text x="{x0 + w / 2}" y="{y + 5}" class="tag" fill="{col}" text-anchor="middle">{net}</text>')


# ---------------- modules (compact column) ----------------
MX, MW, STEP, GAP = 500, 360, 34, 26
BX, BW = 1150, 240                     # ESP32 board: left edge (the pins) and width


def module(top, title, sub, accent, right, left, n):
    h = 58 + (n - 1) * STEP + 34
    add(f'<rect x="{MX}" y="{top}" width="{MW}" height="{h}" rx="14" fill="url(#card)" stroke="{accent}" stroke-opacity=".55" stroke-width="2"/>')
    add(f'<rect x="{MX}" y="{top}" width="6" height="{h}" rx="3" fill="{accent}"/>')
    add(f'<text x="{MX + 22}" y="{top + 31}" class="title">{title}<tspan class="sub" dx="12">{sub}</tspan></text>')
    ys = [top + 58 + k * STEP for k in range(n)]
    for k, (lab, net) in enumerate(right):
        add(f'<text x="{MX + MW - 14}" y="{ys[k] + 5}" class="pin" text-anchor="end">{lab}</text>')
    for k, (lab, net) in enumerate(left):
        add(f'<text x="{MX + 14}" y="{ys[k] + 5}" class="pin">{lab}</text>')
    return ys, top + h + GAP


def tag_left(y, net, length=40):
    wire([(MX, y), (MX - length, y)], C[net.lower()])
    pill(MX - length, y, net)


dots = []                               # drawn last, on top of the wires
signals = []                            # (y, ESP pin name, pin number, colour)

ys, nxt = module(170, "Microphone B", "INMP441", C["ws"], (("SCK", "sck"), ("WS", "ws"), ("SD", "sd")),
                 (("VDD", "3V3"), ("GND", "GND"), ("L/R", "3V3")), 3)
yb = ys
for y, n in zip(ys, ("3V3", "GND", "3V3")):
    tag_left(y, n)
ya, nxt = module(nxt, "Microphone A", "INMP441", C["sck"], (("SCK", "sck"), ("WS", "ws"), ("SD", "sd")),
                 (("VDD", "3V3"), ("GND", "GND"), ("L/R", "GND")), 3)
for y, n in zip(ya, ("3V3", "GND", "GND")):
    tag_left(y, n)
for k, (net, pin, num) in enumerate((("sck", "IO4", 4), ("ws", "IO5", 5), ("sd", "IO6", 6))):
    xj = MX + MW + 40 + k * 40
    wire([(MX + MW, yb[k]), (xj, yb[k]), (xj, ya[k])], C[net])
    dots.append((xj, ya[k], C[net], 7))
    signals.append((ya[k], pin, num, C[net]))

yam, nxt = module(nxt, "Amplifier", "MAX98357A", C["lrc"], (("BCLK", "bclk"), ("LRC", "lrc"), ("DIN", "din")),
                  (("Vin", "5V"), ("GND", "GND"), ("SPK +", "spk"), ("SPK −", "spk")), 4)
for y, (net, pin, num) in zip(yam, (("bclk", "IO15", 8), ("lrc", "IO16", 9), ("din", "IO17", 10))):
    signals.append((y, pin, num, C[net]))
yv, yg = yam[0], yam[1]
tag_left(yv, "5V", 150)
tag_left(yg, "GND", 150)
cx = MX - 75
wire([(cx, yv), (cx, yv + 11)], C["5v"], 3)
wire([(cx, yg), (cx, yg - 11)], C["gnd"], 3)
add(f'<line x1="{cx - 12}" y1="{yv + 12}" x2="{cx + 12}" y2="{yv + 12}" stroke="#e5e7eb" stroke-width="3"/>')
add(f'<path d="M{cx - 12},{yg - 9} Q{cx},{yg - 15} {cx + 12},{yg - 9}" fill="none" stroke="#e5e7eb" stroke-width="3"/>')
dots += [(cx, yv, C["5v"], 5), (cx, yg, C["gnd"], 5)]
add(f'<text x="{cx}" y="{yv - 16}" class="sub" text-anchor="middle">470 µF</text>')
spx, spy = 270, yam[3] + 46
add(f'<circle cx="{spx}" cy="{spy}" r="42" fill="#1c1830" stroke="#4b4370" stroke-width="3"/>')
add(f'<circle cx="{spx}" cy="{spy}" r="25" fill="#110e1d" stroke="#3a3354" stroke-width="2"/>')
add(f'<circle cx="{spx}" cy="{spy}" r="8" fill="#2a2540"/>')
add(f'<text x="{spx}" y="{spy + 66}" class="sub" text-anchor="middle">speaker · 50 mm · 8 Ω</text>')
wire([(MX, yam[2]), (spx + 20, yam[2]), (spx + 20, spy - 38)], "#e5e7eb", 3)
wire([(MX, yam[3]), (spx + 56, yam[3]), (spx + 56, spy - 8), (spx + 42, spy - 8)], "#64748b", 3)

yl, nxt = module(nxt, "LED ring", "WS2812B · 12 LEDs", C["led"], (("DI", "led"),), (("VDD", "3V3"), ("GND", "GND")), 2)
tag_left(yl[0], "3V3")
tag_left(yl[1], "GND")
signals.append((yl[0], "IO8", 12, C["led"]))
rx, ry = MX + 215, (yl[0] + yl[1]) / 2
for k in range(12):
    a = 2 * math.pi * k / 12
    add(f'<circle cx="{rx + 20 * math.cos(a):.1f}" cy="{ry + 20 * math.sin(a):.1f}" r="4.5" '
        f'fill="{["#a855f7", "#ec4899", "#3b82f6"][k % 3]}" filter="url(#bloom)"/>')

ybt, nxt = module(nxt, "Button", "6×6 tact switch", C["btn"], (("leg 1", "btn"),), (("leg 2", "GND"),), 1)
tag_left(ybt[0], "GND")
signals.append((ybt[0], "IO9", 15, C["btn"]))
col_bottom = nxt - GAP

# ---------------- ESP32-S3: the pins in use sit on the same rows, unused ones are a small gap ----------------
p3v3 = ya[0] - 2 * STEP
p5v, pgnd = ybt[0] + 2 * STEP, ybt[0] + 3 * STEP
rows = [(p3v3, "3V3", 1, C["3v3"], True)] + [(y, n, k, c, False) for y, n, k, c in signals] + \
       [(p5v, "5V", 21, C["5v"], True), (pgnd, "GND", 22, C["gnd"], True)]
top, bottom = p3v3 - 100, pgnd + 40
add(f'<rect x="{BX}" y="{top}" width="{BW}" height="{bottom - top}" rx="18" fill="#14111f" stroke="#3a3354" stroke-width="2"/>')
add(f'<rect x="{BX + BW / 2 - 40}" y="{top - 20}" width="80" height="32" rx="7" fill="#2a2540" stroke="#4b4370"/>')
add(f'<text x="{BX + BW / 2}" y="{top + 1}" class="sub" text-anchor="middle">USB-C</text>')
add(f'<text x="{BX + 24}" y="{top + 50}" class="big">ESP32-S3</text>')
add(f'<text x="{BX + 24}" y="{top + 74}" class="sub">N16R8 · left header</text>')
for y, name, num, col, power in rows:
    if power:
        pill(BX + 22, y, name, anchor="start")
    else:
        add(f'<text x="{BX + 22}" y="{y + 5}" class="bpin">{name}</text>')
        wire([(MX + MW, y), (BX, y)], col)
    add(f'<text x="{BX + BW - 20}" y="{y + 5}" class="num" text-anchor="end">pin {num}</text>')
    dots.append((BX, y, col, 6))
    if not power:
        dots.append((MX + MW, y, col, 5))
prev = None
for y, name, num, col, power in rows:              # unused pins between two rows
    if prev and num - prev[1] > 1:
        lab = str(prev[1] + 1) if num - prev[1] == 2 else f"{prev[1] + 1}–{num - 1}"
        add(f'<text x="{BX + BW - 20}" y="{(prev[0] + y) / 2 + 4}" class="skip" text-anchor="end">⋮ {lab} unused</text>')
    prev = (y, num)
for y in yb:
    dots.append((MX + MW, y, "#9c93bd", 5))
for x, y, col, r in dots:
    dot(x, y, col, r)

# ---------------- notes ----------------
notes = [
    ("Same label = same wire:", "every 3V3 to pin 1, every GND to pin 22"),
    ("Dots join wires:", "both microphones share SCK, WS and SD"),
    ("Bridge the IN-OUT pad", "on the back of the YD board, or the 5V pin stays dead"),
    ("Mic A L/R → GND, Mic B → 3V3:", "left and right channel"),
    ("470 µF across Vin and GND:", "a steady supply at full volume"),
]
ny = col_bottom + 70
for k, (a, b) in enumerate(notes):
    x = 70 if k < 3 else 760
    y = ny + (k if k < 3 else k - 3) * 30
    add(f'<text x="{x}" y="{y}" class="note"><tspan class="noteb">{a}</tspan> {b}</text>')
H = ny + 3 * 30 + 40

html = f"""<!doctype html><html><head><meta charset="utf-8"><style>
html,body{{margin:0;background:#0b0814}}
svg{{display:block;font-family:'Segoe UI',system-ui,sans-serif}}
.title{{font-size:21px;font-weight:600;fill:#f1ecff}}
.sub{{font-size:14px;font-weight:400;fill:#9c93bd}}
.big{{font-size:26px;font-weight:700;fill:#f1ecff}}
.pin{{font-size:15px;font-weight:600;fill:#d9d2f2;font-family:'Cascadia Mono',Consolas,monospace}}
.bpin{{font-size:16px;font-weight:700;fill:#f1ecff;font-family:'Cascadia Mono',Consolas,monospace}}
.num{{font-size:12px;fill:#6f6790;font-family:Consolas,monospace}}
.skip{{font-size:11px;fill:#4f4868;font-family:Consolas,monospace}}
.tag{{font-size:13px;font-weight:700;font-family:'Cascadia Mono',Consolas,monospace}}
.note{{font-size:14px;fill:#9c93bd}} .noteb{{fill:#e6e0fa;font-weight:600}}
.h1{{font-size:34px;font-weight:700;fill:#f4efff}} .h2{{font-size:17px;fill:#a69cc9}}
</style></head><body>
<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">
<defs>
<radialGradient id="bg1" cx="80%" cy="25%" r="60%"><stop offset="0" stop-color="#3b1d6e" stop-opacity=".55"/><stop offset="1" stop-color="#0b0814" stop-opacity="0"/></radialGradient>
<radialGradient id="bg2" cx="8%" cy="95%" r="55%"><stop offset="0" stop-color="#1e3a8a" stop-opacity=".35"/><stop offset="1" stop-color="#0b0814" stop-opacity="0"/></radialGradient>
<linearGradient id="card" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#1d1830"/><stop offset="1" stop-color="#141122"/></linearGradient>
<filter id="glow" filterUnits="userSpaceOnUse" x="0" y="0" width="{W}" height="{H}"><feGaussianBlur stdDeviation="2.2" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
<filter id="bloom" x="-100%" y="-100%" width="300%" height="300%"><feGaussianBlur stdDeviation="4" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
</defs>
<rect width="{W}" height="{H}" fill="#0b0814"/><rect width="{W}" height="{H}" fill="url(#bg1)"/><rect width="{W}" height="{H}" fill="url(#bg2)"/>
<text x="70" y="82" class="h1">Aurora voice satellite</text>
<text x="70" y="114" class="h2">wiring · ESP32-S3 + 2× INMP441 + MAX98357A + WS2812B ring + button · one USB-C cable powers it all</text>
{''.join(svg)}
<text x="{W - 40}" y="{H - 24}" class="sub" text-anchor="end">github.com/kemkum53/project-aurora · devices/satellite</text>
</svg></body></html>
"""
OUT.write_text(html, encoding="utf-8", newline="\n")

if "--png" in sys.argv:
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": W, "height": H}, device_scale_factor=2)
        pg.goto(OUT.resolve().as_uri())
        png = OUT.with_suffix(".png")
        pg.screenshot(path=str(png))
        b.close()
    from PIL import Image
    Image.open(png).save(IMG, quality=90, method=6)
    png.unlink()
    print("wrote", IMG)
