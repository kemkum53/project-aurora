"""Every logo, icon and banner Aurora uses, made from one picture: logo/logo/logo-source.png (transparent, square).

    python logo/make.py

Writes logo/logo/{dark,light}/logo-*.png, logo/banner/{dark,light}/banner-*.png, the hub's icons
(hub/app/static), the web interfaces' (web/public: logo.png, aurora.ico), the phone's (Android, iOS, widget)
and the Zen extension's. Needs Pillow; the banner's word uses Segoe UI Bold (Windows) when it is there.
"""
import json
import pathlib

from PIL import Image, ImageDraw, ImageFont

ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC = Image.open(ROOT / "logo/logo/logo-source.png").convert("RGBA")
BG = (13, 7, 22, 255)                       # --bg of the interfaces
TEXT = {"dark": (238, 228, 255, 255), "light": (75, 26, 122, 255)}   # the word on a dark / light page


def mark(size, scale=1.0):
    """The mark on a transparent square; scale < 1 leaves room around it."""
    inner = max(1, round(size * scale))
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.alpha_composite(SRC.resize((inner, inner), Image.LANCZOS), ((size - inner) // 2, (size - inner) // 2))
    return out


def tile(size, scale=0.74):
    """The mark on the dark background with a soft glow: app icons and the browser's icons (opaque)."""
    out = Image.new("RGBA", (size, size), BG)
    glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    g = ImageDraw.Draw(glow)
    for i in range(24, 0, -1):                               # a few rings make the glow; cheap and smooth enough
        r = size * (0.18 + i * 0.016)
        g.ellipse([size / 2 - r, size / 2 - r, size / 2 + r, size / 2 + r], fill=(123, 48, 192, 6))
    out.alpha_composite(glow)
    out.alpha_composite(mark(size, scale))
    return out


def save(img, path, rgb=False):
    path = ROOT / path
    path.parent.mkdir(parents=True, exist_ok=True)
    (img.convert("RGB") if rgb else img).save(path, optimize=True)


def banner(width, theme):
    h = round(width * 631 / 1920)
    out = Image.new("RGBA", (width, h), (0, 0, 0, 0))
    m = round(h * 0.94)
    out.alpha_composite(mark(m), (round(h * 0.03), (h - m) // 2))
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/segoeuib.ttf", round(h * 0.46))
    except OSError:
        font = ImageFont.load_default(round(h * 0.46))
    d = ImageDraw.Draw(out)
    x = m + round(h * 0.16)
    box = d.textbbox((0, 0), "Aurora", font=font)
    d.text((x, (h - (box[3] - box[1])) / 2 - box[1]), "Aurora", font=font, fill=TEXT[theme])
    return out


for theme in ("dark", "light"):
    for s in (64, 128, 256, 512):
        save(mark(s), f"logo/logo/{theme}/logo-{s}.png")
    for w in (640, 1280, 1920):
        save(banner(w, theme), f"logo/banner/{theme}/banner-{w}.png")

# the hub (settings, home screen, the browser's icons)
save(mark(256), "hub/app/static/logo.png")
save(mark(64), "hub/app/static/favicon.png")          # the browser tab: transparent (the aurora-*.png are for home screens)
for s in (180, 192, 512):
    save(tile(s), f"hub/app/static/aurora-{s}.png", rgb=True)

# the web interfaces (Aurora PC's page, its tray and Start menu icon)
save(mark(256), "web/public/logo.png")
tile(256, 0.86).save(ROOT / "web/public/aurora.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (256, 256)])

# the phone
save(mark(512), "phone/assets/logo.png")
save(mark(128), "phone/assets/logo-small.png")
save(mark(128), "phone/ios/AuroraWidget/Assets.xcassets/Logo.imageset/logo.png")
for d, s in {"mdpi": 48, "hdpi": 72, "xhdpi": 96, "xxhdpi": 144, "xxxhdpi": 192}.items():
    save(tile(s, 0.78), f"phone/android/app/src/main/res/mipmap-{d}/ic_launcher.png")
icons = ROOT / "phone/ios/Runner/Assets.xcassets/AppIcon.appiconset"
for i in json.loads((icons / "Contents.json").read_text())["images"]:
    if "filename" in i:
        px = round(float(i["size"].split("x")[0]) * int(i["scale"][0]))
        save(tile(px), icons.relative_to(ROOT) / i["filename"], rgb=True)    # iOS wants no transparency

# the Zen extension
for s in (48, 96):
    save(mark(s), f"pc/zen/extension/icon-{s}.png")
print("done")
